# Models/SDP_Contracts.py
from typing import Optional, Dict, Any
from .SDP_Client import http_get, debug_resp

def get_contract(contract_id: str) -> Dict[str, Any]:
    """
    Lee un contrato por ID.
    """
    resp = http_get(f"/api/v3/contracts/{contract_id}")
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_contract")}


def get_contracts_for_asset(asset_id: int) -> Dict[str, Any]:
    """
    Lista contratos asociados a un activo dado su ID.
    """
    resp = http_get(f"/api/v3/assets/{asset_id}/contracts")
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_contracts_for_asset")}


def get_vendor_if_base_programacion_for_asset(asset_id: int) -> Optional[str]:
    """
    Retorna el nombre del vendor SOLO si el contrato asociado al activo
    tiene el UDF 'Base de Programacion' (udf_pick_100004206) con valor 'SI'.
    """
    res = get_contracts_for_asset(asset_id)
    if not res.get("ok"):
        return None

    contracts = res["data"].get("contracts") or []
    for c in contracts:
        udf = c.get("udf_fields") or {}
        if udf.get("udf_pick_100004206") == "SI":
            vendor = (c.get("vendor") or {}).get("name")
            return vendor
    return None
