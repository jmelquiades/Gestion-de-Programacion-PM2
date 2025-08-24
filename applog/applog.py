import csv, os
from datetime import datetime, timedelta
from pathlib import Path

# Carpeta y archivo principal
LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
DETAIL_DIR = LOG_DIR / "detalle"
DASHBOARD_FILE = LOG_DIR / "dashboard_log.csv"

# Asegurar carpetas
LOG_DIR.mkdir(exist_ok=True)
DETAIL_DIR.mkdir(exist_ok=True)

# Cabecera estándar
DASHBOARD_HEADER = ["timestamp", "run_id", "process", "status", "rows_total", "rows_ok", "rows_error", "duration_sec", "message"]
DETAIL_HEADER = ["timestamp", "status", "message", "extra"]

# ---------------- Dashboard (general) ---------------- #

def write_dashboard(run_id: str, process: str, status: str, rows_total=0, rows_ok=0, rows_error=0, duration_sec=0, message=""):
    """Escribe una entrada resumida en dashboard_log.csv"""
    newfile = not DASHBOARD_FILE.exists()
    with open(DASHBOARD_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if newfile:
            w.writerow(DASHBOARD_HEADER)
        w.writerow([
            datetime.now().isoformat(), run_id, process, status,
            rows_total, rows_ok, rows_error, duration_sec, message
        ])

def rotate_dashboard(days=90):
    """Mantiene solo registros de los últimos N días"""
    if not DASHBOARD_FILE.exists():
        return 0
    cutoff = datetime.now() - timedelta(days=days)
    rows_kept = []
    with open(DASHBOARD_FILE, newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        for row in r:
            try:
                ts = datetime.fromisoformat(row["timestamp"])
                if ts >= cutoff:
                    rows_kept.append(row)
            except Exception:
                pass
    with open(DASHBOARD_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=DASHBOARD_HEADER)
        w.writeheader()
        w.writerows(rows_kept)
    return len(rows_kept)

def clear_dashboard():
    """Vacía el log general"""
    with open(DASHBOARD_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(DASHBOARD_HEADER)

# ---------------- Detallado (por proceso) ---------------- #

def write_detail(run_id: str, process: str, status: str, message="", extra=""):
    """
    Escribe detalle en logs/detalle/{process}_{run_id}.csv
    run_id: identificador de corrida (ej: export_assets_20250823_1030)
    """
    file = DETAIL_DIR / f"{process}_{run_id}.csv"
    newfile = not file.exists()
    with open(file, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if newfile:
            w.writerow(DETAIL_HEADER)
        w.writerow([datetime.now().isoformat(), status, message, extra])
