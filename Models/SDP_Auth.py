"""
SDP_Auth.py
Módulo de autenticación y cliente HTTP genérico para ServiceDesk Plus On-Prem.
Con soporte para múltiples instancias vía portalid.
"""

import os
import requests
from urllib.parse import urlencode
from dotenv import load_dotenv

# --- Cargar variables de entorno ---
load_dotenv()

BASE_URL = os.getenv("SDP_URL", "").rstrip("/")
API_KEY = os.getenv("SDP_API_KEY", "")
CERT_PATH = os.getenv("SDP_CERT_PATH", "true")
PORTALID = os.getenv("SDP_PORTALID", "")

# Normalizar CERT_PATH (true/false)
if isinstance(CERT_PATH, str):
    if CERT_PATH.lower() in ("true", "1", "yes"):
        CERT_PATH = True
    elif CERT_PATH.lower() in ("false", "0", "no"):
        CERT_PATH = False

if not BASE_URL or not API_KEY:
    raise RuntimeError("⚠️ SDP_URL y SDP_API_KEY deben estar configurados en .env")

# --- Sesión global con headers base ---
_session = requests.Session()
_session.headers.update({
    "Accept": "application/vnd.manageengine.sdp.v3+json",
    "Authorization": f"authtoken {API_KEY}",
    "TECHNICIAN_KEY": API_KEY
})

# -------------------- Métodos Genéricos --------------------

def _inject_portalid(params_or_payload: dict):
    """Inserta portalid en cada request si está definido en .env."""
    if PORTALID:
        params_or_payload.setdefault("portalid", PORTALID)
    return params_or_payload


def sdp_get(endpoint: str, params=None, timeout=20):
    if params is None:
        params = {}
    params = _inject_portalid(params)
    r = _session.get(f"{BASE_URL}{endpoint}", params=params,
                     timeout=timeout, verify=CERT_PATH)
    if not r.ok:
        raise RuntimeError(f"[SDP GET] {r.status_code}: {r.text}")
    return r.json()


def sdp_post_json(endpoint: str, payload: dict, timeout=20):
    payload = _inject_portalid(payload)
    r = _session.post(f"{BASE_URL}{endpoint}", json=payload,
                      timeout=timeout, verify=CERT_PATH)
    if not r.ok:
        raise RuntimeError(f"[SDP POST JSON] {r.status_code}: {r.text}")
    return r.json()


def sdp_put_json(endpoint: str, payload: dict, timeout=20):
    payload = _inject_portalid(payload)
    r = _session.put(f"{BASE_URL}{endpoint}", json=payload,
                     timeout=timeout, verify=CERT_PATH)
    if not r.ok:
        raise RuntimeError(f"[SDP PUT JSON] {r.status_code}: {r.text}")
    return r.json()


def sdp_post_form(endpoint: str, form_data: dict, timeout=20):
    form_data = _inject_portalid(form_data)
    headers = _session.headers.copy()
    headers["Content-Type"] = "application/x-www-form-urlencoded"

    r = _session.post(
        f"{BASE_URL}{endpoint}",
        data=urlencode(form_data).encode(),
        headers=headers,
        timeout=timeout,
        verify=CERT_PATH
    )
    if not r.ok:
        raise RuntimeError(f"[SDP POST FORM] {r.status_code}: {r.text}")
    return r.json()


def sdp_post_multipart(endpoint: str, fields: dict, timeout=20):
    fields = _inject_portalid(fields)
    headers = _session.headers.copy()
    files = {k: (None, v) for k, v in fields.items()}

    r = _session.post(
        f"{BASE_URL}{endpoint}",
        files=files,
        headers=headers,
        timeout=timeout,
        verify=CERT_PATH
    )
    if not r.ok:
        raise RuntimeError(f"[SDP POST MULTIPART] {r.status_code}: {r.text}")
    return r.json()


# -------------------- Debug --------------------
print(f"[SDP AUTH] cargado. URL={BASE_URL} | KEY_PRESENT={bool(API_KEY)} | PORTALID={PORTALID}")
