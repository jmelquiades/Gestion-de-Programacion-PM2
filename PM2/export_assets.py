#!/usr/bin/env python3
# PM2/export_assets.py
# -----------------------------------------------------------------------------
# Exportación optimizada de activos + contratos (ServiceDesk Plus On-Prem API v3)
# ÁMBITO DE PORTAL: lee SDP_PORTALID del entorno y lo envía en el header "PortalID".
#
# SALIDAS:
#   - data/pm2_assets_export.csv
#   - data/payload_ok.csv
#   - data/payload_err.csv
#   - logs/dashboard_log.csv
#   - logs/detalle/export_assets_<timestamp>.csv
#
# FLAGS (rendimiento):
#   --limit 200      (row_count por página para assets; el build puede limitar a 100)
#   --workers 24     (hilos para contratos)
#   --rps 18         (tope de requests/seg global para contratos)
#   --timeout 30     (timeout por request)
#   --retries 2      (reintentos con backoff exponencial + jitter)
#   --dry-run        (no escribe CSV finales)
#
# .env esperado:
#   SDP_URL=https://servicedesk.chinalco.com.pe
#   SDP_API_KEY=...
#   SDP_PORTALID=301
#   SDP_CERT_PATH=true   # true=usar certificados del sistema; "false"=deshabilita verificación (no recomendado);
#                        # o bien ruta a .crt/.pem para verificar contra ese CA.
# -----------------------------------------------------------------------------

import os
import sys
import csv
import json
import time
import math
import random
import argparse
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

# --------------------------- Rutas de salida --------------------------------

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).name == "export_assets.py") else Path.cwd()
DATA_DIR = ROOT / "data"
LOGS_DIR = ROOT / "logs"
DETALLE_DIR = LOGS_DIR / "detalle"

for d in (DATA_DIR, LOGS_DIR, DETALLE_DIR):
    d.mkdir(parents=True, exist_ok=True)

TS = datetime.now().strftime("%Y%m%d_%H%M%S")

# --------------------------- Args / Config ----------------------------------

def args_parse() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Exportación optimizada PM2 (activos + contratos)")
    p.add_argument("--limit", type=int, default=int(os.getenv("PM2_ASSETS_LIMIT", "200")),
                   help="row_count por página para assets (el servidor puede devolver menos)")
    p.add_argument("--workers", type=int, default=int(os.getenv("PM2_CONTRACT_WORKERS", "24")),
                   help="cantidad de hilos para contratos")
    p.add_argument("--rps", type=float, default=float(os.getenv("PM2_RPS", "18")),
                   help="requests por segundo (aprox) para contratos")
    p.add_argument("--timeout", type=int, default=int(os.getenv("PM2_TIMEOUT", "30")),
                   help="timeout por request (segundos)")
    p.add_argument("--retries", type=int, default=int(os.getenv("PM2_RETRIES", "2")),
                   help="reintentos por request")
    p.add_argument("--dry-run", action="store_true", help="no escribe CSV finales")
    return p.parse_args()

def load_base_config() -> Dict[str, str]:
    url = (os.getenv("SDP_URL") or "").rstrip("/")
    api_key = os.getenv("SDP_API_KEY") or ""
    portal_id = os.getenv("SDP_PORTALID") or ""
    cert_cfg = os.getenv("SDP_CERT_PATH", "true").strip().lower()  # true / false / ruta
    if not url or not api_key:
        print("[CONF] Faltan SDP_URL o SDP_API_KEY en el entorno (.env).")
        sys.exit(2)
    return {"url": url, "api_key": api_key, "portal_id": portal_id, "cert_cfg": cert_cfg}

# --------------------------- HTTP Helpers -----------------------------------

def new_session(timeout: int, cert_cfg: str) -> requests.Session:
    s = requests.Session()
    adapter = requests.adapters.HTTPAdapter(pool_connections=128, pool_maxsize=128, max_retries=0)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    s._pm2_timeout = timeout

    # Config de verificación TLS según .env
    # true  -> verificación por defecto (sistema)
    # false -> desactivar verificación (NO recomendado)
    # ruta  -> verificar contra ese CA (archivo .crt/.pem)
    if cert_cfg == "false":
        s.verify = False
    elif cert_cfg == "true" or cert_cfg == "":
        s.verify = True
    else:
        # ruta a CA
        s.verify = cert_cfg
    return s

def compose_headers(api_key: str, portal_id: Optional[str]) -> Dict[str, str]:
    h = {
        "TECHNICIAN_KEY": api_key,
        "Accept": "application/vnd.manageengine.sdp.v3+json",
    }
    if portal_id:
        h["PortalID"] = str(portal_id)
    return h

def http_get_json(session: requests.Session, url: str, headers: Dict[str, str], params: Dict[str, Any],
                  retries: int, timeout: int) -> Tuple[Optional[Dict[str, Any]], Optional[int], Optional[str]]:
    """
    GET con reintentos exponenciales y jitter. Devuelve (json, status_code, err_msg)
    """
    backoff = 0.5
    for attempt in range(retries + 1):
        try:
            resp = session.get(url, params=params, headers=headers, timeout=timeout, allow_redirects=False)
            sc = resp.status_code
            if sc >= 400:
                err = f"HTTP {sc}: {resp.text[:200]}"
                # reintenta en condiciones recuperables
                if sc in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(backoff + random.uniform(0, 0.25))
                    backoff *= 2
                    continue
                return None, sc, err
            return resp.json(), sc, None
        except requests.RequestException as e:
            if attempt < retries:
                time.sleep(backoff + random.uniform(0, 0.25))
                backoff *= 2
                continue
            return None, None, f"EXC: {e}"

# --------------------------- Lógica de negocio ------------------------------

def fetch_all_assets(session: requests.Session, base_url: str, common_headers: Dict[str, str], row_count: int) -> List[Dict[str, Any]]:
    """
    Lista todos los activos con input_data.list_info { start_index, row_count }.
    Respeta el header PortalID (solo instancia indicada).
    """
    start_index = 1
    total = 0
    all_rows: List[Dict[str, Any]] = []
    page_num = 0

    portal_header_val = common_headers.get("PortalID", "(no-definido)")
    print(f"[CONF] PortalID aplicado: {portal_header_val}")
    print(f"[ASSETS] Iniciando listado con row_count={row_count}")

    while True:
        url = f"{base_url}/api/v3/assets"
        input_data = {"list_info": {"start_index": start_index, "row_count": row_count}}
        params = {"input_data": json.dumps(input_data, separators=(",", ":"))}

        t0 = time.perf_counter()
        data, sc, err = http_get_json(session, url, common_headers, params, retries=0, timeout=session._pm2_timeout)
        dt = time.perf_counter() - t0

        if data is None:
            print(f"[ASSETS] ERROR start_index={start_index}: {err}")
            break

        rows = data.get("assets") or data.get("resources") or []
        all_rows.extend(rows)
        total += len(rows)

        page_info = data.get("page_info") or data.get("list_info") or {}
        has_more = page_info.get("has_more_rows") or page_info.get("has_more")

        page_num += 1
        print(f"[ASSETS] page={page_num} start_index={start_index} rows={len(rows)} "
              f"accum={total} has_more={has_more} time={dt:.2f}s")

        start_index += len(rows)

        if has_more is True:
            continue
        if has_more is None and len(rows) == row_count and len(rows) > 0:
            continue
        break

    print(f"[ASSETS] DONE pages≈{page_num} total={total}")
    return all_rows

def _sleep_for_rps(rps: float, last_call_ts: List[float]):
    if rps <= 0:
        return
    min_interval = 1.0 / rps
    now = time.perf_counter()
    elapsed = now - last_call_ts[0]
    if elapsed < min_interval:
        time.sleep(min_interval - elapsed)
    last_call_ts[0] = time.perf_counter()

def fetch_contracts_for_asset(session: requests.Session, base_url: str, common_headers: Dict[str, str],
                              asset: Dict[str, Any], retries: int, timeout: int, rps: float, rps_token: List[float]) -> Dict[str, Any]:
    """
    Intenta obtener contratos del activo respetando PortalID.
    """
    asset_id = asset.get("id") or asset.get("asset", {}).get("id")

    # 1) /assets/{id}/contracts
    _sleep_for_rps(rps, rps_token)
    url1 = f"{base_url}/api/v3/assets/{asset_id}/contracts"
    data1, sc1, err1 = http_get_json(session, url1, common_headers, {}, retries=retries, timeout=timeout)
    if data1 and ("contracts" in data1 or "resources" in data1):
        contracts = data1.get("contracts") or data1.get("resources") or []
        return {"ok": True, "contracts": contracts, "source": "assets_id_contracts"}

    # 2) /assets/{id}
    _sleep_for_rps(rps, rps_token)
    url2 = f"{base_url}/api/v3/assets/{asset_id}"
    data2, sc2, err2 = http_get_json(session, url2, common_headers, {}, retries=retries, timeout=timeout)
    if data2:
        resource = data2.get("asset") or data2.get("resource") or {}
        contract_obj = resource.get("contract") or {}
        if contract_obj:
            return {"ok": True, "contracts": [contract_obj], "source": "asset_embedded"}
        possible = resource.get("contracts") or resource.get("associated_contracts")
        if possible:
            return {"ok": True, "contracts": possible, "source": "asset_embedded_list"}

    reason = "no_contract_endpoint" if (sc1 == 404 and sc2 == 404) else (err1 or err2 or "no_contract_found")
    return {"ok": False, "reason": reason, "status_1": sc1, "status_2": sc2}

def build_payload_row(asset: Dict[str, Any], contract_info: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[str]]:
    asset_id = asset.get("id") or asset.get("asset", {}).get("id")
    asset_name = asset.get("name") or asset.get("asset", {}).get("name")
    site_name = (asset.get("site") or {}).get("name") or ""
    product_type = (asset.get("product_type") or {}).get("name") or ""
    asset_tag = asset.get("asset_tag") or asset.get("org_serial_number") or ""

    if not contract_info.get("ok"):
        return ({
            "asset_id": asset_id,
            "asset_name": asset_name,
            "site": site_name,
            "product_type": product_type,
            "asset_tag": asset_tag,
            "contract_id": "",
            "contract_name": "",
            "payload": "",
        }, contract_info.get("reason") or "contract_lookup_failed")

    contracts = contract_info.get("contracts") or []
    if not contracts:
        return ({
            "asset_id": asset_id,
            "asset_name": asset_name,
            "site": site_name,
            "product_type": product_type,
            "asset_tag": asset_tag,
            "contract_id": "",
            "contract_name": "",
            "payload": "",
        }, "no_contract_data")

    c0 = contracts[0]
    contract_id = c0.get("id") or c0.get("contract", {}).get("id") or ""
    contract_name = c0.get("name") or c0.get("contract", {}).get("name") or ""

    payload_obj = {
        "request": {
            "template": {"id": "100002702"},
            "requester": {"name": "José Vásquez Haro"},
            "subject": f"{asset_name} {asset_tag}".strip(),
            "description": site_name or product_type or asset_tag,
            "request_type": {"name": "Mant. Preventivo (PM-2)"},
            "mode": {"name": "Programación"},
            "priority": {"name": "Media"},
            "udf_fields": {},
        },
        "asset": {"id": asset_id, "name": asset_name, "asset_tag": asset_tag},
        "contract": {"id": contract_id, "name": contract_name},
    }

    return ({
        "asset_id": asset_id,
        "asset_name": asset_name,
        "site": site_name,
        "product_type": product_type,
        "asset_tag": asset_tag,
        "contract_id": contract_id,
        "contract_name": contract_name,
        "payload": json.dumps(payload_obj, ensure_ascii=False),
    }, None)

# --------------------------- Export / Logs -----------------------------------

def write_csv(path: Path, rows: List[Dict[str, Any]], header: List[str]) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in header})
    tmp.replace(path)

def append_dashboard_log(duration_s: float, assets_total: int, pages_est: int, limit: int,
                         workers: int, timeout: int, retries: int, rps: float,
                         ok_count: int, err_count: int) -> None:
    path = LOGS_DIR / "dashboard_log.csv"
    exists = path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if not exists:
            w.writerow([
                "timestamp","duration_s","assets_total","pages_est","limit",
                "workers","timeout","retries","rps","payload_ok","payload_err"
            ])
        w.writerow([
            TS, f"{duration_s:.2f}", assets_total, pages_est, limit,
            workers, timeout, retries, rps, ok_count, err_count
        ])

# --------------------------- Main -------------------------------------------

def main():
    args = args_parse()
    cfg = load_base_config()

    session = new_session(timeout=args.timeout, cert_cfg=cfg["cert_cfg"])
    common_headers = compose_headers(cfg["api_key"], cfg["portal_id"])

    t_start = time.perf_counter()

    # 1) Listado de activos (scoped por PortalID)
    assets = fetch_all_assets(session, cfg["url"], common_headers, args.limit)
    assets_total = len(assets)
    pages_est = math.ceil(assets_total / max(1, args.limit))

    # 2) Contratos por activo (paralelo controlado)
    detalle_path = DETALLE_DIR / f"export_assets_{TS}.csv"
    detalle_header = [
        "asset_id","asset_name","site","product_type","asset_tag",
        "contract_id","contract_name","status","reason","source"
    ]
    with detalle_path.open("w", newline="", encoding="utf-8") as fdet:
        wdet = csv.DictWriter(fdet, fieldnames=detalle_header)
        wdet.writeheader()

        payload_rows_ok: List[Dict[str, Any]] = []
        payload_rows_err: List[Dict[str, Any]] = []

        rps_token = [0.0]  # marca de tiempo última request (para RPS)

        def task(asset):
            ci = fetch_contracts_for_asset(
                session, cfg["url"], common_headers, asset,
                retries=args.retries, timeout=args.timeout,
                rps=args.rps, rps_token=rps_token
            )
            row, err = build_payload_row(asset, ci)
            det = {
                "asset_id": row["asset_id"],
                "asset_name": row["asset_name"],
                "site": row["site"],
                "product_type": row["product_type"],
                "asset_tag": row["asset_tag"],
                "contract_id": row["contract_id"],
                "contract_name": row["contract_name"],
                "status": "OK" if err is None else "ERR",
                "reason": "" if err is None else err,
                "source": ci.get("source",""),
            }
            return row, det, err

        processed = 0
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futures = [ex.submit(task, a) for a in assets]
            for fut in as_completed(futures):
                row, det, err = fut.result()
                with open(detalle_path, "a", newline="", encoding="utf-8") as fdet2:
                    wdet2 = csv.DictWriter(fdet2, fieldnames=detalle_header)
                    wdet2.writerow(det)
                if err is None:
                    payload_rows_ok.append(row)
                else:
                    payload_rows_err.append({**row, "reason": err})
                processed += 1
                if processed % 500 == 0:
                    print(f"[CONTRACTS] procesados={processed}/{assets_total} ...")

    # 3) Escribir salidas
    duration_s = time.perf_counter() - t_start
    print(f"[DONE] assets_total={assets_total} payload_ok={len(payload_rows_ok)} "
          f"payload_err={len(payload_rows_err)} duration={duration_s:.2f}s")

    if not args.dry_run:
        consolidated = payload_rows_ok + payload_rows_err
        export_header = [
            "asset_id","asset_name","site","product_type","asset_tag",
            "contract_id","contract_name","payload","reason"
        ]
        write_csv(DATA_DIR / "pm2_assets_export.csv", consolidated, export_header)
        write_csv(DATA_DIR / "payload_ok.csv", payload_rows_ok, [
            "asset_id","asset_name","site","product_type","asset_tag",
            "contract_id","contract_name","payload"
        ])
        write_csv(DATA_DIR / "payload_err.csv", payload_rows_err, [
            "asset_id","asset_name","site","product_type","asset_tag",
            "contract_id","contract_name","payload","reason"
        ])
        append_dashboard_log(duration_s, assets_total, pages_est, args.limit,
                             args.workers, args.timeout, args.retries, args.rps,
                             ok_count=len(payload_rows_ok), err_count=len(payload_rows_err))

if __name__ == "__main__":
    main()
