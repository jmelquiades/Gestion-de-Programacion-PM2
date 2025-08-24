#!/usr/bin/env python3
# utils/contracts_update_from_excel.py
# ------------------------------------------------------------------------------
# MASIVO: CONTRATOS ↔ ACTIVOS (SDP On-Prem API v3)
#
# Hoja: ContractsUpdate
# Columnas:  Name | AssetTag | OrgSerialNumber | ContractName | Action | DetachOnly
#
# Acciones:
#   add + ContractName        → asocia (SIN CAMBIOS)
#   detach + ContractName     → quita ese contrato del activo (SIN CAMBIOS)
#   clear (o DetachOnly=1)    → deja el activo sin contrato (mejorado: verificación manda)
# ------------------------------------------------------------------------------

import os, sys, csv, json, time, math, argparse
from typing import Optional, Tuple
import pandas as pd
import requests
from pathlib import Path

# ----- imports de tu proyecto -----
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
from Models.SDP_Assets import update_asset, find_assets_by_name  # type: ignore
from Models.SDP_Client import http_get, list_params              # type: ignore

# ----- HTTP base -----
BASE_URL  = os.getenv("SDP_BASE_URL", "").rstrip("/")
AUTHTOKEN = os.getenv("SDP_AUTHTOKEN")
PORTALID  = os.getenv("SDP_PORTALID")
VERIFY_TLS = os.getenv("SDP_VERIFY_TLS", "false").strip().lower() in ("1","true","yes")

S = requests.Session()
HDR = {}
if AUTHTOKEN: HDR["authtoken"] = AUTHTOKEN
if PORTALID:  HDR["PORTALID"]  = PORTALID

def _abs(p: str) -> str:
    if p.startswith("http"): return p
    if not BASE_URL: raise RuntimeError("Faltan SDP_BASE_URL/SDP_AUTHTOKEN/SDP_PORTALID")
    return BASE_URL + (p if p.startswith("/") else "/" + p)

def _req(method: str, path: str, *, json_body=None, data=None, timeout=30):
    return S.request(method=method.upper(), url=_abs(path), headers=HDR,
                     json=json_body, data=data, timeout=timeout, verify=VERIFY_TLS)

# ----- utils -----
def is_na(v) -> bool:
    if v is None: return True
    if isinstance(v, float) and math.isnan(v): return True
    s = str(v).strip()
    return s == "" or s.upper() in ("NAN","NONE","NULL")

def coerce_int(x) -> Optional[int]:
    try:
        if is_na(x): return None
        return int(str(x).strip())
    except Exception:
        return None

def write_progress(path: Optional[str], row_idx: int, status: str, msg: str, aid: Optional[int]=None):
    if not path: return
    head = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if head: w.writerow(["timestamp","row_index","asset_id","status","message"])
        from datetime import datetime
        w.writerow([datetime.now().isoformat(), row_idx, aid or "", status, msg])

def _normalize(s: str) -> str:
    return " ".join(str(s).split()).strip().lower()

# ----- lookups -----
def lookup_asset_id(name: Optional[str], tag: Optional[str], serial: Optional[str]) -> Optional[int]:
    # 1) por Name
    if name and not is_na(name):
        try:
            res = find_assets_by_name(str(name).strip(), exact=True, limit=50, page=1)
            if res.get("ok") and res.get("first"):
                return coerce_int(res["first"]["id"])
        except Exception:
            pass
    # 2) por AssetTag
    if tag and not is_na(tag):
        params = list_params(page=1, page_size=50, search_fields={"asset_tag": str(tag).strip()})
        try:
            data = http_get("/api/v3/assets", params=params).json()
            for a in data.get("assets") or []:
                if str(a.get("asset_tag","")).strip().lower() == str(tag).strip().lower():
                    return coerce_int(a.get("id"))
        except Exception:
            pass
    # 3) por OrgSerialNumber
    if serial and not is_na(serial):
        params = list_params(page=1, page_size=50, search_fields={"org_serial_number": str(serial).strip()})
        try:
            data = http_get("/api/v3/assets", params=params).json()
            for a in data.get("assets") or []:
                if str(a.get("org_serial_number","")).strip().lower() == str(serial).strip().lower():
                    return coerce_int(a.get("id"))
        except Exception:
            pass
    return None

def lookup_contract_id_by_name(name: str) -> Optional[str]:
    """Exacto; si no, intenta contains cuando hay un único match."""
    if is_na(name): return None
    target = _normalize(name)
    candidates = []
    for page in range(1, 6):
        params = list_params(page=page, page_size=200, search_fields={"name": name})
        try:
            data = http_get("/api/v3/contracts", params=params, timeout=30).json()
        except Exception:
            break
        items = data.get("contracts") or data.get("list") or []
        for c in items:
            nm = str(c.get("name",""))
            if _normalize(nm) == target:
                return str(c.get("id"))
            if target in _normalize(nm):
                candidates.append((nm, str(c.get("id"))))
        if not bool((data.get("list_info") or {}).get("has_more_rows")):
            break
    if len(candidates) == 1:
        return candidates[0][1]
    return None

def get_asset_contract_id(aid: int) -> Optional[str]:
    try:
        data = http_get(f"/api/v3/assets/{aid}").json()
        a = data.get("asset") or data
        c = a.get("contract")
        if isinstance(c, dict) and c.get("id"):
            return str(c["id"])
    except Exception:
        pass
    return None

# ----- ADD (SIN CAMBIOS) -----
def assoc_add(aid: int, contract_id: str, *, debug: bool=False) -> Tuple[bool,str]:
    try:
        body = {"assets":[{"id": aid}]}
        r = _req("POST", f"/api/v3/contracts/{contract_id}/assets", json_body=body)
        if debug: print(f"[debug] POST contracts/{contract_id}/assets → {r.status_code}")
        if 200 <= r.status_code < 300: return True, "associated via POST /assets"
    except Exception:
        pass
    try:
        payload = {"contract": {"assets":[{"id": aid}]}}
        r = _req("PUT", f"/api/v3/contracts/{contract_id}",
                 data={"input_data": json.dumps(payload, ensure_ascii=False)})
        if debug: print(f"[debug] PUT contracts/{contract_id} input_data → {r.status_code} {r.text[:120]}")
        if 200 <= r.status_code < 300: return True, "associated via PUT input_data"
        return False, f"add failed: {r.text}"
    except Exception as e:
        return False, f"add exception: {e}"

# ----- helpers de detach usados por detach y clear -----
def _try_detach_endpoints(aid: int, cid: str, debug: bool=False) -> Tuple[bool,str]:
    # 1) DELETE /contracts/{cid}/assets/{aid}
    try:
        r = _req("DELETE", f"/api/v3/contracts/{cid}/assets/{aid}")
        if debug: print(f"[debug] DELETE contracts/{cid}/assets/{aid} → {r.status_code}")
        if 200 <= r.status_code < 300: return True, "detached via DELETE /assets/{aid}"
    except Exception:
        pass
    # 2) POST /contracts/{cid}/remove_assets
    try:
        r = _req("POST", f"/api/v3/contracts/{cid}/remove_assets",
                 json_body={"assets":[{"id": aid}]})
        if debug: print(f"[debug] POST contracts/{cid}/remove_assets → {r.status_code}")
        if 200 <= r.status_code < 300: return True, "detached via remove_assets"
    except Exception:
        pass
    # 3) POST /contracts/{cid}/disassociate_assets
    try:
        r = _req("POST", f"/api/v3/contracts/{cid}/disassociate_assets",
                 json_body={"assets":[{"id": aid}]})
        if debug: print(f"[debug] POST contracts/{cid}/disassociate_assets → {r.status_code}")
        if 200 <= r.status_code < 300: return True, "detached via disassociate_assets"
    except Exception:
        pass
    # 4) PUT remove_assets
    try:
        payload = {"contract":{"remove_assets":[{"id": aid}]}}
        r = _req("PUT", f"/api/v3/contracts/{cid}",
                 data={"input_data": json.dumps(payload, ensure_ascii=False)})
        if debug: print(f"[debug] PUT contracts/{cid} remove_assets → {r.status_code} {r.text[:120]}")
        if 200 <= r.status_code < 300: return True, "detached via PUT remove_assets"
    except Exception:
        pass
    # 5) PUT lista completa SIN el asset (si la lista no es gigante)
    try:
        r = _req("GET", f"/api/v3/contracts/{cid}")
        data = r.json()
        assets = (data.get("contract") or {}).get("assets") or []
        if len(assets) <= 2000:
            new_assets = [a for a in assets if str(a.get("id")) != str(aid)]
            payload = {"contract": {"assets": [{"id": a.get("id")} for a in new_assets]}}
            r2 = _req("PUT", f"/api/v3/contracts/{cid}",
                      data={"input_data": json.dumps(payload, ensure_ascii=False)})
            if debug: print(f"[debug] PUT contracts/{cid} full-list(-asset) → {r2.status_code}")
            if 200 <= r2.status_code < 300: return True, "detached via PUT full-list"
    except Exception:
        pass
    return False, "detach endpoints not accepted"

# ----- DETACH (SIN CAMBIOS) -----
def assoc_detach(aid: int, cid: str, *, debug: bool=False) -> Tuple[bool,str]:
    ok, note = _try_detach_endpoints(aid, cid, debug=debug)
    if ok: return True, note
    # último recurso: probar update_asset con variaciones conocidas
    for attempt in ({"contract_id": ""}, {"contract_id": None}, {"contract": None}):
        try:
            resp = update_asset(aid, attempt)
            if resp.get("ok"): return True, "detached via asset update"
        except Exception:
            pass
    return False, note

# ----- CLEAR (mejorado: usa endpoints de contrato y si verificación es OK, se considera OK) -----
def assoc_clear_all(aid: int, debug: bool=False) -> Tuple[bool,str]:
    current = get_asset_contract_id(aid)
    if current is None:
        return True, "no contracts to clear"
    ok, note = _try_detach_endpoints(aid, current, debug=debug)
    if ok: return True, "cleared"
    # fallback por compatibilidad
    for attempt in ({"contract_id": ""}, {"contract_id": None}, {"contract": None}):
        try:
            resp = update_asset(aid, attempt)
            if resp.get("ok"): return True, "cleared"
        except Exception:
            pass
    return False, note

# ----- Verify con reintentos -----
def verify_contract_is(aid: int, expect: Optional[str], cid_for_scan: Optional[str]=None,
                       retries=3, delay=0.6) -> bool:
    for _ in range(max(1,retries)):
        try:
            data = http_get(f"/api/v3/assets/{aid}").json()
            a = data.get("asset") or data
            got = None
            c = a.get("contract")
            if isinstance(c, dict) and c.get("id"):
                got = str(c["id"])
        except Exception:
            got = None

        if expect is None:
            ok1 = (got is None)
            ok2 = True
            if cid_for_scan:
                try:
                    r = _req("GET", f"/api/v3/contracts/{cid_for_scan}")
                    assets = (r.json().get("contract") or {}).get("assets") or []
                    ok2 = all(str(x.get("id")) != str(aid) for x in assets)
                except Exception:
                    ok2 = True
            if ok1 and ok2: return True
        else:
            if str(got) == str(expect): return True
        time.sleep(delay)
    return False

# ----- runner -----
def process_sheet(df: pd.DataFrame, *, dry_run: bool, rps: float, verify: bool,
                  progress: Optional[str], debug: bool) -> int:
    print(f"▶ ContractsUpdate: filas={len(df)} dry_run={dry_run}")
    ok = 0
    last = 0.0
    def throttle(ts: float)->float:
        if rps<=0: return time.time()
        need = 1.0/rps; now=time.time(); el=now-ts
        if el<need: time.sleep(need-el)
        return time.time()

    for i, row in df.iterrows():
        name  = str(row.get("Name") or "").strip()
        tag   = str(row.get("AssetTag") or "").strip()
        sn    = str(row.get("OrgSerialNumber") or "").strip()
        action= str(row.get("Action") or "").strip().lower()
        detach_only = str(row.get("DetachOnly") or "").strip().lower() in ("1","true","yes")
        cname = str(row.get("ContractName") or "").strip()

        if detach_only and not action: action = "clear"
        if not action: action = "add"

        aid = lookup_asset_id(name or None, tag or None, sn or None)
        if not aid:
            write_progress(progress, i, "ERROR", "asset not found by Name/AssetTag/OrgSerialNumber")
            continue

        cid = None
        if action in ("add","detach") and not is_na(cname):
            cid = lookup_contract_id_by_name(cname)
            if not cid:
                write_progress(progress, i, "ERROR", f"contract not found by ContractName='{cname}'", aid=aid)
                continue

        last = throttle(last)
        if dry_run:
            msg = {"add": f"[dry-run] add '{cname}'",
                   "detach": f"[dry-run] detach '{cname}'",
                   "clear": "[dry-run] clear all"}.get(action, f"[dry-run] {action}")
            write_progress(progress, i, "OK", msg, aid=aid); ok += 1
            continue

        if action == "add":
            success, note = assoc_add(aid, cid, debug=debug)  # type: ignore
            if verify and success:
                v = verify_contract_is(aid, cid, cid_for_scan=cid)
                note += " ; VERIFY " + ("OK" if v else "FAIL"); success &= v
            write_progress(progress, i, "OK" if success else "ERROR", note, aid=aid)
            if success: ok += 1

        elif action == "detach":
            success, note = assoc_detach(aid, cid, debug=debug)  # type: ignore
            if verify:
                v = verify_contract_is(aid, None, cid_for_scan=cid)
                note += " ; VERIFY " + ("OK" if v else "FAIL"); success &= v
            write_progress(progress, i, "OK" if success else "ERROR", note, aid=aid)
            if success: ok += 1

        elif action == "clear":
            cur_before = get_asset_contract_id(aid)
            success, note = assoc_clear_all(aid, debug=debug)
            if verify:
                v = verify_contract_is(aid, None, cid_for_scan=cur_before)
                note += " ; VERIFY " + ("OK" if v else "FAIL")
                # >>> Cambio clave: si la verificación es OK, damos por exitosa la operación <<< #
                success = v or success
            write_progress(progress, i, "OK" if success else "ERROR", note, aid=aid)
            if success: ok += 1

        else:
            write_progress(progress, i, "ERROR", f"unknown Action='{action}'", aid=aid)

    print(f"✅ ContractsUpdate terminado. ok={ok} (dry_run={dry_run})")
    return ok

def main():
    ap = argparse.ArgumentParser(description="CONTRATOS ↔ ACTIVOS masivo (SDP v3)")
    ap.add_argument("--file", default="utils/data.xlsx")
    ap.add_argument("--sheet", default="ContractsUpdate")
    ap.add_argument("--limit-rows", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--progress", default=None)
    ap.add_argument("--rps", type=float, default=4.0)
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.file):
        print(f"⚠️ No existe archivo Excel: {args.file}"); sys.exit(1)
    xls = pd.ExcelFile(args.file)
    if args.sheet not in xls.sheet_names:
        print(f"⚠️ La hoja '{args.sheet}' no está en el Excel."); sys.exit(1)
    df = pd.read_excel(args.file, sheet_name=args.sheet)
    if args.limit_rows: df = df.head(args.limit_rows)
    process_sheet(df, dry_run=args.dry_run, rps=args.rps, verify=args.verify,
                  progress=args.progress, debug=args.debug)

if __name__ == "__main__":
    main()
