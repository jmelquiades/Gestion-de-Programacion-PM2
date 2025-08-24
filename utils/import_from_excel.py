#!/usr/bin/env python3
# utils/import_from_excel.py
# ------------------------------------------------------------------------------
# Importador masivo para SDP On-Prem (API v3) orientado a ACTIVOS (Assets).
# - "AssetsWide": actualiza activos existentes (1 activo por fila, varias columnas).
# - "AssetsNew": crea activos nuevos y luego actualiza campos opcionales de la misma fila.
# - "--create-if-missing" en AssetsWide: si no existe el activo, lo crea con Name/TypeName/SiteName.
#
# Features:
#   * Cache local (name/tag/serial → id) con filtros, guardado incremental y reanudación
#   * Caché persistente de referenciales (sites, tipos y productos) nombre→id
#   * Dry-run (ensayo sin escribir), RPS (rate limit), reintentos
#   * Backup de valores previos y CSV de progreso (resume)
#   * Verificación opcional post-update (--verify)
#   * Mostrar payload que se envía (--show-payload)
#   * Mapeo flexible columnas→payload (dot-notation para anidados)
#   * Auto-limpiar SPACE al cambiar SITE (--auto-clear-space-on-site-change)
#   * NUEVO: Resolver Space por nombre e **intentar asociar Contract** por separado
# ------------------------------------------------------------------------------

import os
import sys
import time
import json
import math
import csv
import argparse
from datetime import datetime
from typing import Dict, Any, Optional, List, Tuple

import pandas as pd
from zoneinfo import ZoneInfo
from pathlib import Path
import unicodedata

# --- Para que "Models" sea importable cuando ejecutas este script directamente ---
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

# Importa helpers del cliente SDP y modelo de Assets
# (http_post es opcional; si no existe, igual no romperá)
try:
    from Models.SDP_Client import http_get, http_post, list_params, debug_resp
except Exception:
    from Models.SDP_Client import http_get, list_params, debug_resp
    http_post = None  # type: ignore

from Models.SDP_Assets import update_asset, create_asset, find_assets_by_name

# ---------------- Config ----------------
CACHE_PATH = "utils/asset_cache.json"     # cache de assets (name/tag/serial → id)
REF_CACHE_PATH = "utils/ref_cache.json"   # cache persistente de sites/product_types/products/contracts/spaces

# Hora/TZ por defecto para fechas sin hora
DEFAULT_DATE_HOUR = int(os.getenv("SDP_DEFAULT_DATE_HOUR", "8"))  # 08:00:00
SDP_TZ = ZoneInfo(os.getenv("SDP_TIMEZONE", "America/Lima"))

# Mapeo columnas Excel → campos API (extensible con UDFs)
COLUMN_MAPPING_DEFAULT: Dict[str, str] = {
    # Identificadores y básicos
    "ResourceName": "name",
    "Name": "name",
    "Location": "location",
    "Org Serial Number": "org_serial_number",
    "OrgSerialNumber": "org_serial_number",
    "Asset Tag": "asset_tag",
    "AssetTag": "asset_tag",

    # Sitio y Tipo de producto (Product Type)
    "SiteName": "site.name",                # por nombre
    "SiteID": "site.id",                    # por id
    "ProductTypeName": "product_type.name",
    "ProductTypeID": "product_type.id",

    # Product (modelo)
    "ProductName": "product.name",
    "ProductID": "product.id",

    # NUEVO: Space (ubicación dentro del Site)
    "SpaceName": "space.name",
    "SpaceID": "space.id",

    # NUEVO: Contract (contrato vinculado) → se procesa por fuera del update
    "ContractName": "contract.name",
    "ContractID": "contract.id",

    # Alias anteriores
    "TypeName": "product_type.name",
    "TypeID": "product_type.id",
}

# === UDFs: coloca aquí las CLAVES reales de tu portal ===
UDF_KEYS = {
    "descripcion_activo": "udf_sline_100000317",
    "frec_predictivo":    "udf_pick_100000311",
    "frec_preventivo":    "udf_pick_100000312",
    "pm2_datetime":       "udf_date_100004203",
    "pm1_datetime":       "udf_date_100004202",
}

# Extiende mapping con nombres “amigables” → udf_fields.<clave>
if UDF_KEYS.get("descripcion_activo"):
    COLUMN_MAPPING_DEFAULT["UDF_DescripcionActivo"] = f"udf_fields.{UDF_KEYS['descripcion_activo']}"
if UDF_KEYS.get("frec_predictivo"):
    COLUMN_MAPPING_DEFAULT["UDF_FrecPredictivo"] = f"udf_fields.{UDF_KEYS['frec_predictivo']}"
if UDF_KEYS.get("frec_preventivo"):
    COLUMN_MAPPING_DEFAULT["UDF_FrecPreventivo"] = f"udf_fields.{UDF_KEYS['frec_preventivo']}"
if UDF_KEYS.get("pm2_datetime"):
    COLUMN_MAPPING_DEFAULT["UDF_PrimeraProgPM2"] = f"udf_fields.{UDF_KEYS['pm2_datetime']}"
if UDF_KEYS.get("pm1_datetime"):
    COLUMN_MAPPING_DEFAULT["UDF_PrimeraProgPM1"] = f"udf_fields.{UDF_KEYS['pm1_datetime']}"

# Mínimos para crear activos
REQUIRED_FOR_CREATE = ("Name", "TypeName", "SiteName")

# ---------------- Utils ----------------
def is_na(v) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    s = str(v).strip()
    return s == "" or s.upper() in ("NAN", "NONE", "NULL")

def set_nested(d: Dict[str, Any], dotted_key: str, value: Any):
    parts = dotted_key.split(".")
    cur = d
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = value

def to_epoch_ms(v) -> Optional[int]:
    """
    Convierte fecha/hora a epoch-ms.
    - Si es fecha sin hora → usa DEFAULT_DATE_HOUR (08:00).
    - Acepta pandas.Timestamp, Excel serial, strings comunes.
    - TZ aplicada: SDP_TZ.
    """
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None

    # pandas Timestamp
    if isinstance(v, pd.Timestamp):
        ts = v
        if ts.tzinfo is None:
            ts = ts.tz_localize(SDP_TZ)
        if ts.hour == 0 and ts.minute == 0 and ts.second == 0 and ts.microsecond == 0:
            ts = ts.replace(hour=DEFAULT_DATE_HOUR, minute=0, second=0, microsecond=0)
        return int(ts.timestamp() * 1000)

    # Excel serial
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        base = datetime(1899, 12, 30, tzinfo=SDP_TZ)
        dt = base + pd.to_timedelta(v, unit="D")
        if dt.hour == 0 and dt.minute == 0 and dt.second == 0 and dt.microsecond == 0:
            dt = dt.replace(hour=DEFAULT_DATE_HOUR)
        return int(dt.timestamp() * 1000)

    # string
    s = str(v).strip()
    if not s:
        return None

    # epoch ms directo
    if s.isdigit():
        try:
            return int(s)
        except Exception:
            return None

    # normaliza separadores raros
    s_norm = s.replace("T", " ").replace(".", " ")
    has_time = ":" in s_norm

    # con hora
    fmts_with_time = [
        "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
        "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
    ]
    if has_time:
        for fmt in fmts_with_time:
            try:
                dt = datetime.strptime(s_norm, fmt).replace(tzinfo=SDP_TZ)
                return int(dt.timestamp() * 1000)
            except Exception:
                pass

    # solo fecha → agrega hora por defecto
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            d = datetime.strptime(s_norm, fmt)
            dt = datetime(d.year, d.month, d.day, DEFAULT_DATE_HOUR, 0, 0, tzinfo=SDP_TZ)
            return int(dt.timestamp() * 1000)
        except Exception:
            pass

    return None

# Columnas del Excel tratadas como datetime → epoch-ms
DATE_INPUT_COLUMNS = {"UDF_PrimeraProgPM2", "UDF_PrimeraProgPM1"}

def dict_from_row(row: pd.Series, mapping: Dict[str, str]) -> Dict[str, Any]:
    """
    Construye el dict 'asset' desde una fila:
      - respeta dot-notation (site.name, product_type.id, udf_fields.X, etc.)
      - convierte columnas declaradas como fecha a epoch-ms
      - NO envía None
    """
    payload: Dict[str, Any] = {}
    for col, target in mapping.items():
        if col in row and not is_na(row[col]):
            val = row[col]
            if col in DATE_INPUT_COLUMNS:
                ms = to_epoch_ms(val)
                if ms is None:
                    continue
                # Igual que tu original: objeto {value, display_value} para UDF_DATE
                if target.startswith("udf_fields."):
                    set_nested(payload, target, {
                        "value": ms,
                        "display_value": datetime.fromtimestamp(ms/1000, tz=SDP_TZ).strftime("%Y-%m-%d %H:%M:%S")
                    })
                    continue
                else:
                    val = ms
            set_nested(payload, target, val)
    return payload

def coerce_int(x) -> Optional[int]:
    try:
        if is_na(x):
            return None
        return int(str(x).strip())
    except Exception:
        return None

# ---------------- Caché persistente de referenciales (sites/tipos/productos/contracts/spaces) ----
_REF_CACHE = {"sites": {}, "product_types": {}, "products": {}, "contracts": {}, "spaces": {}}
_REF_DIRTY = False

def _ref_load():
    if os.path.exists(REF_CACHE_PATH):
        try:
            with open(REF_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            for bucket in ("sites", "product_types", "products", "contracts", "spaces"):
                if isinstance(data.get(bucket), dict):
                    _REF_CACHE[bucket].update({str(k): str(v) for k, v in data[bucket].items()})
        except Exception:
            pass

def _ref_save_if_dirty():
    global _REF_DIRTY
    if not _REF_DIRTY:
        return
    os.makedirs(os.path.dirname(REF_CACHE_PATH), exist_ok=True)
    tmp = REF_CACHE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_REF_CACHE, f, ensure_ascii=False, indent=2)
    os.replace(tmp, REF_CACHE_PATH)
    _REF_DIRTY = False

def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = " ".join(s.replace("\u00a0", " ").split())
    return s.strip().lower()

def _extract_list(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    for k in ("sites", "site_list", "product_types", "products", "contracts", "spaces", "assets", "list"):
        if isinstance(data.get(k), list):
            return data[k]
    for v in data.values():
        if isinstance(v, list):
            return v
    return []

def _search_by_name(endpoint: str, name: str, page_size: int = 200, max_pages: int = 3, extra: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    extra = extra or {}
    for page in range(1, max_pages + 1):
        sf = {"name": name}
        sf.update(extra)
        params = list_params(page=page, page_size=page_size, search_fields=sf)
        resp = http_get(endpoint, params=params, timeout=30)
        try:
            data = resp.json()
        except Exception:
            break
        li = data.get("list_info") or {}
        lst = _extract_list(data)
        if lst:
            items.extend(lst)
        if not bool(li.get("has_more_rows")):
            break
    return items

def _bucket_for(endpoint: str) -> Tuple[str, Dict[str, str]]:
    if endpoint == "/api/v3/sites":
        return "sites", _REF_CACHE["sites"]
    if endpoint == "/api/v3/product_types":
        return "product_types", _REF_CACHE["product_types"]
    if endpoint == "/api/v3/products":
        return "products", _REF_CACHE["products"]
    if endpoint == "/api/v3/contracts":
        return "contracts", _REF_CACHE["contracts"]
    return "other", {}

def _lookup_id(endpoint: str, name: str) -> Optional[str]:
    global _REF_DIRTY
    if not name:
        return None
    key = _norm(name)
    _bucket_name, bucket = _bucket_for(endpoint)

    if key in bucket:
        return bucket[key]

    found = _search_by_name(endpoint, name, page_size=200, max_pages=3)
    for it in found:
        nm, _id = it.get("name"), it.get("id")
        if nm and _id:
            nkey = _norm(nm)
            if nkey not in bucket:
                bucket[nkey] = str(_id)
                _REF_DIRTY = True

    if key in bucket:
        return bucket[key]

    candidates = [vid for nrm, vid in bucket.items() if key in nrm]
    if len(candidates) == 1:
        return candidates[0]
    return None

def _lookup_contract_id(name: str) -> Optional[str]:
    return _lookup_id("/api/v3/contracts", name)

def _lookup_space_id(space_name: str, site_id: Optional[str]) -> Optional[str]:
    """
    Busca Space por nombre, opcionalmente acotado por site_id.
    Cache key: f"{site_id or ''}:{nombre_normalizado}"
    """
    global _REF_DIRTY
    if not space_name:
        return None

    nkey = _norm(space_name)
    skey = str(site_id) if site_id else ""
    cache_key = f"{skey}:{nkey}"
    bucket = _REF_CACHE["spaces"]

    if cache_key in bucket:
        return bucket[cache_key]

    extra = {"site.id": site_id} if site_id else None
    found = _search_by_name("/api/v3/spaces", space_name, page_size=200, max_pages=3, extra=extra or {})
    chosen = None
    for it in found:
        nm = it.get("name")
        _id = it.get("id")
        sid = (it.get("site") or {}).get("id")
        if nm and _id and _norm(nm) == nkey and (not site_id or str(sid) == str(site_id)):
            chosen = str(_id)
            break

    if chosen:
        bucket[cache_key] = chosen
        _REF_DIRTY = True
        return chosen
    return None

# ---------------- Helpers HTTP ----------------
def get_asset(aid: int) -> Dict[str, Any]:
    resp = http_get(f"/api/v3/assets/{aid}")
    try:
        data = resp.json() or {}
        return data.get("asset") or data
    except Exception:
        return {}

# --------- Asociación de Contract (separado del update del asset) ---------------
def _current_contract_id(aid: int) -> Optional[str]:
    a = get_asset(aid)
    c = a.get("contract") if isinstance(a, dict) else None
    if isinstance(c, dict) and c.get("id"):
        return str(c["id"])
    return None

def associate_contract(aid: int, contract_id: str) -> Tuple[bool, str]:
    """
    Intenta asociar un asset a un contrato usando endpoints conocidos.
    No envía 'contract' dentro del update del asset (eso causa 400 en tu instancia).
    """
    # Si ya está asociado, no hacemos nada
    cur = _current_contract_id(aid)
    if cur == str(contract_id):
        return True, "contract already associated"

    # 1) Intento por endpoint de contratos (variante A)
    if http_post:
        try:
            body = {"assets": [{"id": aid}]}
            resp = http_post(f"/api/v3/contracts/{contract_id}/assets", json=body, timeout=30)
            ok = 200 <= resp.status_code < 300
            if ok:
                return True, "contract associated (contracts/{id}/assets)"
        except Exception as e:
            pass

        # 2) Variante B vista en otras instalaciones
        try:
            body = {"assets": [{"id": aid}]}
            resp = http_post(f"/api/v3/contracts/{contract_id}/associate_assets", json=body, timeout=30)
            ok = 200 <= resp.status_code < 300
            if ok:
                return True, "contract associated (associate_assets)"
        except Exception:
            pass

    # 3) Último recurso: algunos builds aceptan update directo por id plano
    try:
        resp = update_asset(aid, {"contract_id": contract_id})
        if resp.get("ok"):
            return True, "contract associated via contract_id"
    except Exception:
        pass

    return False, "contract association failed (no endpoint accepted)"

# ---------------- Cache de activos ----------------
def build_cache(output=CACHE_PATH, page_size=200,
                max_pages: Optional[int] = None,
                max_items: Optional[int] = None,
                search_fields: Optional[Dict[str, Any]] = None,
                merge: bool = True,
                save_every: int = 100,
                page_sleep: float = 0.1):
    print(f"🔧 Construyendo cache → {output}")

    existing: Dict[str, Dict[str, Any]] = {}
    if merge and os.path.exists(output):
        try:
            with open(output, "r", encoding="utf-8") as f:
                prev = json.load(f) or []
            for it in prev:
                if "id" in it:
                    existing[str(it["id"])] = it
            print(f"  · Cache previo: {len(existing)} items")
        except Exception as e:
            print(f"  · Aviso: cache previo ilegible ({e}). Continuo desde cero.")

    page = 1
    added = 0
    updated = 0
    total_seen = 0
    last_error = None

    while True:
        for attempt in range(1, 6):
            try:
                params = list_params(page=page, page_size=page_size, search_fields=search_fields)
                resp = http_get("/api/v3/assets", params=params)
                data = resp.json()
                last_error = None
                break
            except Exception as e:
                last_error = e
                sleep_s = min(2 ** attempt, 10)
                print(f"  · Retry p{page} a{attempt}: {e} → sleep {sleep_s}s")
                time.sleep(sleep_s)
        if last_error:
            print(f"  · Abort p{page}: {last_error}")
            break

        arr = data.get("assets") or []
        for a in arr:
            total_seen += 1
            rid = str(a.get("id"))
            rec = {
                "id": a.get("id"),
                "name": a.get("name") or (a.get("resource") or {}).get("name"),
                "asset_tag": a.get("asset_tag"),
                "org_serial_number": a.get("org_serial_number"),
            }
            if merge and rid in existing:
                old = existing[rid]
                if (old.get("name") != rec["name"] or
                    old.get("asset_tag") != rec["asset_tag"] or
                    old.get("org_serial_number") != rec["org_serial_number"]):
                    existing[rid] = rec
                    updated += 1
            else:
                existing[rid] = rec
                added += 1

            if max_items and len(existing) >= max_items:
                break

        print(f"  · Página {page} OK (visto: {total_seen}, cache: {len(existing)}, +{added}/~{updated})")

        if page % save_every == 0:
            tmp = output + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(list(existing.values()), f, ensure_ascii=False, indent=2)
            os.replace(tmp, output)
            print(f"    ↳ Guardado parcial en {output}")

        if max_items and len(existing) >= max_items:
            break

        info = data.get("list_info") or {}
        if not bool(info.get("has_more_rows")):
            break

        page += 1
        if max_pages and page > max_pages:
            break

        if page_sleep:
            time.sleep(page_sleep)

    os.makedirs(os.path.dirname(output), exist_ok=True)
    with open(output, "w", encoding="utf-8") as f:
        json.dump(list(existing.values()), f, ensure_ascii=False, indent=2)
    print(f"✅ Cache guardado: total={len(existing)} (nuevos={added}, actualizados={updated})")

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

# ---------------- Lookups API ----------------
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

# ---------------- Verificación post-update ----------------
def _get_by_path(d: Dict[str, Any], dotted: str):
    cur = d
    for p in dotted.split("."):
        if not isinstance(cur, dict) or p not in cur:
            return None
        cur = cur[p]
    return cur

def _flatten(d: Dict[str, Any], prefix=""):
    out = {}
    for k, v in d.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out.update(_flatten(v, key))
        else:
            out[key] = v
    return out

def verify_changes(asset_id: int, expected: Dict[str, Any]) -> List[str]:
    resp = http_get(f"/api/v3/assets/{asset_id}")
    try:
        data = resp.json() or {}
        a = data.get("asset") or data
    except Exception:
        return ["no se pudo leer el activo para verificar"]
    flat = _flatten(expected)
    diffs = []
    for path, exp in flat.items():
        got = _get_by_path(a, path)
        if isinstance(exp, (int, float, str)) and isinstance(got, (int, float, str)):
            if str(exp) != str(got):
                diffs.append(f"{path}: '{exp}' != '{got}'")
        else:
            if exp != got:
                diffs.append(f"{path}: '{exp}' != '{got}'")
    return diffs

# ---------------- Helpers de ejecución ----------------
def rate_limit_sleep(last_ts: float, rps: float) -> float:
    if rps <= 0:
        return time.time()
    min_interval = 1.0 / rps
    now = time.time()
    elapsed = now - last_ts
    if elapsed < min_interval:
        time.sleep(min_interval - elapsed)
    return time.time()

def write_progress(progress_path: Optional[str], row_idx: int, status: str, message: str, aid: Optional[int] = None):
    if not progress_path:
        return
    header = not os.path.exists(progress_path)
    with open(progress_path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if header:
            w.writerow(["timestamp", "row_index", "asset_id", "status", "message"])
        w.writerow([datetime.now().isoformat(), row_idx, aid or "", status, message])

def backup_before(asset_id: int, fields: List[str]) -> Dict[str, Any]:
    resp = http_get(f"/api/v3/assets/{asset_id}")
    try:
        data = resp.json() or {}
        a = data.get("asset") or data
    except Exception:
        return {}
    out = {"id": asset_id}
    for k in fields:
        parts = k.split(".")
        cur = a
        for p in parts:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            else:
                cur = None
                break
        out[k] = cur
    return out

# ------------- Resolver referencias (añade Contract y Space) ----------------
def resolve_references(updates: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """
    Si llegan site/product_type/product/space/contract con 'name' pero sin 'id',
    intenta resolverlos (→ {'id': '...'}) y devuelve warnings si no pudo.
    """
    u = dict(updates)
    warnings: List[str] = []

    # Site
    if isinstance(u.get("site"), dict):
        s = u["site"]
        if "id" not in s and "name" in s:
            sid = _lookup_id("/api/v3/sites", str(s["name"]))
            if sid:
                u["site"] = {"id": sid}
            else:
                warnings.append(f"Site '{s['name']}' no resuelto")

    # Product Type
    if isinstance(u.get("product_type"), dict):
        pt = u["product_type"]
        if "id" not in pt and "name" in pt:
            tid = _lookup_id("/api/v3/product_types", str(pt["name"]))
            if tid:
                u["product_type"] = {"id": tid}
            else:
                warnings.append(f"ProductType '{pt['name']}' no resuelto")

    # Product
    if isinstance(u.get("product"), dict):
        p = u["product"]
        if "id" not in p and "name" in p:
            pid = _lookup_id("/api/v3/products", str(p["name"]))
            if pid:
                u["product"] = {"id": pid}
            else:
                warnings.append(f"Product '{p['name']}' no resuelto")

    # Contract (solo resolvemos; la asociación se hace fuera del update)
    if isinstance(u.get("contract"), dict):
        c = u["contract"]
        if "id" not in c and "name" in c:
            cid = _lookup_contract_id(str(c["name"]))
            if cid:
                u["contract"] = {"id": cid}
            else:
                warnings.append(f"Contract '{c['name']}' no resuelto")

    # Space (puede depender de Site)
    if isinstance(u.get("space"), dict):
        sp = u["space"]
        if "id" not in sp and "name" in sp:
            target_site_id = None
            if isinstance(u.get("site"), dict) and u["site"].get("id"):
                target_site_id = str(u["site"]["id"])
            sid = _lookup_space_id(str(sp["name"]), target_site_id)
            if sid:
                u["space"] = {"id": sid}
            else:
                detail = f"(site {target_site_id})" if target_site_id else "(site desconocido)"
                warnings.append(f"Space '{sp['name']}' no resuelto {detail}")

    return u, warnings

# ---------------- Procesadores ----------------
def process_assets_wide(df: pd.DataFrame, dry_run: bool, batch_size: int, rps: float,
                        retries: int, create_if_missing: bool,
                        progress_path: Optional[str], backup_path: Optional[str],
                        mapping: Dict[str, str], cache: Optional[List[Dict[str, Any]]] = None,
                        show_payload: bool = False, verify: bool = False,
                        auto_clear_space_on_site_change: bool = False):
    print(f"▶ AssetsWide: filas={len(df)} dry_run={dry_run} create_if_missing={create_if_missing}")
    last_ts = 0.0
    updated = 0
    created = 0

    for idx, row in df.iterrows():
        name = str(row.get("ResourceName") or row.get("Name") or "").strip()
        tag = str(row.get("Asset Tag") or row.get("AssetTag") or "").strip()
        serial = str(row.get("Org Serial Number") or row.get("OrgSerialNumber") or "").strip()
        aid = coerce_int(row.get("AssetID"))

        if not aid:
            aid = lookup_asset_id(name or None, tag or None, serial or None, cache=cache, exact=True)

        updates = dict_from_row(row, mapping)
        updates, ref_warnings = resolve_references(updates)  # nombre→id

        # ---- separa Contract del payload de update ----
        contract_id_to_set: Optional[str] = None
        if isinstance(updates.get("contract"), dict) and updates["contract"].get("id"):
            contract_id_to_set = str(updates["contract"]["id"])
            updates.pop("contract", None)

        # Base para crear si no existe
        base_for_create = {}
        if create_if_missing:
            for k in REQUIRED_FOR_CREATE:
                if k in df.columns and not is_na(row.get(k)):
                    base_for_create[k] = str(row[k]).strip()

        # Evita duplicar base cuando se crea
        for base_col in REQUIRED_FOR_CREATE:
            api_key = mapping.get(base_col)
            if api_key and api_key in updates:
                updates.pop(api_key, None)

        # Backup de valores previos
        if aid and backup_path and not dry_run and updates:
            prev = backup_before(aid, list(updates.keys()))
            header = not os.path.exists(backup_path)
            with open(backup_path, "a", newline="", encoding="utf-8") as fb:
                w = csv.writer(fb)
                if header:
                    w.writerow(["timestamp", "asset_id", "field", "old_value"])
                for k, v in prev.items():
                    if k == "id":
                        continue
                    w.writerow([datetime.now().isoformat(), aid, k, v])

        if show_payload:
            print("PAYLOAD→", json.dumps({"asset": updates}, ensure_ascii=False, indent=2))

        ok = False; msg = ""
        for attempt in range(1, retries + 2):
            try:
                last_ts = rate_limit_sleep(last_ts, rps)

                if not aid:
                    # crear si aplica
                    if create_if_missing and all(not is_na(base_for_create.get(k)) for k in REQUIRED_FOR_CREATE):
                        if dry_run:
                            ok, msg = True, f"[dry-run] create_asset(name={base_for_create['Name']}) + update"
                        else:
                            cresp = create_asset(base_for_create["Name"], base_for_create["TypeName"], base_for_create["SiteName"])
                            if cresp.get("ok"):
                                new_id = coerce_int(cresp.get("id"))
                                created += 1
                                if updates and new_id:
                                    uresp = update_asset(new_id, updates)
                                    ok = bool(uresp.get("ok"))
                                    msg = f"created id={new_id} + updated" if ok else f"created id={new_id} but update failed: {uresp}"
                                    aid = new_id
                                else:
                                    ok, msg = True, f"created id={new_id}"
                                    aid = new_id
                            else:
                                ok, msg = False, f"create failed: {cresp.get('debug') or cresp}"
                        break

                # ---- Actualización de activo existente ----
                if aid:
                    extra = ""

                    # Si hay cambio de SITE y el activo tiene SPACE, limpiar SPACE primero (si se pidió)
                    new_site_id = None
                    if isinstance(updates.get("site"), dict) and "id" in updates["site"]:
                        new_site_id = str(updates["site"]["id"])

                    if new_site_id and not dry_run:
                        cur = get_asset(aid)
                        cur_site_id = str(((cur.get("site") or {}).get("id") or ""))
                        space_present = cur.get("space") is not None
                        if space_present and new_site_id != cur_site_id:
                            if auto_clear_space_on_site_change:
                                # Limpiar SPACE
                                clr = update_asset(aid, {"space": None})
                                if not clr.get("ok"):
                                    ok = False
                                    msg = f"pre-update failed clearing space: {clr}"
                                    break
                                time.sleep(0.2)  # pequeña pausa
                                extra += " | SPACE cleared"
                            else:
                                ok = False
                                msg = ("site change blocked: asset has space in another site. "
                                       "Ejecuta con --auto-clear-space-on-site-change o limpia el Space en el Excel/SDP.")
                                break

                    if dry_run:
                        extra += (" | WARN: " + ", ".join(ref_warnings)) if ref_warnings else ""
                        ok, msg = True, f"[dry-run] update_asset(id={aid}, fields={list(updates.keys())}){extra}"
                    else:
                        resp = update_asset(aid, updates)
                        if resp.get("ok"):
                            if ref_warnings:
                                extra += " | WARN: " + ", ".join(ref_warnings)

                            # intentar asociación del contrato si vino en la fila
                            if contract_id_to_set:
                                ok_assoc, note = associate_contract(aid, contract_id_to_set)
                                extra += (" | " + note) if note else ""
                                if not ok_assoc:
                                    # no hacer fail del update por esto: lo dejamos como WARNING
                                    extra += " (WARN)"

                            if verify and updates:
                                diffs = verify_changes(aid, updates)
                                extra += (" | VERIFY OK" if not diffs else " | VERIFY DIFFS: " + "; ".join(diffs))
                            ok, msg = True, f"updated id={aid}{extra}"
                        else:
                            ok, msg = False, f"update failed: {resp.get('debug') or resp}"
                    break

            except Exception as e:
                ok, msg = False, f"exception: {e}"
                time.sleep(0.5 * attempt)

        write_progress(progress_path, idx, "OK" if ok else "ERROR", msg, aid=aid)
        if ok and aid:
            updated += 1

        if (idx + 1) % 100 == 0:
            print(f"  · Progreso: {idx+1}/{len(df)}")

    print(f"✅ AssetsWide terminado. updated={updated} created={created} (dry_run={dry_run})")

def process_assets_new(df: pd.DataFrame, dry_run: bool, batch_size: int, rps: float,
                       retries: int, progress_path: Optional[str],
                       mapping: Dict[str, str],
                       show_payload: bool = False, verify: bool = False):
    print(f"▶ AssetsNew: filas={len(df)} dry_run={dry_run}")
    last_ts = 0.0
    created = 0

    for idx, row in df.iterrows():
        missing = [c for c in REQUIRED_FOR_CREATE if c not in df.columns or is_na(row.get(c))]
        if missing:
            write_progress(progress_path, idx, "ERROR", f"missing required cols: {missing}")
            continue

        name = str(row["Name"]).strip()
        tname = str(row["TypeName"]).strip()
        sname = str(row["SiteName"]).strip()

        updates = dict_from_row(row, mapping)
        for base_col in REQUIRED_FOR_CREATE:
            api_key = mapping.get(base_col)
            if api_key and api_key in updates:
                updates.pop(api_key, None)

        updates, ref_warnings = resolve_references(updates)

        # separa Contract del payload
        contract_id_to_set: Optional[str] = None
        if isinstance(updates.get("contract"), dict) and updates["contract"].get("id"):
            contract_id_to_set = str(updates["contract"]["id"])
            updates.pop("contract", None)

        if show_payload:
            print("PAYLOAD→", json.dumps({"asset": updates}, ensure_ascii=False, indent=2))

        ok = False; msg = ""; new_id = None
        for attempt in range(1, retries + 2):
            try:
                last_ts = rate_limit_sleep(last_ts, rps)
                if dry_run:
                    ok, msg = True, f"[dry-run] create_asset(name={name})" + (f" | WARN: {', '.join(ref_warnings)}" if ref_warnings else "")
                    break
                cresp = create_asset(name, tname, sname)
                if cresp.get("ok"):
                    new_id = coerce_int(cresp.get("id"))
                    created += 1
                    if updates and new_id:
                        uresp = update_asset(new_id, updates)
                        ok = bool(uresp.get("ok"))
                        extra = ""
                        if ref_warnings:
                            extra += " | WARN: " + ", ".join(ref_warnings)

                        # asociar contrato si vino
                        if new_id and contract_id_to_set:
                            ok_assoc, note = associate_contract(new_id, contract_id_to_set)
                            extra += (" | " + note) if note else ""
                            if not ok_assoc:
                                extra += " (WARN)"

                        if verify and ok and updates:
                            diffs = verify_changes(new_id, updates)
                            extra += (" | VERIFY OK" if not diffs else " | VERIFY DIFFS: " + "; ".join(diffs))
                        msg = (f"created id={new_id} + updated{extra}" if ok
                               else f"created id={new_id} but update failed: {uresp}")
                    else:
                        # incluso si no hay updates, intenta asociar contrato
                        extra = ""
                        if new_id and contract_id_to_set:
                            ok_assoc, note = associate_contract(new_id, contract_id_to_set)
                            extra += (" | " + note) if note else ""
                            if not ok_assoc:
                                extra += " (WARN)"
                        ok, msg = True, f"created id={new_id}{extra}"
                    break
                else:
                    ok, msg = False, f"create failed: {cresp.get('debug') or cresp}"
            except Exception as e:
                ok, msg = False, f"exception: {e}"
                time.sleep(0.5 * attempt)

        write_progress(progress_path, idx, "OK" if ok else "ERROR", msg, aid=new_id)

        if (idx + 1) % 100 == 0:
            print(f"  · Progreso: {idx+1}/{len(df)}")

    print(f"✅ AssetsNew terminado. created={created} (dry_run={dry_run})")

# ---------------- CLI ----------------
def main():
    ap = argparse.ArgumentParser(description="Importador masivo de Assets (SDP On-Prem v3)")
    ap.add_argument("--file", default="utils/data.xlsx", help="Ruta del Excel")
    ap.add_argument("--sheet-wide", dest="sheet_wide", default=None, help="Hoja para actualización (AssetsWide)")
    ap.add_argument("--sheet-new", dest="sheet_new", default=None, help="Hoja para creación masiva (AssetsNew)")
    ap.add_argument("--dry-run", action="store_true", help="Simular sin escribir en SDP")
    ap.add_argument("--limit-rows", type=int, default=None, help="Procesar solo N filas (debug)")
    ap.add_argument("--batch-size", type=int, default=500, help="Tamaño de lote (informativo)")
    ap.add_argument("--rps", type=float, default=6.0, help="Solicitudes por segundo (aprox)")
    ap.add_argument("--retries", type=int, default=3, help="Reintentos por fila")
    ap.add_argument("--progress", default=None, help="Archivo CSV de progreso")
    ap.add_argument("--backup-before", dest="backup_before", default=None, help="CSV para guardar valores previos (solo wide)")
    ap.add_argument("--build-cache", action="store_true", help="Construye cache local name/tag/serial → id")
    ap.add_argument("--create-if-missing", action="store_true", help="En AssetsWide: crear si no existe y hay columnas base")
    ap.add_argument("--show-payload", action="store_true", help="Muestra el payload final que se envía a SDP")
    ap.add_argument("--verify", action="store_true", help="Lee el activo después del update y valida cambios")
    ap.add_argument("--auto-clear-space-on-site-change", action="store_true",
                    help="Si cambia el Site y el activo tiene Space en otro Site, lo limpia antes del update")

    # Flags build-cache
    ap.add_argument("--cache-max-pages", type=int, default=None, help="Máximo de páginas a recorrer al construir caché")
    ap.add_argument("--cache-max-items", type=int, default=None, help="Máximo de ítems a guardar en caché")
    ap.add_argument("--cache-name-like", default=None, help="Filtro por nombre (search_fields.name) en build-cache")
    ap.add_argument("--cache-site", default=None, help="Filtro por sitio (search_fields.site.name) en build-cache")
    ap.add_argument("--cache-type", default=None, help="Filtro por tipo (search_fields.product_type.name) en build-cache")
    ap.add_argument("--cache-save-every", type=int, default=100, help="Guardar caché cada N páginas")
    ap.add_argument("--cache-page-size", type=int, default=200, help="Tamaño de página al pedir assets (row_count)")

    args = ap.parse_args()

    # Cargar caché de referenciales persistente
    _ref_load()

    # --- SOLO build-cache y salir ---
    if args.build_cache:
        sf: Dict[str, Any] = {}
        if args.cache_name_like:
            sf["name"] = args.cache_name_like
        if args.cache_site:
            sf["site.name"] = args.cache_site
        if args.cache_type:
            sf["product_type.name"] = args.cache_type

        build_cache(
            output=CACHE_PATH,
            page_size=args.cache_page_size,
            max_pages=args.cache_max_pages,
            max_items=args.cache_max_items,
            search_fields=sf or None,
            merge=True,
            save_every=args.cache_save_every,
            page_sleep=0.1,
        )
        _ref_save_if_dirty()
        return

    # --- Modo importación desde Excel ---
    if not os.path.exists(args.file):
        print(f"⚠️ No existe archivo Excel: {args.file}")
        sys.exit(1)

    xls = pd.ExcelFile(args.file)
    mapping = COLUMN_MAPPING_DEFAULT.copy()

    # AssetsWide
    if args.sheet_wide and args.sheet_wide in xls.sheet_names:
        dfw = pd.read_excel(args.file, sheet_name=args.sheet_wide)
        if args.limit_rows:
            dfw = dfw.head(args.limit_rows)
        cache = load_cache(CACHE_PATH)
        process_assets_wide(
            df=dfw,
            dry_run=args.dry_run,
            batch_size=args.batch_size,
            rps=args.rps,
            retries=args.retries,
            create_if_missing=args.create_if_missing,
            progress_path=args.progress,
            backup_path=args.backup_before,
            mapping=mapping,
            cache=cache,
            show_payload=args.show_payload,
            verify=args.verify,
            auto_clear_space_on_site_change=args.auto_clear_space_on_site_change,
        )
    elif args.sheet_wide:
        print(f"⚠️ Hoja '{args.sheet_wide}' no existe en el Excel.")

    # AssetsNew
    if args.sheet_new and args.sheet_new in xls.sheet_names:
        dfn = pd.read_excel(args.file, sheet_name=args.sheet_new)
        if args.limit_rows:
            dfn = dfn.head(args.limit_rows)
        process_assets_new(
            df=dfn,
            dry_run=args.dry_run,
            batch_size=args.batch_size,
            rps=args.rps,
            retries=args.retries,
            progress_path=args.progress,
            mapping=mapping,
            show_payload=args.show_payload,
            verify=args.verify,
        )
    elif args.sheet_new:
        print(f"⚠️ Hoja '{args.sheet_new}' no existe en el Excel.")

    if not args.sheet_wide and not args.sheet_new:
        print("ℹ️ No se especificó hoja. Usa --sheet-wide AssetsWide y/o --sheet-new AssetsNew")

    # Guardar referenciales si se poblaron
    _ref_save_if_dirty()

if __name__ == "__main__":
    main()
