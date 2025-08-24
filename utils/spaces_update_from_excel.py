#!/usr/bin/env python3
# utils/spaces_update_from_excel.py
# ------------------------------------------------------------------------------
# Actualizador masivo de ESPACIOS (y cambio de SITE si es necesario) para SDP On-Prem v3.
# - Lee la hoja "SpacesUpdate" con columnas sugeridas:
#   AssetID, Name, AssetTag, OrgSerialNumber, SiteID, SiteName, SpaceID, SpaceName, ClearSpace
# - Si cambia el SITE, limpia el SPACE antes de mover (para evitar "Space de otro Site").
# - Si solo viene SpaceName, intenta resolver ID por nombre (opcionalmente acotado por Site).
# - NO toca otros campos (name, product, UDFs, etc.). Eso lo hace tu import_from_excel.py original.
#
# Uso:
#   python3 utils/spaces_update_from_excel.py --file utils/data.xlsx --sheet SpacesUpdate \
#       --progress utils/progreso_spaces.csv --verify --show --rps 2
# ------------------------------------------------------------------------------

import os
import sys
import time
import csv
import json
import math
import argparse
from datetime import datetime
from typing import Dict, Any, Optional, List, Tuple

import pandas as pd
from zoneinfo import ZoneInfo
from pathlib import Path
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from Models.SDP_Client import http_get, list_params  # usamos el cliente ya configurado
from Models.SDP_Assets import update_asset, find_assets_by_name

# ---------------- Config ----------------
SDP_TZ = ZoneInfo(os.getenv("SDP_TIMEZONE", "America/Lima"))
CACHE_PATH = "utils/asset_cache.json"
REF_CACHE_PATH = "utils/ref_cache_spaces.json"  # caché ligero para sites/spaces

# ---------------- Utils ----------------
def is_na(v) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    s = str(v).strip()
    return s == "" or s.upper() in ("NAN", "NONE", "NULL")

def coerce_int(x) -> Optional[int]:
    try:
        if is_na(x):
            return None
        return int(str(x).strip())
    except Exception:
        return None

def write_progress(progress_path: Optional[str], row_idx: int, status: str, message: str, aid: Optional[int] = None):
    if not progress_path:
        return
    header = not os.path.exists(progress_path)
    with open(progress_path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if header:
            w.writerow(["timestamp", "row_index", "asset_id", "status", "message"])
        w.writerow([datetime.now().isoformat(), row_idx, aid or "", status, message])

def rate_limit_sleep(last_ts: float, rps: float) -> float:
    if rps <= 0:
        return time.time()
    min_interval = 1.0 / rps
    now = time.time()
    elapsed = now - last_ts
    if elapsed < min_interval:
        time.sleep(min_interval - elapsed)
    return time.time()

# ---------------- Caché simple de refs ----------------
_REF = {"sites": {}, "spaces": {}}
_DIRTY = False

def _ref_load():
    if os.path.exists(REF_CACHE_PATH):
        try:
            with open(REF_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            for b in ("sites", "spaces"):
                if isinstance(data.get(b), dict):
                    _REF[b].update({str(k): str(v) for k, v in data[b].items()})
        except Exception:
            pass

def _ref_save():
    global _DIRTY
    if not _DIRTY:
        return
    os.makedirs(os.path.dirname(REF_CACHE_PATH), exist_ok=True)
    tmp = REF_CACHE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_REF, f, ensure_ascii=False, indent=2)
    os.replace(tmp, REF_CACHE_PATH)
    _DIRTY = False

def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = " ".join(s.replace("\u00a0", " ").split())
    return s.strip().lower()

def _search_list(endpoint: str, search_fields: Dict[str, Any], page_size=200, max_pages=3) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        params = list_params(page=page, page_size=page_size, search_fields=search_fields)
        resp = http_get(endpoint, params=params, timeout=30)
        try:
            data = resp.json() or {}
        except Exception:
            break
        arr = None
        for k in ("sites", "spaces", "list"):
            if isinstance(data.get(k), list):
                arr = data[k]
                break
        if arr is None:
            for v in data.values():
                if isinstance(v, list):
                    arr = v
                    break
        if arr:
            out.extend(arr)
        li = data.get("list_info") or {}
        if not bool(li.get("has_more_rows")):
            break
    return out

def _lookup_site_id_by_name(name: str) -> Optional[str]:
    if not name:
        return None
    key = _norm(name)
    if key in _REF["sites"]:
        return _REF["sites"][key]
    found = _search_list("/api/v3/sites", {"name": name})
    for it in found:
        if _norm(it.get("name")) == key and it.get("id"):
            _REF["sites"][key] = str(it["id"])
            global _DIRTY
            _DIRTY = True
            return str(it["id"])
    return None

def _lookup_space_id(space_name: str, site_id_hint: Optional[str]) -> Optional[str]:
    if not space_name:
        return None
    nkey = _norm(space_name)
    ckey = f"{site_id_hint or ''}:{nkey}"
    if ckey in _REF["spaces"]:
        return _REF["spaces"][ckey]
    sf = {"name": space_name}
    if site_id_hint:
        sf["site.id"] = str(site_id_hint)
    found = _search_list("/api/v3/spaces", sf)
    chosen = None
    for it in found:
        nm = it.get("name"); _id = it.get("id")
        sid = (it.get("site") or {}).get("id")
        if nm and _id and _norm(nm) == nkey and (not site_id_hint or str(sid) == str(site_id_hint)):
            chosen = str(_id); break
    if chosen:
        _REF["spaces"][ckey] = chosen
        global _DIRTY
        _DIRTY = True
    return chosen

# ---------------- Asset helpers ----------------
def get_asset(aid: int) -> Dict[str, Any]:
    resp = http_get(f"/api/v3/assets/{aid}")
    try:
        data = resp.json() or {}
        return data.get("asset") or data
    except Exception:
        return {}

def load_cache(path=CACHE_PATH) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def find_id_with_cache(name: Optional[str], tag: Optional[str], serial: Optional[str],
                       cache: Optional[List[Dict[str, Any]]] = None) -> Optional[int]:
    if not cache:
        return None
    name_norm = name.strip().lower() if name else None
    tag_norm = tag.strip().lower() if tag else None
    serial_norm = serial.strip().lower() if serial else None
    for it in cache:
        if name_norm and it.get("name") and str(it["name"]).strip().lower() == name_norm:
            return coerce_int(it.get("id"))
        if tag_norm and it.get("asset_tag") and str(it["asset_tag"]).strip().lower() == tag_norm:
            return coerce_int(it.get("id"))
        if serial_norm and it.get("org_serial_number") and str(it["org_serial_number"]).strip().lower() == serial_norm:
            return coerce_int(it.get("id"))
    return None

def lookup_asset_id(name: Optional[str], tag: Optional[str], serial: Optional[str],
                    cache: Optional[List[Dict[str, Any]]] = None,
                    exact: bool = True) -> Optional[int]:
    aid = find_id_with_cache(name, tag, serial, cache=cache)
    if aid:
        return aid
    if name and not is_na(name):
        res = find_assets_by_name(str(name).strip(), exact=exact, limit=50, page=1)
        if res.get("ok") and res.get("first"):
            return coerce_int(res["first"]["id"])
    if tag and not is_na(tag):
        params = list_params(page=1, page_size=50, search_fields={"asset_tag": str(tag).strip()})
        resp = http_get("/api/v3/assets", params=params)
        try:
            data = resp.json()
            for a in data.get("assets") or []:
                if str(a.get("asset_tag", "")).strip().lower() == str(tag).strip().lower():
                    return coerce_int(a.get("id"))
        except Exception:
            pass
    if serial and not is_na(serial):
        params = list_params(page=1, page_size=50, search_fields={"org_serial_number": str(serial).strip()})
        resp = http_get("/api/v3/assets", params=params)
        try:
            data = resp.json()
            for a in data.get("assets") or []:
                if str(a.get("org_serial_number", "")).strip().lower() == str(serial).strip().lower():
                    return coerce_int(a.get("id"))
        except Exception:
            pass
    return None

# ---------------- Core ----------------
def process_spaces(df: pd.DataFrame, dry: bool, rps: float, retries: int,
                   progress: Optional[str], show: bool, verify: bool):
    print(f"▶ SpacesUpdate: filas={len(df)} dry_run={dry}")
    cache = load_cache(CACHE_PATH)
    last_ts = 0.0
    ok_count = 0

    for idx, row in df.iterrows():
        aid = coerce_int(row.get("AssetID"))
        name = str(row.get("Name") or "").strip()
        tag = str(row.get("AssetTag") or "").strip()
        serial = str(row.get("OrgSerialNumber") or "").strip()

        if not aid:
            aid = lookup_asset_id(name or None, tag or None, serial or None, cache=cache, exact=True)
        if not aid:
            write_progress(progress, idx, "ERROR", "asset no encontrado")
            continue

        # target site
        target_site_id = str(row.get("SiteID")).strip() if not is_na(row.get("SiteID")) else None
        if not target_site_id and not is_na(row.get("SiteName")):
            target_site_id = _lookup_site_id_by_name(str(row["SiteName"]).strip())

        # target space
        target_space_id = str(row.get("SpaceID")).strip() if not is_na(row.get("SpaceID")) else None
        if not target_space_id and not is_na(row.get("SpaceName")):
            # usar hint del site si viene, sino el site actual
            cur = get_asset(aid)
            cur_site_id = str(((cur.get("site") or {}).get("id") or "")) or None
            hint = target_site_id or cur_site_id
            target_space_id = _lookup_space_id(str(row["SpaceName"]).strip(), hint)

        clear_flag = False
        if not is_na(row.get("ClearSpace")):
            val = str(row.get("ClearSpace")).strip().lower()
            clear_flag = val in ("1", "true", "yes", "y", "si", "sí")

        cur = get_asset(aid)
        cur_site_id = str(((cur.get("site") or {}).get("id") or "")) or None
        cur_space_present = (cur.get("space") is not None)

        steps = []
        # 1) Limpieza de Space si se pidió
        if clear_flag and cur_space_present:
            steps.append(("clear_space", {"space": None}))

        # 2) Cambio de SITE si es distinto
        if target_site_id and target_site_id != cur_site_id:
            if cur_space_present and not clear_flag:
                # limpiar para evitar error de "space de otro site"
                steps.append(("pre_clear_space", {"space": None}))
            steps.append(("set_site", {"site": {"id": target_site_id}}))

        # 3) Setear SPACE si viene
        if target_space_id:
            steps.append(("set_space", {"space": {"id": target_space_id}}))

        if show:
            payloads = [p for (_label, p) in steps]
            print("PAYLOAD→", json.dumps(payloads, ensure_ascii=False, indent=2))

        ok = True
        msg = "no-op"
        for (label, payload) in steps:
            for att in range(1, retries + 2):
                try:
                    last_ts = rate_limit_sleep(last_ts, rps)
                    if dry:
                        ok = True
                        msg = f"[dry-run] {label}"
                        break
                    resp = update_asset(aid, payload)
                    ok = bool(resp.get("ok"))
                    msg = f"{label} OK" if ok else f"{label} failed: {resp}"
                    if ok and label in ("pre_clear_space", "clear_space"):
                        time.sleep(0.2)  # dar tiempo a persistir
                    break
                except Exception as e:
                    ok = False
                    msg = f"{label} exception: {e}"
                    time.sleep(0.5 * att)
            if not ok:
                break

        if verify and ok:
            after = get_asset(aid)
            ver = []
            if target_site_id:
                got = str(((after.get("site") or {}).get("id") or ""))
                if got != str(target_site_id):
                    ver.append(f"site: exp {target_site_id} != got {got}")
            if target_space_id:
                got = str(((after.get("space") or {}).get("id") or ""))
                if got != str(target_space_id):
                    ver.append(f"space: exp {target_space_id} != got {got}")
            if ver:
                msg += " | VERIFY DIFFS: " + "; ".join(ver)
            else:
                msg += " | VERIFY OK"

        write_progress(progress, idx, "OK" if ok else "ERROR", msg, aid=aid)
        if ok:
            ok_count += 1

    _ref_save()
    print(f"✅ SpacesUpdate terminado. ok={ok_count} (dry_run={dry})")

def main():
    ap = argparse.ArgumentParser(description="Actualizador masivo de Space/Site desde Excel (SDP v3)")
    ap.add_argument("--file", default="utils/data.xlsx", help="Ruta del Excel")
    ap.add_argument("--sheet", default="SpacesUpdate", help="Nombre de la hoja con datos")
    ap.add_argument("--dry-run", action="store_true", help="Simular sin escribir")
    ap.add_argument("--limit-rows", type=int, default=None, help="Procesar solo N filas")
    ap.add_argument("--rps", type=float, default=6.0, help="Solicitudes por segundo")
    ap.add_argument("--retries", type=int, default=3, help="Reintentos por paso")
    ap.add_argument("--progress", default=None, help="CSV de progreso")
    ap.add_argument("--verify", action="store_true", help="Leer y verificar cambios")
    ap.add_argument("--show", action="store_true", help="Mostrar payload(s) a enviar")
    args = ap.parse_args()

    if not os.path.exists(args.file):
        print(f"⚠️ No existe archivo Excel: {args.file}"); sys.exit(1)

    xls = pd.ExcelFile(args.file)
    if args.sheet not in xls.sheet_names:
        print(f"⚠️ Hoja '{args.sheet}' no existe en el Excel."); sys.exit(1)

    _ref_load()
    df = pd.read_excel(args.file, sheet_name=args.sheet)
    if args.limit_rows:
        df = df.head(args.limit_rows)

    print("➡️ Iniciando spaces_update_from_excel ...")
    process_spaces(df, args.dry_run, args.rps, args.retries, args.progress, args.show, args.verify)

if __name__ == "__main__":
    main()
