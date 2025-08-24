# maintenance_runner.py
# ------------------------------------------------------------------------------
# Runner para automatizar creación de tickets de mantenimiento preventivo
# ------------------------------------------------------------------------------
import json
from datetime import datetime
from Models.SDP_Maintenance import planificar_mantenimiento, crear_ticket_preventivo
from Models.SDP_Assets import find_assets_by_name


def obtener_datos_activo(resourcename: str) -> dict:
    """
    Recupera datos clave de un activo en SDP (simplificado).
    Ajusta los nombres de los UDF según tu instancia.
    """
    res = find_assets_by_name(resourcename, exact=True, limit=1, page=1)
    if not res.get("ok") or not res.get("first"):
        raise ValueError(f"No se encontró el activo {resourcename}")

    asset = res["first"]

    return {
        "resourcename": asset.get("name"),
        "tipo_producto": asset.get("product", {}).get("name", "Producto"),
        "org_serial_number": asset.get("org_serial_number", "SN000"),
        "site": asset.get("site", {}).get("name", "Default Site"),
        "ubicacion_activo": asset.get("location", "Sin ubicación"),
        # Ajustar según tus UDF en activos:
        "frecuencia_dias": int(asset.get("udf_fields", {}).get("frecuencia_dias", 30)),
        "fecha_inicial": asset.get("udf_fields", {}).get("fecha_inicial", "2025-08-30"),
        "contratista": asset.get("udf_fields", {}).get("contratista", "SODEXO")
    }


def main():
    resourcename = "CHN-007"  # Activo de prueba
    activo = obtener_datos_activo(resourcename)

    print("\n=== DATOS DEL ACTIVO ===")
    print(json.dumps(activo, indent=2, ensure_ascii=False))

    # Calcular fechas
    plan = planificar_mantenimiento(
        fecha_base=activo["fecha_inicial"],
        frecuencia_dias=activo["frecuencia_dias"],
        anticipacion_dias=10
    )

    print("\n=== PLANIFICACIÓN ===")
    print(json.dumps(plan, indent=2, ensure_ascii=False))

    # Verificar si hoy es la fecha de creación de ticket
    hoy = datetime.now().strftime("%Y-%m-%d")
    if hoy == plan["fecha_creacion_ticket"]:
        print("\n⚡ Hoy toca crear ticket preventivo")
        resultado = crear_ticket_preventivo(
            resourcename=activo["resourcename"],
            tipo_producto=activo["tipo_producto"],
            org_serial_number=activo["org_serial_number"],
            site=activo["site"],
            ubicacion_activo=activo["ubicacion_activo"],
            fecha_planificada=plan["proxima_mantenimiento"],
            contratista=activo["contratista"]
        )
        print("\n=== RESPUESTA DEL SDP ===")
        print(json.dumps(resultado, indent=2, ensure_ascii=False))
    else:
        print(f"\n⏳ Hoy ({hoy}) no es fecha de creación ({plan['fecha_creacion_ticket']}). No se crea ticket.")


if __name__ == "__main__":
    main()
