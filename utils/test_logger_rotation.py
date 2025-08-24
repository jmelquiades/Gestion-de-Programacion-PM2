from applog import rotate_dashboard

print("=== Rotación de dashboard (90 días) ===")
kept = rotate_dashboard(days=90)
print(f"✅ Se conservaron {kept} registros recientes")
