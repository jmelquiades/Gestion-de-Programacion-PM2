# test_maintenance.py
import json
from Models.SDP_Maintenance import planificar_mantenimiento, crear_ticket_preventivo

# 🔹 Datos del activo de prueba
asset_id = 100000096          # ID del activo "CHN - 00737"
resourcename = "CHN - 00737"
tipo_producto = "Aire Acondicionado"
org_serial_number = "CRITERIA500"
site = "Sede Huancayo"
ubicacion_activo = "CRITERIA500"
fecha_base = "2025-08-01"     # Ejemplo de fecha inicial de mantenimiento
frecuencia_dias = 60          # Según udf_pick_100000312
anticipacion_dias = 10

print("=== PRUEBA DE PLANIFICACIÓN ===")
plan = planificar_mantenimiento(fecha_base, frecuencia_dias, anticipacion_dias)
print(json.dumps(plan, indent=2, ensure_ascii=False))

print("\n=== CREANDO TICKET EN SDP ===")
resultado = crear_ticket_preventivo(
    resourcename=resourcename,
    tipo_producto=tipo_producto,
    org_serial_number=org_serial_number,
    site=site,
    ubicacion_activo=ubicacion_activo,
    fecha_planificada=plan["proxima_mantenimiento"],
    asset_id=asset_id
)

print("\n=== RESPUESTA DEL SDP ===")
print(json.dumps(resultado, indent=2, ensure_ascii=False))
