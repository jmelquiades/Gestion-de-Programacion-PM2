"""
main.py
API de prueba con FastAPI para CRUD Tickets, Assets y CMDB (CI) en SDP On-Prem.

IDEA:
- FastAPI solo orquesta y valida entrada/salida.
- La lógica HTTP/SDP vive en Models/* y se reutiliza.
- Cada endpoint devuelve objetos con 'ok', 'data' y, si aplica, 'debug'.
"""

from typing import Optional
from fastapi import FastAPI, Query
from pydantic import BaseModel
from Models import SDP_Tickets, SDP_Assets, SDP_CMDB

app = FastAPI(
    title="SDP API Tester",
    description="CRUD para Tickets, Assets y CI (CMDB) en SDP On-Prem",
    version="2.0.0"
)

# ---------------- SCHEMAS (entrada) ----------------
class TicketIn(BaseModel):
    requester_email: str
    subject: str
    description: str

class TicketUpdate(BaseModel):
    updates: dict  # ver mapeos en SDP_Tickets.update_ticket

class AssetIn(BaseModel):
    name: str
    type_name: str
    site: str

class AssetUpdate(BaseModel):
    updates: dict  # ver mapeos en SDP_Assets.update_asset

class CIIn(BaseModel):
    name: str
    type_name: str

class CIUpdate(BaseModel):
    updates: dict  # ver mapeos en SDP_CMDB.update_ci


# ---------------- TICKETS ----------------
@app.get("/tickets")
def list_tickets(
    page: int = Query(1, description="Página (SDP usa start_index, aquí lo mapeamos)"),
    page_size: int = Query(5, description="Tamaño de página (row_count)"),
    requester_email: Optional[str] = Query(None, description="Filtrar por email del solicitante")
):
    """
    Lista tickets con paginación y filtrado opcional por solicitante.
    """
    return SDP_Tickets.get_tickets(requester_email=requester_email, page=page, page_size=page_size)

@app.get("/tickets/{ticket_id}")
def ticket_detail(ticket_id: int):
    """
    Lee un ticket por ID (detalle).
    """
    return SDP_Tickets.get_ticket(ticket_id)

@app.post("/tickets")
def ticket_create(ticket: TicketIn):
    """
    Crea ticket mínimo (usa plantilla/sitio 'seguros').
    Ajusta en SDP_Tickets.create_ticket si tu build exige otros IDs.
    """
    return SDP_Tickets.create_ticket(ticket.requester_email, ticket.subject, ticket.description)

@app.put("/tickets/{ticket_id}")
def ticket_update(ticket_id: int, ticket: TicketUpdate):
    """
    Actualiza ticket. Ejemplos:
      { "updates": { "subject": "Nuevo asunto" } }
      { "updates": { "status_name": "Asignado" } }
      { "updates": { "status_id": 100000002 } }
      { "updates": { "requester_email": "alguien@dominio.com" } }
    """
    return SDP_Tickets.update_ticket(ticket_id, ticket.updates)


# ---------------- ASSETS ----------------

# ---------------- ASSETS ----------------
from typing import Optional
from fastapi import Query
from pydantic import BaseModel
from Models import SDP_Assets

# … (aquí van AssetIn, AssetUpdate, y el resto de endpoints que ya tienes) …

class AssetUpdateBody(BaseModel):
    """
    Cuerpo genérico para actualizar un Asset sin usar path param.
    - id:     ID del activo en SDP (int)
    - updates: diccionario de cambios. Mapeos soportados en Models/SDP_Assets.update_asset:
        * "name": "nuevo nombre"
        * "location": "Nueva ubicación"
        * "type_name": "Laptop"       -> product_type.name
        * "type_id": 100000007        -> product_type.id
        * "site_name": "LIMA OFICINA MCP" -> site.name
        * "site_id": 715              -> site.id
        * … y cualquier otro campo directo permitido por tu build
    """
    id: int
    updates: dict

@app.post("/assets/update")
def asset_update_by_body(payload: AssetUpdateBody):
    """
    Actualiza un Asset recibiendo { id, updates } en el body.
    Útil para automatizaciones que ya traen el ID.
    Internamente: delega en Models/SDP_Assets.update_asset.
    """
    return SDP_Assets.update_asset(payload.id, payload.updates)



# ---------------- CMDB (CI) ----------------
@app.get("/cis")
def list_cis(limit: int = Query(5), page: int = Query(1)):
    """
    Lista CIs (ajusta PATH_BASE en SDP_CMDB si tu build usa /cis).
    """
    return SDP_CMDB.get_cis(limit, page)

@app.get("/cis/{ci_id}")
def ci_detail(ci_id: int):
    """
    Lee un CI por ID.
    """
    return SDP_CMDB.get_ci(ci_id)

@app.post("/cis")
def ci_create(ci: CIIn):
    """
    Crea un CI mínimo por NOMBRE de tipo (cambia a ID si tu portal lo exige).
    """
    return SDP_CMDB.create_ci(ci.name, ci.type_name)

@app.put("/cis/{ci_id}")
def ci_update(ci_id: int, ci: CIUpdate):
    """
    Actualiza un CI. Mapeos en SDP_CMDB.update_ci.
    """
    return SDP_CMDB.update_ci(ci_id, ci.updates)


# ---------------- CONEXIÓN ----------------
@app.get("/ping")
def ping():
    """
    Prueba de conectividad contra SDP On-Prem: hace un listado de 1 ticket.
    """
    try:
        resp = SDP_Tickets.get_tickets(page=1, page_size=1)
        return {"status": "ok", "message": "Conexión exitosa con SDP", "sample": resp}
    except Exception as e:
        # Devolvemos mensaje manejable por clientes
        return {"status": "error", "message": str(e)}

