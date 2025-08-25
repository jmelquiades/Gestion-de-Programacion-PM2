# PM2/validate_export.py
# ------------------------------------------------------------------------------
# Validador de exportación de activos para Mantenimientos PM2.
# 1. Revisa que los campos mínimos estén presentes antes de generar tickets.
# 2. Divide en archivos: válidos y con errores.
# ------------------------------------------------------------------------------

import csv
from pathlib import Path

EXPORT_FILE = Path("PM2/export_pm2.csv")
VALID_FILE = Path("PM2/export_pm2_valid.csv")
ERROR_FILE = Path("PM2/export_pm2_errors.csv")

REQUIRED_FIELDS = [
    "asset_name",
    "vendor",
    "frequency_days",
    "first_prog_date",
    "location"
]

def validate_row(row: dict):
    errors = []
    for field in REQUIRED_FIELDS:
        if not row.get(field) or str(row.get(field)).strip() == "":
            errors.append(f"Campo vacío: {field}")
    return errors

def main():
    if not EXPORT_FILE.exists():
        print(f"⚠️ No existe el archivo {EXPORT_FILE}")
        return
    
    with open(EXPORT_FILE, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or REQUIRED_FIELDS

        total = 0
        ok_rows = []
        error_rows = []

        for row in reader:
            total += 1
            errs = validate_row(row)
            if errs:
                row["_errors"] = "; ".join(errs)
                error_rows.append(row)
            else:
                ok_rows.append(row)

        # Guardar válidos
        if ok_rows:
            with open(VALID_FILE, "w", newline="", encoding="utf-8") as f_ok:
                writer = csv.DictWriter(f_ok, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(ok_rows)

        # Guardar errores
        if error_rows:
            with open(ERROR_FILE, "w", newline="", encoding="utf-8") as f_err:
                writer = csv.DictWriter(f_err, fieldnames=fieldnames + ["_errors"])
                writer.writeheader()
                writer.writerows(error_rows)

        # Resumen
        print("\n=== VALIDACIÓN EXPORTACIÓN PM2 ===")
        print(f"Total registros: {total}")
        print(f"✔️ Válidos: {len(ok_rows)} → guardados en {VALID_FILE}")
        print(f"❌ Con errores: {len(error_rows)} → guardados en {ERROR_FILE}")

if __name__ == "__main__":
    main()
