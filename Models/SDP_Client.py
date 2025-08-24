# Models/SDP_Client.py
# ------------------------------------------------------------------------------
# Cliente HTTP COMPARTIDO para ServiceDesk Plus On-Prem (API v3).
# OBJETIVO:
#   Centralizar:
#     - Encabezados obligatorios (TECHNICIAN_KEY, portalId, Accept, User-Agent)
#     - Envío de payload como 'input_data' (form-data) para POST/PUT con fallback
#     - Timeouts, verify=False (solo pruebas), reintentos/backoff y pool
#     - Paginación (page/page_size -> list_info.start_index/row_count)
#     - Pequeño debug visual de respuestas
#
# NOTA (SDP v3):
#   Los POST/PUT suelen requerir 'input_data' en form-data (NO 'json=payload').
#   Este cliente estandariza ese patrón y añade resiliencia de red.
# ------------------------------------------------------------------------------

import os
import json
from typing import Optional, Dict, Any

import requests
import urllib3
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ------------------------------------------------------------------------------
# Config básica (sensible a variables de entorno)
# ------------------------------------------------------------------------------
SDP_BASE  = os.getenv("SDP_BASE_URL",  "https://servicedesk.chinalco.com.pe")
API_KEY   = os.getenv("SDP_API_KEY",   "B6060E84-264D-437C-AEFB-1E909C94FFEE")
PORTAL_ID = os.getenv("SDP_PORTAL_ID", "301")

# Timeout por request (segundos)
_DEFAULT_TIMEOUT = int(os.getenv("SDP_HTTP_TIMEOUT", "60"))

# Sesión global con retries/backoff (se inicializa lazy)
_SESSION: Optional[requests.Session] = None


def _build_session() -> requests.Session:
    """
    Crea una sesión Requests con:
    - Retry para errores transitorios (429, 5xx) y errores de conexión/lectura
    - Backoff exponencial (0.5s, 1s, 2s, ...)
    - Pool de conexiones
    Permitimos métodos idempotentes y también POST/PUT porque SDP responde
    de forma segura a reintentos en casos de fallos transitorios de red.
    """
    s = requests.Session()

    retry = Retry(
        total=5,                  # reintentos totales
        connect=5,                # reintentos por fallo de conexión
        read=5,                   # reintentos por fallo de lectura
        backoff_factor=0.5,       # 0.5, 1.0, 2.0, 4.0, ...
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods={"GET", "POST", "PUT"},  # incluir POST/PUT es clave aquí
        raise_on_status=False,    # no lanzar excepción por códigos HTTP (dejamos que el caller lea resp.json)
    )

    adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=20)

    # Montamos para HTTP/HTTPS
    s.mount("https://", adapter)
    s.mount("http://",  adapter)

    return s


def _session() -> requests.Session:
    """
    Devuelve la sesión compartida (lazy-init).
    """
    global _SESSION
    if _SESSION is None:
        _SESSION = _build_session()
    return _SESSION


def headers() -> Dict[str, str]:
    """
    Encabezados obligatorios para autenticación y scoping de portal.
    - TECHNICIAN_KEY: API key del técnico
    - portalId: aplica reglas y vistas del portal (SSGG=301)
    - Accept: pedimos JSON
    - User-Agent: imitamos curl para respuestas consistentes
    """
    return {
        "TECHNICIAN_KEY": API_KEY,
        "portalId": PORTAL_ID,
        "Accept": "application/json",
        "User-Agent": "curl/7.68.0",
    }


def debug_resp(resp: requests.Response, where: str, preview_len: int = 240) -> Dict[str, Any]:
    """
    Devuelve un diccionario con metadatos de respuesta para diagnósticos rápidos
    sin volcar toda la respuesta.
    """
    body = (resp.text or "").strip().replace("\n", " ")
    return {
        "where": where,
        "status_code": resp.status_code,
        "content_type": resp.headers.get("Content-Type"),
        "preview": body[:preview_len]
    }


def try_json(resp: requests.Response) -> bool:
    """
    Indica si la respuesta parsea a JSON (se usa para decidir fallback).
    """
    try:
        resp.json()
        return True
    except Exception:
        return False


# ------------------------------------------------------------------------------
# HTTP helpers estándar (compatibles con el resto del proyecto)
# ------------------------------------------------------------------------------

def http_get(path: str, params: Optional[Dict[str, Any]] = None, timeout: Optional[int] = None) -> requests.Response:
    """
    GET genérico con headers SDP y timeout configurable.
    - Usa sesión con retries/backoff y pool.
    """
    url = f"{SDP_BASE}{path}"
    return _session().get(
        url,
        headers=headers(),
        params=params or {},
        verify=False,             # en PROD: True con CA válidos
        allow_redirects=False,
        timeout=timeout or _DEFAULT_TIMEOUT,
    )


def http_post_form(path: str, payload: Dict[str, Any], timeout: Optional[int] = None) -> requests.Response:
    """
    POST enviando 'input_data' como:
      1) x-www-form-urlencoded (requests setea Content-Type)
      2) fallback multipart/form-data (algunas instalaciones lo exigen)
    - Usa sesión con retries/backoff y pool.
    """
    url = f"{SDP_BASE}{path}"

    # Intento 1: application/x-www-form-urlencoded
    resp = _session().post(
        url,
        headers=headers(),
        data={"input_data": json.dumps(payload)},
        verify=False,
        allow_redirects=False,
        timeout=timeout or _DEFAULT_TIMEOUT,
    )
    if try_json(resp):
        return resp

    # Intento 2: multipart/form-data (fallback)
    resp2 = _session().post(
        url,
        headers=headers(),
        files={"input_data": (None, json.dumps(payload))},
        verify=False,
        allow_redirects=False,
        timeout=timeout or _DEFAULT_TIMEOUT,
    )
    return resp2


def http_put_form(path: str, payload: Dict[str, Any], timeout: Optional[int] = None) -> requests.Response:
    """
    PUT enviando 'input_data' como:
      1) x-www-form-urlencoded
      2) fallback multipart/form-data
    - Usa sesión con retries/backoff y pool.
    """
    url = f"{SDP_BASE}{path}"

    resp = _session().put(
        url,
        headers=headers(),
        data={"input_data": json.dumps(payload)},
        verify=False,
        allow_redirects=False,
        timeout=timeout or _DEFAULT_TIMEOUT,
    )
    if try_json(resp):
        return resp

    resp2 = _session().put(
        url,
        headers=headers(),
        files={"input_data": (None, json.dumps(payload))},
        verify=False,
        allow_redirects=False,
        timeout=timeout or _DEFAULT_TIMEOUT,
    )
    return resp2


# ------------------------------------------------------------------------------
# Utils de paginación/consulta (se mantiene igual para compatibilidad)
# ------------------------------------------------------------------------------

def list_params(page: int = 1, page_size: int = 5, search_fields: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Convierte page/page_size a list_info.start_index/row_count para SDP.
    Permite filtros de búsqueda (search_fields) si aplica (e.g., status.name, requester.email_id).
    """
    start_index = max(1, int(page))
    row_count   = max(1, int(page_size))
    info = {"list_info": {"start_index": start_index, "row_count": row_count}}
    if search_fields:
        info["list_info"]["search_fields"] = search_fields
    # IMPORTANTE: el listado en SDP espera el JSON dentro de 'input_data'
    return {"input_data": json.dumps(info)}
