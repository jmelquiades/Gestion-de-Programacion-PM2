# Models/SDP_Tickets.py
# ------------------------------------------------------------------------------
# CRUD de Tickets en SDP On-Prem (API v3), usando el cliente compartido.
# Ahora soporta tanto creación simple (subject/description/email)
# como creación avanzada con payload completo.
# ------------------------------------------------------------------------------

from typing import Optional, Dict, Any
from .SDP_Client import http_get, http_post_form, http_put_form, list_params, debug_resp

# ------ Lectura de tickets (lista + detalle) ------

def get_tickets(requester_email: Optional[str] = None, page: int = 1, page_size: int = 5) -> Dict[str, Any]:
    search = {}
    if requester_email:
        search["requester.email_id"] = requester_email

    params = list_params(page=page, page_size=page_size, search_fields=search or None)
    resp = http_get("/api/v3/requests", params=params)

    try:
        return {"ok": True, "data": resp.json(), "page": page, "page_size": page_size}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_tickets")}


def get_ticket(ticket_id: int) -> Dict[str, Any]:
    resp = http_get(f"/api/v3/requests/{ticket_id}")
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_ticket")}

# ------ Creación de tickets ------

def create_ticket(requester_email: Optional[str] = None,
                  subject: Optional[str] = None,
                  description: Optional[str] = None,
                  payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Crea un ticket en SDP.
    - Caso simple: pasar requester_email, subject, description.
    - Caso avanzado: pasar payload completo {"request": {...}}.
    """
    if payload is None:
        if not (requester_email and subject and description):
            raise ValueError("Debes pasar (requester_email, subject, description) o un payload completo")

        payload = {
            "request": {
                "subject": subject,
                "description": description,
                "requester": {"email_id": requester_email},
                "template": {"id": "100000001"},  # Default Request
                "site": {"id": "625"}             # Default site
            }
        }

    resp = http_post_form("/api/v3/requests", payload)
    try:
        data = resp.json()
        new_id = (data.get("request") or {}).get("id")
        return {"ok": True, "id": new_id, "data": data}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "create_ticket")}

# ------ Actualización de tickets ------

def update_ticket(ticket_id: int, updates: Dict[str, Any]) -> Dict[str, Any]:
    request_payload: Dict[str, Any] = {}

    if "status_name" in updates:
        request_payload["status"] = {"name": updates.pop("status_name")}
    if "status_id" in updates:
        request_payload["status"] = {"id": str(updates.pop("status_id"))}
    if "requester_email" in updates:
        request_payload["requester"] = {"email_id": updates.pop("requester_email")}

    for k, v in list(updates.items()):
        request_payload[k] = v

    payload = {"request": request_payload}
    resp = http_put_form(f"/api/v3/requests/{ticket_id}", payload)
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "update_ticket")}
