# Models/SDP_CMDB.py
# ------------------------------------------------------------------------------
# CRUD de CI (CMDB) para SDP On-Prem (API v3).
#
# Ruta base:
#   Algunas instalaciones exponen "/ci", otras "/cis".
#   Ajusta PATH_BASE según tu build.
#
# Mapeos:
#   - updates["type_name"] -> ci.ci_type.name
#   - updates["type_id"]   -> ci.ci_type.id
#   - Resto directo dentro de 'ci'
# ------------------------------------------------------------------------------

from typing import Optional, Dict, Any
from .SDP_Client import http_get, http_post_form, http_put_form, list_params, debug_resp

PATH_BASE = "/api/v3/ci"   # Cambia a "/api/v3/cis" si tu build lo requiere

def get_cis(limit: int = 5, page: int = 1,
            name_contains: Optional[str] = None,
            type_name: Optional[str] = None) -> Dict[str, Any]:
    """
    Lista CIs con filtros por nombre y tipo.
    """
    sf = {}
    if name_contains:
        sf["name"] = name_contains
    if type_name:
        sf["ci_type.name"] = type_name

    params = list_params(page=page, page_size=limit, search_fields=sf or None)
    resp = http_get(PATH_BASE, params=params)
    try:
        data = resp.json()
        return {"ok": True, "data": data, "page": page, "page_size": limit}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_cis")}

def get_ci(ci_id: int) -> Dict[str, Any]:
    """
    Lee un CI por ID.
    """
    resp = http_get(f"{PATH_BASE}/{ci_id}")
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_ci")}

def create_ci(name: str, type_name: str) -> Dict[str, Any]:
    """
    Crea un CI mínimo por NOMBRE de tipo (ajusta a ID si tu portal lo exige).
    """
    payload = {
        "ci": {
            "name": name,
            "ci_type": {"name": type_name}
        }
    }
    resp = http_post_form(PATH_BASE, payload)
    try:
        data = resp.json()
        new_id = (data.get("ci") or {}).get("id")
        return {"ok": True, "id": new_id, "data": data}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "create_ci")}

def update_ci(ci_id: int, updates: Dict[str, Any]) -> Dict[str, Any]:
    """
    Actualiza un CI con mapeos por nombre/ID de tipo y el resto directo.
    """
    ci_payload: Dict[str, Any] = {}

    if "type_name" in updates:
        ci_payload.setdefault("ci_type", {})["name"] = updates.pop("type_name")
    if "type_id" in updates:
        ci_payload.setdefault("ci_type", {})["id"] = str(updates.pop("type_id"))

    for k, v in list(updates.items()):
        ci_payload[k] = v

    payload = {"ci": ci_payload}
    resp = http_put_form(f"{PATH_BASE}/{ci_id}", payload)
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "update_ci")}
