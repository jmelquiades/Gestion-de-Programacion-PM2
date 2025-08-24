# Models/SDP_Assets.py
# ------------------------------------------------------------------------------
# CRUD de Activos (Assets) para SDP On-Prem (API v3) + helpers de búsqueda (lookup).
#
# Filtros de listado (depende del build):
#   - name               -> name
#   - product_type.name  -> type_name
#   - site.name          -> site_name
#
# Mapeos en update:
#   - updates["type_name"] -> asset.product_type.name
#   - updates["type_id"]   -> asset.product_type.id
#   - updates["site_name"] -> asset.site.name
#   - updates["site_id"]   -> asset.site.id
#   - y cualquier otro campo directo (name, serial_number, location, etc.)
#
# Helpers de lookup:
#   - find_assets_by_name(name, exact=True, ...)  -> lista coincidencias (matches) y first
#   - find_asset_id_by_name(name, exact=True, ...) -> solo el ID del primer match
#
# NOTAS:
#   - "search_fields.name" en el listado del servidor suele ser "contiene/empieza por".
#     Para igualdad exacta, se filtra del lado cliente (case-insensitive).
#   - Algunas builds devuelven el nombre en a["name"]; otras lo anidan como a["resource"]["name"].
#     _asset_display maneja ambos.
# ------------------------------------------------------------------------------

from typing import Optional, Dict, Any, List, Tuple
from .SDP_Client import http_get, http_post_form, http_put_form, list_params, debug_resp

# ------ Listado / Detalle -----------------------------------------------------

def get_assets(
    limit: int = 5,
    page: int = 1,
    name_contains: Optional[str] = None,
    type_name: Optional[str] = None,
    site_name: Optional[str] = None
) -> Dict[str, Any]:
    """
    Lista activos con paginación y filtros opcionales por nombre, tipo y sitio.
    - limit/page: se mapean a list_info.row_count/start_index en SDP
    - name_contains: usa search_fields.name (lado servidor, comportamiento 'contiene/empieza por')
    - type_name:     usa search_fields.product_type.name
    - site_name:     usa search_fields.site.name
    """
    sf: Dict[str, Any] = {}
    if name_contains:
        sf["name"] = name_contains
    if type_name:
        sf["product_type.name"] = type_name
    if site_name:
        sf["site.name"] = site_name

    params = list_params(page=page, page_size=limit, search_fields=sf or None)
    resp = http_get("/api/v3/assets", params=params)
    try:
        data = resp.json()
        return {"ok": True, "data": data, "page": page, "page_size": limit}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_assets")}

def get_asset(asset_id: int) -> Dict[str, Any]:
    """
    Lee un activo por ID.
    """
    resp = http_get(f"/api/v3/assets/{asset_id}")
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_asset")}

# ------ Creación --------------------------------------------------------------

def create_asset(name: str, type_name: str, site: str) -> Dict[str, Any]:
    """
    Crea un activo mínimo por NOMBRE de tipo y sitio.
    Si tu portal exige IDs, cambia product_type/site a {'id': '...'}.
    """
    payload = {
        "asset": {
            "name": name,
            "product_type": {"name": type_name},
            "site": {"name": site}
        }
    }
    resp = http_post_form("/api/v3/assets", payload)
    try:
        data = resp.json()
        new_id = (data.get("asset") or {}).get("id")
        return {"ok": True, "id": new_id, "data": data}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "create_asset")}

# ------ Actualización ---------------------------------------------------------

def update_asset(asset_id: int, updates: Dict[str, Any]) -> Dict[str, Any]:
    """
    Actualiza un activo con mapeos por nombre/ID y el resto directo.
    Ejemplos:
      updates = {"name": "Asset-Renombrado-API"}
      updates = {"location": "Nueva ubicación vía API"}
      updates = {"type_name": "Laptop"}     # -> asset.product_type.name
      updates = {"site_id": 715}            # -> asset.site.id
    """
    asset_payload: Dict[str, Any] = {}

    # Mapeos por nombre/ID a objetos anidados
    if "type_name" in updates:
        asset_payload.setdefault("product_type", {})["name"] = updates.pop("type_name")
    if "type_id" in updates:
        asset_payload.setdefault("product_type", {})["id"] = str(updates.pop("type_id"))
    if "site_name" in updates:
        asset_payload.setdefault("site", {})["name"] = updates.pop("site_name")
    if "site_id" in updates:
        asset_payload.setdefault("site", {})["id"] = str(updates.pop("site_id"))

    # El resto de claves van directas (name, serial_number, location, etc.)
    for k, v in list(updates.items()):
        asset_payload[k] = v

    payload = {"asset": asset_payload}
    resp = http_put_form(f"/api/v3/assets/{asset_id}", payload)
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "update_asset")}

# ------ Helpers de Lookup por nombre -----------------------------------------

def _asset_display(a: Dict[str, Any]) -> Tuple[Optional[int], str]:
    """
    Extrae (id, name) de un asset cualquiera, tolerando variaciones de esquema:
    - Preferimos a["id"], a["name"]
    - Fallback: a["resource"]["name"] si existiera en tu build
    """
    name = a.get("name") or (a.get("resource") or {}).get("name") or ""
    aid = a.get("id")
    try:
        aid = int(aid) if aid is not None else None
    except Exception:
        aid = None
    return aid, name

def find_assets_by_name(name: str, exact: bool = True, limit: int = 50, page: int = 1) -> Dict[str, Any]:
    """
    Busca activos por nombre usando 'search_fields.name' en el listado y
    aplica filtrado adicional si 'exact=True' (igualdad case-insensitive).

    Params:
      - name: texto a buscar (ej. "AACA-CA-1")
      - exact: True -> igualdad case-insensitive; False -> contiene (cliente)
      - limit/page: cuántas filas pedir al servidor para la búsqueda

    Devuelve:
      {
        "ok": True/False,
        "query": {"name":..., "exact":..., "limit":..., "page":...},
        "matches": [ {"id": ..., "name": "..."} , ... ],
        "first": {"id": ..., "name": "..."}  # si hay
        "debug": {...}  # solo si ok=False
      }
    """
    # 1) Pedimos a SDP una página con filtro de nombre (lado servidor)
    sf = {"name": name}
    params = list_params(page=page, page_size=limit, search_fields=sf)
    resp = http_get("/api/v3/assets", params=params)

    try:
        data = resp.json()
        raw_assets = data.get("assets", [])
    except Exception:
        return {
            "ok": False,
            "query": {"name": name, "exact": exact, "limit": limit, "page": page},
            "debug": debug_resp(resp, "find_assets_by_name"),
        }

    # 2) Normalizamos a (id, name) y aplicamos el matcheo exacto/contiene del lado cliente
    items: List[Dict[str, Any]] = []
    needle = (name or "").strip().lower()

    for a in raw_assets:
        aid, aname = _asset_display(a)
        if not aname:
            continue
        hay = aname.lower()
        matches = (hay == needle) if exact else (needle in hay)
        if matches and aid is not None:
            items.append({"id": aid, "name": aname})

    return {
        "ok": True,
        "query": {"name": name, "exact": exact, "limit": limit, "page": page},
        "matches": items,
        "first": (items[0] if items else None),
    }

def find_asset_id_by_name(name: str, exact: bool = True, limit: int = 50) -> Optional[int]:
    """
    Conveniencia: devuelve solo el primer ID encontrado (o None).
    Útil para scripts rápidos. Internamente usa find_assets_by_name.
    """
    result = find_assets_by_name(name=name, exact=exact, limit=limit, page=1)
    if result.get("ok") and result.get("first"):
        return result["first"]["id"]
    return None
# Reemplaza en Models/SDP_Assets.py

def _is_success(data: Dict[str, Any]) -> bool:
    """
    SDP suele enviar:
      data["response_status"] = {"status":"success", ...}  ó
      data["asset"] = {...}
    """
    if not isinstance(data, dict):
        return False
    rs = data.get("response_status") or {}
    st = (rs.get("status") or rs.get("status_code") or "").strip().lower()
    if st in ("success", "200", 200):
        return True
    if "asset" in data:
        return True
    return False

def update_asset(asset_id: int, updates: Dict[str, Any]) -> Dict[str, Any]:
    """
    Actualiza un activo con mapeos por nombre/ID y el resto directo.
    Retorna ok=True SOLO si la API confirma éxito.
    """
    asset_payload: Dict[str, Any] = {}

    # Mapeos por nombre/ID a objetos anidados
    if "type_name" in updates:
        asset_payload.setdefault("product_type", {})["name"] = updates.pop("type_name")
    if "type_id" in updates:
        asset_payload.setdefault("product_type", {})["id"] = str(updates.pop("type_id"))
    if "site_name" in updates:
        asset_payload.setdefault("site", {})["name"] = updates.pop("site_name")
    if "site_id" in updates:
        asset_payload.setdefault("site", {})["id"] = str(updates.pop("site_id"))

    # El resto directo (name, serial, asset_tag, location, udf_fields, product, etc.)
    for k, v in list(updates.items()):
        asset_payload[k] = v

    payload = {"asset": asset_payload}
    resp = http_put_form(f"/api/v3/assets/{asset_id}", payload)
    try:
        data = resp.json()
        ok = _is_success(data)
        out = {"ok": bool(ok), "data": data, "status": resp.status_code}
        if not ok:
            out["debug"] = debug_resp(resp, "update_asset")
        return out
    except Exception:
        return {"ok": False, "status": resp.status_code, "debug": debug_resp(resp, "update_asset:bad_json")}
