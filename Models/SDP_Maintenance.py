# Models/SDP_Maintenance.py
# ------------------------------------------------------------------------------
# Funciones de planificación y creación automática de tickets de
# Mantenimiento Preventivo (PM-2) en SDP On-Prem.
# ------------------------------------------------------------------------------

from datetime import datetime, timedelta
from typing import Dict, Any
from .SDP_Tickets import create_ticket
from .SDP_Contracts import get_vendor_if_base_programacion_for_asset


# ------ Cálculos de fechas ----------------------------------------------------

def calcular_proxima_fecha(fecha_base: str, frecuencia_dias: int) -> str:
    """
    Calcula la próxima fecha de mantenimiento sumando la frecuencia.
    - fecha_base: 'YYYY-MM-DD'
    - frecuencia_dias: número de días a sumar
    Retorna: 'YYYY-MM-DD'
    """
    fecha = datetime.strptime(fecha_base, "%Y-%m-%d")
    nueva_fecha = fecha + timedelta(days=frecuencia_dias)
    return nueva_fecha.strftime("%Y-%m-%d")


def calcular_fecha_creacion_ticket(fecha_mantenimiento: str, anticipacion_dias: int = 10) -> str:
    """
    Calcula la fecha en la que debe crearse el ticket (X días antes).
    - fecha_mantenimiento: 'YYYY-MM-DD'
    - anticipacion_dias: por defecto 10
    Retorna: 'YYYY-MM-DD'
    """
    fecha = datetime.strptime(fecha_mantenimiento, "%Y-%m-%d")
    fecha_creacion = fecha - timedelta(days=anticipacion_dias)
    return fecha_creacion.strftime("%Y-%m-%d")


def planificar_mantenimiento(fecha_base: str, frecuencia_dias: int, anticipacion_dias: int = 10) -> dict:
    """
    Devuelve próximo mantenimiento y fecha de creación de ticket.
    """
    proxima_fecha = calcular_proxima_fecha(fecha_base, frecuencia_dias)
    fecha_creacion = calcular_fecha_creacion_ticket(proxima_fecha, anticipacion_dias)
    return {
        "proxima_mantenimiento": proxima_fecha,
        "fecha_creacion_ticket": fecha_creacion
    }


# ------ Creación de ticket preventivo ----------------------------------------

def crear_ticket_preventivo(
    resourcename: str,
    tipo_producto: str,
    org_serial_number: str,
    site: str,
    ubicacion_activo: str,
    fecha_planificada: str,
    asset_id: int
) -> Dict[str, Any]:
    """
    Crea un ticket preventivo en SDP para un activo dado.
    - Busca contratista automáticamente desde el contrato asociado (Base de Programacion=SI).
    - Usa plantilla fija (100002702).
    - Setea UDFs específicos para PM-2.
    """

    # --- buscar contratista (contrato con Base de Programacion=SI) ---
    contratista = get_vendor_if_base_programacion_for_asset(asset_id) or "SIN-CONTRATISTA"

    # --- convertir fecha planificada a epoch (milisegundos) ---
    fecha_dt = datetime.strptime(fecha_planificada + " 08:00:00", "%Y-%m-%d %H:%M:%S")
    fecha_epoch = int(fecha_dt.timestamp() * 1000)

    # --- armar payload ---
    payload = {
        "request": {
            "template": {"id": "100002702"},
            "requester": {"name": "José Vásquez Haro"},
            "subject": f"{tipo_producto} {resourcename} {org_serial_number}",
            "description": f"{site} {ubicacion_activo}",
            "request_type": {"name": "Mant. Preventivo (PM-2)"},
            "mode": {"name": "Programación"},
            "priority": {"name": "Media"},
            "udf_fields": {
                "udf_sline_100001803": resourcename,
                "udf_pick_100000302": contratista,
                "udf_date_100000602": {"value": fecha_epoch}
            }
        }
    }

    # --- debug en consola ---
    import json
    print("\n=== PAYLOAD FINAL QUE SE ENVIARÁ ===")
    print(json.dumps(payload, indent=2, ensure_ascii=False))

    # --- enviar a SDP ---
    return create_ticket(payload=payload)
