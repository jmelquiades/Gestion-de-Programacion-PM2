# Bitácora Extendida · SDP On‑Prem (Portal SSGG = 301)
**Fecha:** 2025-08-19 22:57:58 -05

> Documento integral con **código inline**, **comandos**, **troubleshooting**, **checklist** y **changelog**.  
> Todo lo conversado está consolidado aquí para que mañana retomes en 2 clics.

---

## Tabla de contenido
1. [Panorama y principios](#panorama-y-principios)
2. [Autenticación y headers](#autenticación-y-headers)
3. [Scripts y código completo](#scripts-y-código-completo)
   - [3.1 `test_connection.py` (final)](#31-test_connectionpy-final)
   - [3.2 `Models/SDP_Client.py`](#32-modelssdp_clientpy)
   - [3.3 `Models/SDP_Tickets.py`](#33-modelssdp_ticketspy)
   - [3.4 `Models/SDP_Assets.py` (con lookup)](#34-modelssdp_assetspy-con-lookup)
   - [3.5 `main.py` (FastAPI, con `/assets/update`)](#35-mainpy-fastapi-con-assetsupdate)
   - [3.6 `utils/import_from_excel.py` y plantilla](#36-utilsimport_from_excelpy-y-plantilla)
4. [Comandos útiles (cURL/CLI)](#comandos-útiles-curlcli)
5. [Ejecuciones masivas seguras (10k+)](#ejecuciones-masivas-seguras-10k)
6. [Troubleshooting](#troubleshooting)
7. [Checklist de operación](#checklist-de-operación)
8. [Changelog](#changelog)

---

## Panorama y principios
- Objetivo: **orquestar Tickets, Assets y CI** en SDP On‑Prem **API v3** para el portal **SSGG (PORTALID=301)**.  
- Patrones claves del build:
  - Envío **form-data** con **`input_data`** (JSON) en **POST/PUT**.
  - `portalId` va en **headers** (no query param).
  - `User-Agent` tipo `curl` evita respuestas distintas por WAF.
  - Notas: usar `show_to_requester` (no `is_private`).

---

## Autenticación y headers
Variables de entorno recomendadas (evitar hardcode de credenciales):
```bash
export SDP_BASE="https://servicedesk.chinalco.com.pe"
export SDP_API_KEY="TU_API_KEY"
export SDP_PORTAL_ID="301"
export SDP_VERIFY_SSL="0"   # 1 en producción con certs válidos
```
Headers efectivos en este build:
- `TECHNICIAN_KEY: <API_KEY>`
- `portalId: 301`
- `Accept: application/json`
- `User-Agent: curl/7.68.0`

---

## Scripts y código completo

### 3.1 `test_connection.py` (final)
```python
# test_connection.py
# ------------------------------------------------------------------------------
# OBJETIVO:
#   Script utilitario para interactuar con ServiceDesk Plus On-Premise (API v3)
#   en el portal SSGG (portalId=301). Permite:
#     - Listar tickets
#     - Crear un ticket
#     - Leer un ticket por ID
#     - Agregar una nota
#     - Actualizar asunto o estado
#
# CÓMO USAR (ejemplos):
#   python3 test_connection.py                     # Listar 5 tickets
#   python3 test_connection.py create              # Crear ticket mínimo y leerlo
#   python3 test_connection.py read 100005271      # Leer por ID
#   python3 test_connection.py note 100005271 "Texto de la nota"
#   python3 test_connection.py update_subject 100005271 "[API] Nuevo asunto"
#   python3 test_connection.py update_status 100005271 "En Proceso"         # por nombre
#   python3 test_connection.py update_status 100005271 100000002 id         # por id
#
# NOTAS CLAVE:
#   - SDP On-Prem v3 espera POST/PUT con cuerpo en 'input_data' (form-data).
#     Por eso NO usamos 'json=payload' en requests; enviamos form-data.
#   - 'portalId' DEBE ir en los HEADERS, no como query param.
#   - Emulamos User-Agent de curl para evitar respuestas distintas por agente.
#   - verify=False solo para pruebas; en prod, usar certificados válidos.
# ------------------------------------------------------------------------------

import os
import sys
import time
import json
import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# --- Config ---------------------------------------------------------------
SDP_BASE  = os.getenv("SDP_BASE", "https://servicedesk.chinalco.com.pe")
API_KEY   = os.getenv("SDP_API_KEY", "")
PORTAL_ID = os.getenv("SDP_PORTAL_ID", "301")
VERIFY_SSL = os.getenv("SDP_VERIFY_SSL", "0") in ("1", "true", "TRUE")

def _headers():
    """
    Headers obligatorios para SDP On-Prem v3.
    - TECHNICIAN_KEY: API Key del técnico.
    - portalId: ID del portal (SSGG=301).
    - Accept: Pedimos JSON.
    - User-Agent: imitamos curl para que el gateway/WAF no cambie la respuesta.
    """
    return {
        "TECHNICIAN_KEY": API_KEY,
        "portalId": PORTAL_ID,
        "Accept": "application/json",
        "User-Agent": "curl/7.68.0",
    }

# --- Utilidades HTTP ------------------------------------------------------
def _get(path):
    url = f"{SDP_BASE}{path}"
    resp = requests.get(url, headers=_headers(), verify=VERIFY_SSL, allow_redirects=False)
    _debug_resp(resp)
    return resp

def _post_form(path, payload_dict):
    """
    POST enviando 'input_data' como:
      1) x-www-form-urlencoded (data=...)
      2) fallback a multipart/form-data (files=...) si el primero no parsea a JSON.
    """
    url = f"{SDP_BASE}{path}"
    headers = _headers()

    data = {"input_data": json.dumps(payload_dict, ensure_ascii=False)}
    resp = requests.post(url, headers=headers, data=data, verify=VERIFY_SSL, allow_redirects=False)
    print("HTTP Status (POST form):", resp.status_code)
    if _try_json(resp):
        return resp

    files = {"input_data": (None, json.dumps(payload_dict, ensure_ascii=False))}
    resp2 = requests.post(url, headers=headers, files=files, verify=VERIFY_SSL, allow_redirects=False)
    print("HTTP Status (POST multipart):", resp2.status_code)
    return resp2

def _put_form(path, payload_dict):
    url = f"{SDP_BASE}{path}"
    headers = _headers()

    data = {"input_data": json.dumps(payload_dict, ensure_ascii=False)}
    resp = requests.put(url, headers=headers, data=data, verify=VERIFY_SSL, allow_redirects=False)
    print("HTTP Status (PUT form):", resp.status_code)
    if _try_json(resp):
        return resp

    files = {"input_data": (None, json.dumps(payload_dict, ensure_ascii=False))}
    resp2 = requests.put(url, headers=headers, files=files, verify=VERIFY_SSL, allow_redirects=False)
    print("HTTP Status (PUT multipart):", resp2.status_code)
    return resp2

def _debug_resp(resp, preview_len=300):
    print("HTTP Status:", resp.status_code)
    print("Content-Type:", resp.headers.get("Content-Type"))
    body = (resp.text or "").strip().replace("\n", " ")
    print("Preview:", body[:preview_len])

def _try_json(resp):
    try:
        resp.json()
        return True
    except Exception:
        return False

# --- Funciones de negocio -------------------------------------------------
def list_requests(limit=5):
    resp = _get("/api/v3/requests")
    data = resp.json()
    reqs = data.get("requests", [])
    print(f"\nTickets recibidos: {len(reqs)}\n")
    if reqs:
        print("ID        | Estado       | Solicitante            | Asunto")
        print("-"*90)
        for r in reqs[:limit]:
            rid = r.get("id")
            st  = (r.get("status") or {}).get("name")
            rq  = (r.get("requester") or {}).get("name")
            sbj = (r.get("subject") or "")[:60]
            print(f"{rid:<9} | {st:<12} | {rq:<21} | {sbj}")

def create_request(subject, description, requester_email):
    payload = {
        "request": {
            "subject": subject,
            "description": description,
            "requester": {"email_id": requester_email},
            "template": {"id": "100000001"},  # "Default Request"
            "site": {"id": "625"}             # "LIMA OFICINA MCP"
        }
    }
    resp = _post_form("/api/v3/requests", payload)
    print("Respuesta (create) preview:", (resp.text or "")[:400].replace("\n", " "))
    data = resp.json()
    new_id = (data.get("request") or {}).get("id")
    return new_id

def get_request(req_id):
    resp = _get(f"/api/v3/requests/{req_id}")
    data = resp.json()
    r = data.get("request", {})
    print("\n🔎 Ticket")
    print("ID        :", r.get("id"))
    print("Asunto    :", r.get("subject"))
    print("Estado    :", (r.get("status") or {}).get("name"))
    print("Solicitante:", (r.get("requester") or {}).get("name"))
    print("Creado el :", (r.get("created_time") or {}).get("display_value"))

def add_note(req_id, note_text, is_private=False):
    payload = {
        "note": {
            "description": note_text,
            "show_to_requester": not bool(is_private)  # visible al solicitante si NO es privada
        }
    }
    resp = _post_form(f"/api/v3/requests/{req_id}/notes", payload)
    print("Respuesta (add_note) preview:", (resp.text or "")[:400].replace("\n", " "))

def update_subject(req_id, new_subject):
    payload = {"request": {"subject": new_subject}}
    resp = _put_form(f"/api/v3/requests/{req_id}", payload)
    print("Respuesta (update_subject) preview:", (resp.text or "")[:400].replace("\n", " "))

def update_status(req_id, status_value, by="name"):
    status_obj = {"name": status_value} if by == "name" else {"id": str(status_value)}
    payload = {"request": {"status": status_obj}}
    resp = _put_form(f"/api/v3/requests/{req_id}", payload)
    print("Respuesta (update_status) preview:", (resp.text or "")[:400].replace("\n", " "))

# --- CLI ------------------------------------------------------------------
def main():
    print("=== TEST_CONNECTION v5 (comentado) ===")
    print("URL:", f"{SDP_BASE}/api/v3/requests")
    print("PORTALID:", PORTAL_ID)

    args = sys.argv[1:]
    if not args:
        list_requests(limit=5)
        return

    cmd = args[0].lower()

    if cmd == "create":
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        subject = f"[API] Prueba de creación {now}"
        description = (
            "Ticket creado desde script de prueba.\n"
            "Origen: test_connection.py (modo create)\n"
            "Validación automática posterior por GET."
        )
        requester_email = os.getenv("SDP_TEST_REQUESTER", "jvasquez@chinalco.com.pe")
        new_id = create_request(subject, description, requester_email)
        if new_id:
            print(f"\n✅ Ticket creado con ID: {new_id}")
            get_request(new_id)
        else:
            print("\n⚠️ No se obtuvo ID en la respuesta de creación.")
        return

    if cmd == "read":
        req_id = args[1]
        get_request(req_id)
        return

    if cmd == "note":
        req_id = args[1]
        note_text = " ".join(args[2:]).strip('"').strip("'")
        add_note(req_id, note_text, is_private=False)
        return

    if cmd == "update_subject":
        req_id = args[1]
        new_subject = " ".join(args[2:]).strip('"').strip("'")
        update_subject(req_id, new_subject)
        return

    if cmd == "update_status":
        req_id = args[1]
        value  = args[2]
        mode   = args[3].lower() if len(args) > 3 else "name"
        update_status(req_id, value, by=mode)
        return

if __name__ == "__main__":
    main()
```

---

### 3.2 `Models/SDP_Client.py`
```python
# Models/SDP_Client.py
import os
import json
import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

SDP_BASE   = os.getenv("SDP_BASE", "https://servicedesk.chinalco.com.pe")
API_KEY    = os.getenv("SDP_API_KEY", "")
PORTAL_ID  = os.getenv("SDP_PORTAL_ID", "301")
VERIFY_SSL = os.getenv("SDP_VERIFY_SSL", "0") in ("1", "true", "TRUE")

def _headers():
    return {
        "TECHNICIAN_KEY": API_KEY,
        "portalId": PORTAL_ID,
        "Accept": "application/json",
        "User-Agent": "curl/7.68.0",
    }

def debug_resp(resp, tag="debug", preview=300):
    return {
        "tag": tag,
        "status": resp.status_code,
        "ctype": resp.headers.get("Content-Type"),
        "preview": (resp.text or "").strip().replace("\n", " ")[:preview],
    }

def http_get(path, params=None):
    url = f"{SDP_BASE}{path}"
    q = {}
    if params and "input_data" in params:
        q["input_data"] = params["input_data"]
    resp = requests.get(url, headers=_headers(), params=q or None, verify=VERIFY_SSL, allow_redirects=False)
    return resp

def http_post_form(path, payload_dict):
    url = f"{SDP_BASE}{path}"
    data = {"input_data": json.dumps(payload_dict, ensure_ascii=False)}
    resp = requests.post(url, headers=_headers(), data=data, verify=VERIFY_SSL, allow_redirects=False)
    try:
        resp.json()
        return resp
    except Exception:
        files = {"input_data": (None, json.dumps(payload_dict, ensure_ascii=False))}
        resp2 = requests.post(url, headers=_headers(), files=files, verify=VERIFY_SSL, allow_redirects=False)
        return resp2

def http_put_form(path, payload_dict):
    url = f"{SDP_BASE}{path}"
    data = {"input_data": json.dumps(payload_dict, ensure_ascii=False)}
    resp = requests.put(url, headers=_headers(), data=data, verify=VERIFY_SSL, allow_redirects=False)
    try:
        resp.json()
        return resp
    except Exception:
        files = {"input_data": (None, json.dumps(payload_dict, ensure_ascii=False))}
        resp2 = requests.put(url, headers=_headers(), files=files, verify=VERIFY_SSL, allow_redirects=False)
        return resp2

def list_params(page=1, page_size=50, search_fields=None):
    payload = {"list_info": {"start_index": page, "row_count": page_size}}
    if search_fields:
        payload["list_info"]["search_fields"] = search_fields
    return {"input_data": json.dumps(payload, ensure_ascii=False)}
```

---

### 3.3 `Models/SDP_Tickets.py`
```python
# Models/SDP_Tickets.py
from typing import Optional, Dict, Any
from .SDP_Client import http_get, http_post_form, http_put_form, list_params, debug_resp

def get_tickets(requester_email: Optional[str] = None, page: int = 1, page_size: int = 5) -> Dict[str, Any]:
    sf = {}
    if requester_email:
        sf["requester.email_id"] = requester_email
    params = list_params(page=page, page_size=page_size, search_fields=sf or None)
    resp = http_get("/api/v3/requests", params=params)
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_tickets")}

def get_ticket(ticket_id: int) -> Dict[str, Any]:
    resp = http_get(f"/api/v3/requests/{ticket_id}")
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_ticket")}

def create_ticket(requester_email: str, subject: str, description: str) -> Dict[str, Any]:
    payload = {
        "request": {
            "subject": subject,
            "description": description,
            "requester": {"email_id": requester_email},
            "template": {"id": "100000001"},
            "site": {"id": "625"}
        }
    }
    resp = http_post_form("/api/v3/requests", payload)
    try:
        j = resp.json()
        return {"ok": True, "data": j, "id": (j.get("request") or {}).get("id")}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "create_ticket")}

def update_ticket(ticket_id: int, updates: Dict[str, Any]) -> Dict[str, Any]:
    payload = {"request": updates}
    resp = http_put_form(f"/api/v3/requests/{ticket_id}", payload)
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "update_ticket")}
```

---

### 3.4 `Models/SDP_Assets.py` (con lookup)
```python
# Models/SDP_Assets.py
from typing import Optional, Dict, Any, List, Tuple
from .SDP_Client import http_get, http_post_form, http_put_form, list_params, debug_resp

def get_assets(limit: int = 5, page: int = 1,
               name_contains: Optional[str] = None,
               type_name: Optional[str] = None,
               site_name: Optional[str] = None) -> Dict[str, Any]:
    sf = {}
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
    resp = http_get(f"/api/v3/assets/{asset_id}")
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "get_asset")}

def create_asset(name: str, type_name: str, site: str) -> Dict[str, Any]:
    payload = {
        "asset": {"name": name, "product_type": {"name": type_name}, "site": {"name": site}}
    }
    resp = http_post_form("/api/v3/assets", payload)
    try:
        data = resp.json()
        new_id = (data.get("asset") or {}).get("id")
        return {"ok": True, "id": new_id, "data": data}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "create_asset")}

def update_asset(asset_id: int, updates: Dict[str, Any]) -> Dict[str, Any]:
    asset_payload: Dict[str, Any] = {}
    if "type_name" in updates:
        asset_payload.setdefault("product_type", {})["name"] = updates.pop("type_name")
    if "type_id" in updates:
        asset_payload.setdefault("product_type", {})["id"] = str(updates.pop("type_id"))
    if "site_name" in updates:
        asset_payload.setdefault("site", {})["name"] = updates.pop("site_name")
    if "site_id" in updates:
        asset_payload.setdefault("site", {})["id"] = str(updates.pop("site_id"))
    for k, v in list(updates.items()):
        asset_payload[k] = v
    payload = {"asset": asset_payload}
    resp = http_put_form(f"/api/v3/assets/{asset_id}", payload)
    try:
        return {"ok": True, "data": resp.json()}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "update_asset")}

def _asset_display(a: Dict[str, Any]) -> Tuple[Optional[int], str]:
    name = a.get("name") or (a.get("resource") or {}).get("name") or ""
    aid = a.get("id")
    try:
        aid = int(aid) if aid is not None else None
    except Exception:
        aid = None
    return aid, name

def find_assets_by_name(name: str, exact: bool = True, limit: int = 50, page: int = 1) -> Dict[str, Any]:
    sf = {"name": name}
    params = list_params(page=page, page_size=limit, search_fields=sf)
    resp = http_get("/api/v3/assets", params=params)
    try:
        data = resp.json()
        matches_raw = data.get("assets") or []
        matches: List[Dict[str, Any]] = []
        for a in matches_raw:
            aid, nm = _asset_display(a)
            if aid is None:
                continue
            if exact:
                if nm.strip().lower() == name.strip().lower():
                    matches.append({"id": aid, "name": nm})
            else:
                if name.strip().lower() in nm.strip().lower():
                    matches.append({"id": aid, "name": nm})
        first = matches[0] if matches else None
        return {"ok": True, "query": {"name": name, "exact": exact, "limit": limit, "page": page},
                "matches": matches, "first": first}
    except Exception:
        return {"ok": False, "debug": debug_resp(resp, "find_assets_by_name")}

def find_asset_id_by_name(name: str, exact: bool = True, limit: int = 50) -> Optional[int]:
    res = find_assets_by_name(name, exact=exact, limit=limit, page=1)
    if res.get("ok") and res.get("first"):
        return res["first"]["id"]
    return None
```

---

### 3.5 `main.py` (FastAPI, con `/assets/update`)
```python
# main.py
from typing import Optional, Dict, Any
from fastapi import FastAPI, Query, Body
from pydantic import BaseModel
from Models import SDP_Tickets, SDP_Assets  # SDP_CMDB si lo tienes

app = FastAPI(
    title="SDP API Tester",
    description="CRUD para Tickets, Assets y CI (CMDB) en SDP On-Prem",
    version="2.1.0"
)

class TicketIn(BaseModel):
    requester_email: str
    subject: str
    description: str

class TicketUpdate(BaseModel):
    updates: Dict[str, Any]

class AssetIn(BaseModel):
    name: str
    type_name: str
    site: str

class AssetUpdate(BaseModel):
    updates: Dict[str, Any]

class CIIn(BaseModel):
    name: str
    type_name: str

class CIUpdate(BaseModel):
    updates: Dict[str, Any]

@app.get("/tickets")
def list_tickets(
    page: int = Query(1, description="Número de página"),
    page_size: int = Query(5, description="Cantidad por página"),
    requester_email: Optional[str] = Query(None, description="Filtrar por correo del solicitante")
):
    return SDP_Tickets.get_tickets(requester_email=requester_email, page=page, page_size=page_size)

@app.get("/tickets/{ticket_id}")
def ticket_detail(ticket_id: int):
    return SDP_Tickets.get_ticket(ticket_id)

@app.post("/tickets")
def ticket_create(ticket: TicketIn):
    return SDP_Tickets.create_ticket(ticket.requester_email, ticket.subject, ticket.description)

@app.put("/tickets/{ticket_id}")
def ticket_update(ticket_id: int, ticket: TicketUpdate):
    return SDP_Tickets.update_ticket(ticket_id, ticket.updates)

@app.get("/assets")
def list_assets(
    limit: int = Query(5, description="Tamaño de página (row_count)"),
    page: int = Query(1, description="Página (start_index)"),
    name_contains: Optional[str] = Query(None, description="Filtrar por nombre (contiene)"),
    type_name: Optional[str] = Query(None, description="Filtrar por tipo por nombre"),
    site_name: Optional[str] = Query(None, description="Filtrar por sitio por nombre")
):
    return SDP_Assets.get_assets(limit, page, name_contains, type_name, site_name)

@app.get("/assets/lookup")
def asset_lookup(
    name: str = Query(..., description="Nombre a buscar tal como aparece en SDP"),
    exact: bool = Query(True, description="True=igualdad exacta; False=contiene"),
    limit: int = Query(50, ge=1, le=200, description="Filas a traer para buscar coincidencias")
):
    return SDP_Assets.find_assets_by_name(name=name, exact=exact, limit=limit, page=1)

@app.get("/assets/{asset_id}")
def asset_detail(asset_id: int):
    return SDP_Assets.get_asset(asset_id)

@app.put("/assets/{asset_id}")
def asset_update(asset_id: int, asset: AssetUpdate):
    return SDP_Assets.update_asset(asset_id, asset.updates)

@app.post("/assets/update")
def asset_update_body(payload: Dict[str, Any] = Body(..., example={"id": 123, "updates": {"location": "Nueva"}})):
    aid = payload.get("id")
    updates = payload.get("updates") or {}
    return SDP_Assets.update_asset(int(aid), updates)

@app.get("/ping")
def ping():
    try:
        resp = SDP_Tickets.get_tickets(page=1, page_size=1)
        return {"status": "ok", "message": "Conexión exitosa con SDP", "sample": resp}
    except Exception as e:
        return {"status": "error", "message": str(e)}
```

---

### 3.6 `utils/import_from_excel.py` y plantilla
- Script: `utils/import_from_excel.py` (incluye cache, backup, progreso, resume).  
- Plantilla: `utils/data.xlsx` (3 hojas: `AssetsWide`, `Tickets`, `Assets`).

---

## Comandos útiles (cURL/CLI)
```bash
# Lookup de Asset por nombre exacto
curl -sG "http://127.0.0.1:8000/assets/lookup"   --data-urlencode "name=AACA-CA-1"   --data-urlencode "exact=true"   --data-urlencode "limit=50"

# Update por path param
curl -X PUT "http://127.0.0.1:8000/assets/100004004"   -H "Content-Type: application/json"   -d '{"updates":{"location":"Nueva ubicación vía API"}}'

# Update comodín (id en body)
curl -X POST "http://127.0.0.1:8000/assets/update"   -H "Content-Type: application/json"   -d '{"id":100004004,"updates":{"description":"Texto desde payload"}}'
```

---

## Ejecuciones masivas seguras (10k+)
1) **Construye cache** (name/tag/serial → id):
```bash
python3 utils/import_from_excel.py --build-cache
```
2) **Ensayo** (sin escribir, primeras 20 filas):
```bash
python3 utils/import_from_excel.py --file utils/data.xlsx   --sheet-wide AssetsWide --dry-run --limit-rows 20
```
3) **Ejecución controlada** con backup y progreso:
```bash
python3 utils/import_from_excel.py --file utils/data.xlsx   --sheet-wide AssetsWide   --batch-size 500 --rps 6 --retries 3   --backup-before utils/backup_before.csv   --progress utils/progress_assets.csv
```
4) **Reanudar**:
```bash
python3 utils/import_from_excel.py --file utils/data.xlsx   --sheet-wide AssetsWide   --batch-size 500 --rps 6 --retries 3   --resume-from utils/progress_assets.csv   --backup-before utils/backup_before.csv   --progress utils/progress_assets.csv
```

---

## Troubleshooting
- **4000 / input_data / Value not provided**: estás enviando JSON en body plano; cambia a `form-data` con clave `input_data`.
- **HTML de login en vez de JSON**: falta `portalId` en headers, o el WAF te redirige por `User-Agent`. Usa headers del build y `User-Agent: curl/7.68.0`.
- **Extra parameter(s) not allowed (portalId)**: lo mandaste como **query param**; debe ir en **headers**.
- **Nota rechazada (`is_private`)**: este build usa `note.show_to_requester`. Mapea `is_private` → `show_to_requester = not is_private`.
- **Transición de estado rechazada**: reglas de **ciclo de vida**. Ajusta datos requeridos o usa otra transición permitida.
- **Rate limit / Intermitencias**: baja `--rps`, sube `--retries`, agranda `--batch-size`.
- **Encoding (acentos/ñ)**: usa `ensure_ascii=False` al serializar JSON (ya incluido).

---

## Checklist de operación
- [ ] Variables de entorno (`SDP_BASE`,`SDP_API_KEY`,`SDP_PORTAL_ID`,`SDP_VERIFY_SSL`).
- [ ] `test_connection.py` OK (listar/crear/nota/estado/asunto).
- [ ] FastAPI arriba y `GET /ping` devuelve `ok`.
- [ ] `GET /assets/lookup` resuelve IDs por nombre.
- [ ] `PUT /assets/{id}` probado (p.ej., `location`).
- [ ] `--build-cache` generado (`utils/asset_cache.json`).
- [ ] `--dry-run --limit-rows` validado con tu Excel real.
- [ ] `--backup-before` activado para corrida real.
- [ ] `--progress` capturando avances y `--resume-from` probado.
- [ ] RPS/Batch ajustados a la carga aceptable del portal.

---

## Changelog
- **v2.1**: FastAPI con `/assets/update` (comodín), documentación extendida, troubleshooting y checklist.
- **v2.0**: Endpoints Tickets/Assets/CI; lookup de Assets; `test_connection.py` con notas y actualización de estado/asunto.
- **v1.0**: Conectividad base con `portalId` en headers y `input_data` como form-data.
