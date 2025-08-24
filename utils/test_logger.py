from applog import write_dashboard, write_detail, clear_dashboard

print("=== Escribiendo logs de prueba ===")

run_id = "test_20250823_1030"
process = "export_assets"

# Dashboard
write_dashboard(run_id, process, "OK", rows_total=100, rows_ok=98, rows_error=2, duration_sec=12, message="Exportación inicial")

# Detalle
write_detail(run_id, process, "OK", "Activo CHN-007 exportado")
write_detail(run_id, process, "ERROR", "Activo AACA-CA-1 sin contrato")
write_detail(run_id, process, "OK", "Activo CRI-999 exportado")

print("✅ Logs escritos en dashboard y detalle")

print("\n=== Limpiando dashboard ===")
clear_dashboard()
print("✅ Dashboard vaciado")
