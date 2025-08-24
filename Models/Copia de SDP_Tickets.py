# Models/SDP_Tickets.py
# ------------------------------------------------------------------------------
# CRUD de Tickets en SDP On-Prem (API v3), usando el cliente compartido.
#
# MAPEOS ÚTILES EN UPDATE:
#   updates["status_name"]     -> request.status.name
#   updates["status_id"]       -> request.status.id
#   updates["requester_email"] -> request.requester.email_id
#   (el resto de claves en 'updates' se incluyen tal cual dentro de request)
#
# EJEMPLOS DE USO DESDE FastAPI:
#   - GET /tickets?page=1&page_size=5&requester_email=...
#   - POST /tickets { requester_email, subject, description }
#   - PUT /tickets/{id} { "updates": { "status_name": "Asignado" } }
# ------------------------------------------------------------------------------

from typing import Optional, Dict, Any
from .SDP_Client import http_get, http_post_form, http_put_form, list_params, debug_resp

# ------ Lectura de tickets (lista + detalle) ------

def get_tickets(requester_email: Optional[str] = None, page: int = 1, page_size: int = 5) -> Dict[str, Any]:
    """
    Lista tickets con paginación y filtro opcional por solicitante (email).
    Traducción:
      page/page_size -> list_info.start_index/row_count
      requester_email -> search_fields.requester.email_id
    """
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
    """
    Lee un ticket por ID.
    """
    resp = http_get(f"/api/v3/requests/{ticket_id}")
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_ticket")}

# ------ Creación de tickets ------

def create_ticket(requester_email: str, subject: str, description: str) -> Dict[str, Any]:
    """
    Crea un ticket mínimo:
      - requester por email (debe existir en el portal)
      - template/site 'seguros' (ajustables a tu portal)
    """
    payload = {
        "request": {
            "subject": subject,
            "description": description,
            "requester": {"email_id": requester_email},
            "template": {"id": "100000001"},  # Default Request
            "site": {"id": "625"}             # LIMA OFICINA MCP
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
    """
    Actualiza campos del ticket.
    - Mapeo 'amigable' de campos (status_name/status_id/requester_email).
    - Cualquier otro campo en 'updates' se envía tal cual dentro de 'request'.
    """
    request_payload: Dict[str, Any] = {}

    # Mapeos prácticos
    if "status_name" in updates:
        request_payload["status"] = {"name": updates.pop("status_name")}
    if "status_id" in updates:
        request_payload["status"] = {"id": str(updates.pop("status_id"))}
    if "requester_email" in updates:
        request_payload["requester"] = {"email_id": updates.pop("requester_email")}

    # Copiamos el resto tal cual (subject, description, group, technician, etc.)
    for k, v in list(updates.items()):
        request_payload[k] = v

    payload = {"request": request_payload}
    resp = http_put_form(f"/api/v3/requests/{ticket_id}", payload)
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "update_ticket")}
