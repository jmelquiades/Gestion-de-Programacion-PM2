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
# Puedes sobreescribir por variables de entorno (recomendado en prod):
#   export SDP_API_KEY="..."
#   export SDP_PORTAL_ID="301"
SDP_BASE  = "https://servicedesk.chinalco.com.pe"
API_KEY   = os.getenv("SDP_API_KEY", "B6060E84-264D-437C-AEFB-1E909C94FFEE")
PORTAL_ID = os.getenv("SDP_PORTAL_ID", "301")

def _headers():
    """
    Headers obligatorios para SDP On-Prem v3.
    - TECHNICIAN_KEY: API Key del técnico.
    - portalId: ID del portal (SSGG=301).
    - Accept: Pedimos JSON.
    - User-Agent: imitamos curl para que el gateway/WAf no cambie la respuesta.
    """
    return {
        "TECHNICIAN_KEY": API_KEY,
        "portalId": PORTAL_ID,
        "Accept": "application/json",
        "User-Agent": "curl/7.68.0",
    }

# --- Utilidades HTTP ------------------------------------------------------
def _get(path):
    """
    GET simple con diagnóstico en consola.
    """
    url = f"{SDP_BASE}{path}"
    resp = requests.get(url, headers=_headers(), verify=False, allow_redirects=False)
    _debug_resp(resp)
    return resp

def _post_form(path, payload_dict):
    """
    POST enviando 'input_data' como:
      1) x-www-form-urlencoded (data=...)
      2) fallback a multipart/form-data (files=...) si el primero no parsea a JSON.
    Esto replica el comportamiento esperado por SDP On-Prem v3.
    """
    url = f"{SDP_BASE}{path}"
    headers = _headers()

    # Intento 1: x-www-form-urlencoded
    data = {"input_data": json.dumps(payload_dict)}
    resp = requests.post(url, headers=headers, data=data, verify=False, allow_redirects=False)
    print("HTTP Status (POST form):", resp.status_code)
    if _try_json(resp):
        return resp

    # Intento 2: multipart/form-data (algunas instalaciones lo requieren)
    files = {"input_data": (None, json.dumps(payload_dict))}
    resp2 = requests.post(url, headers=headers, files=files, verify=False, allow_redirects=False)
    print("HTTP Status (POST multipart):", resp2.status_code)
    return resp2

def _put_form(path, payload_dict):
    """
    PUT enviando 'input_data' como:
      1) x-www-form-urlencoded
      2) fallback a multipart/form-data
    Útil para actualizar campos del ticket (subject, status, etc.).
    """
    url = f"{SDP_BASE}{path}"
    headers = _headers()

    data = {"input_data": json.dumps(payload_dict)}
    resp = requests.put(url, headers=headers, data=data, verify=False, allow_redirects=False)
    print("HTTP Status (PUT form):", resp.status_code)
    if _try_json(resp):
        return resp

    files = {"input_data": (None, json.dumps(payload_dict))}
    resp2 = requests.put(url, headers=headers, files=files, verify=False, allow_redirects=False)
    print("HTTP Status (PUT multipart):", resp2.status_code)
    return resp2

def _debug_resp(resp, preview_len=300):
    """
    Pequeño diagnóstico para cada request:
    - Código HTTP
    - Content-Type
    - Preview del cuerpo (para diferenciar JSON vs HTML de login, etc.)
    """
    print("HTTP Status:", resp.status_code)
    print("Content-Type:", resp.headers.get("Content-Type"))
    body = (resp.text or "").strip().replace("\n", " ")
    print("Preview:", body[:preview_len])

def _try_json(resp):
    """
    Verifica si la respuesta parsea a JSON sin lanzar excepción.
    Se usa para decidir si hacemos el fallback a multipart.
    """
    try:
        resp.json()
        return True
    except Exception:
        return False

# --- Funciones de negocio -------------------------------------------------
def list_requests(limit=5):
    """
    Lista los tickets del portal activo (PORTAL_ID) y muestra los primeros 'limit'.
    """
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
    """
    Crea un ticket mínimo usando:
      - requester por email (debe existir en el portal)
      - template y site seguros (IDs vistos en tus respuestas)
    Retorna el ID del ticket creado.
    """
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
    """
    Consulta un ticket por ID para validar datos clave.
    """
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
    """
    Agrega una nota al ticket (POST /api/v3/requests/{id}/notes).
    En esta instancia, el servidor espera 'show_to_requester' en lugar de 'is_private'.
    - is_private=False -> show_to_requester=True (nota visible al solicitante)
    - is_private=True  -> show_to_requester=False (nota solo técnicos)
    """
    payload = {
        "note": {
            "description": note_text,
            # Mapeo: privado => no mostrar al solicitante
            "show_to_requester": not bool(is_private)
        }
    }
    resp = _post_form(f"/api/v3/requests/{req_id}/notes", payload)
    print("Respuesta (add_note) preview:", (resp.text or "")[:400].replace("\n", " "))


def update_subject(req_id, new_subject):
    """
    Actualiza el asunto del ticket (PUT /requests/{id}).
    """
    payload = {
        "request": {
            "subject": new_subject
        }
    }
    resp = _put_form(f"/api/v3/requests/{req_id}", payload)
    print("Respuesta (update_subject) preview:", (resp.text or "")[:400].replace("\n", " "))

def update_status(req_id, status_value, by="name"):
    """
    Actualiza el estado del ticket (PUT /requests/{id}).
    - by="name": envía {"status": {"name": "<Nombre>" }}
    - by="id":   envía {"status": {"id":   "<ID>"     }}
    El portal debe permitir el cambio según su flujo/reglas.
    """
    status_obj = {"name": status_value} if by == "name" else {"id": str(status_value)}
    payload = {
        "request": {
            "status": status_obj
        }
    }
    resp = _put_form(f"/api/v3/requests/{req_id}", payload)
    print("Respuesta (update_status) preview:", (resp.text or "")[:400].replace("\n", " "))

# --- CLI ------------------------------------------------------------------
def main():
    print("=== TEST_CONNECTION v5 (comentado) ===")
    print("URL:", f"{SDP_BASE}/api/v3/requests")
    print("PORTALID:", PORTAL_ID)

    args = sys.argv[1:]
    if not args:
        # Sin argumentos: listar 5 tickets (salida rápida para diagnóstico)
        list_requests(limit=5)
        return

    cmd = args[0].lower()

    if cmd == "create":
        # Crea ticket con asunto/desc de prueba y requester válido en tu portal
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        subject = f"[API] Prueba de creación {now}"
        description = (
            "Ticket creado desde script de prueba.\n"
            "Origen: test_connection.py (modo create)\n"
            "Validación automática posterior por GET."
        )
        requester_email = "jvasquez@chinalco.com.pe"
        new_id = create_request(subject, description, requester_email)
        if new_id:
            print(f"\n✅ Ticket creado con ID: {new_id}")
            get_request(new_id)
        else:
            print("\n⚠️ No se obtuvo ID en la respuesta de creación.")
        return

    if cmd == "read":
        # Uso: python3 test_connection.py read <ID>
        req_id = args[1]
        get_request(req_id)
        return

    if cmd == "note":
        # Uso: python3 test_connection.py note <ID> "texto de la nota"
        req_id = args[1]
        note_text = " ".join(args[2:]).strip('"').strip("'")
        add_note(req_id, note_text, is_private=False)
        return

    if cmd == "update_subject":
        # Uso: python3 test_connection.py update_subject <ID> "Nuevo asunto"
        req_id = args[1]
        new_subject = " ".join(args[2:]).strip('"').strip("'")
        update_subject(req_id, new_subject)
        return

    if cmd == "update_status":
        # Uso por nombre: python3 test_connection.py update_status <ID> "En Proceso"
        # Uso por id:     python3 test_connection.py update_status <ID> 100000002 id
        req_id = args[1]
        value  = args[2]
        mode   = args[3].lower() if len(args) > 3 else "name"
        update_status(req_id, value, by=mode)
        return

if __name__ == "__main__":
    main()
