# PM2/export_assets.py
# ------------------------------------------------------------------------------
# Exporta activos con sus datos relevantes y genera CSV con payloads para PM2.
# Solo marca con Payload los activos que tengan todo completo (ContratoBaseProg=SI).
# Además registra la ejecución en dashboard_log.csv (applog).
# ------------------------------------------------------------------------------

import os, sys, csv, json, time
from pathlib import Path
from typing import Dict, Any, List, Optional
from datetime import datetime

# Agregamos raíz al sys.path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from Models.SDP_Assets import get_assets, get_asset   # listado + detalle
from Models.SDP_Contracts import get_vendor_if_base_programacion_for_asset as get_contract_vendor

from applog import write_dashboard, write_detail  # logger general y detallado

# --- Rutas ---
DATA_DIR = Path(ROOT, "data")
DATA_DIR.mkdir(exist_ok=True)
CSV_PATH = DATA_DIR / "pm2_assets_export.csv"

# ------------------------------------------------------------------
def extract_asset_info(asset: Dict[str, Any]) -> Dict[str, Any]:
    """Extrae los campos relevantes de un activo"""
    asset_id = asset.get("id")
    name = asset.get("name")
    location = asset.get("location")
    udf = asset.get("udf_fields") or {}

    frecuencia = udf.get("udf_pick_100000312")
    fecha_pri = None
    if isinstance(udf.get("udf_date_100004203"), dict):
        fecha_pri = udf["udf_date_100004203"].get("display_value")

    return {
        "id": asset_id,
        "name": name,
        "location": location,
        "frecuencia": frecuencia,
        "fecha_pri": fecha_pri,
    }

def build_payload(info: Dict[str, Any], vendor: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Construye el payload de ticket preventivo.
    Solo si vendor existe, frecuencia y fecha_pri no son None.
    """
    if not vendor or not info["frecuencia"] or not info["fecha_pri"]:
        return None

    return {
        "request": {
            "template": {"id": "100002702"},
            "requester": {"name": "José Vásquez Haro"},
            "subject": f"{info['name']} {info['location']}",
            "description": f"{info['location']}",
            "request_type": {"name": "Mant. Preventivo (PM-2)"},
            "mode": {"name": "Programación"},
            "priority": {"name": "Media"},
            "udf_fields": {
                "udf_sline_100001803": info["name"],
                "udf_pick_100000302": vendor,
                "udf_date_100000602": {"display_value": f"{info['fecha_pri']} 08:00:00"},
            },
        }
    }

def export_assets(limit_pages: int = 5, page_size: int = 500):
    """
    Exporta activos con sus datos relevantes a CSV.
    También registra logs generales y detallados.
    """
    start = time.time()
    run_id = f"export_assets_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

    rows: List[List[Any]] = []
    header = [
        "AssetID", "AssetName", "Location", "FrecuenciaPM2",
        "FechaPriProgPM2", "Vendor", "ContratoBaseProg", "Payload"
    ]
    rows.append(header)

    processed = 0
    errors = 0

    page = 1
    while True:
        print(f"🔎 Leyendo página {page} ...")
        res = get_assets(limit=page_size, page=page)
        if not res.get("ok"):
            print("⚠️ Error en get_assets:", res.get("debug"))
            write_detail(run_id, "export_assets", "ERROR", "Error en get_assets", str(res.get("debug")))
            errors += 1
            break

        assets = res["data"].get("assets") or []
        if not assets:
            break

        for a in assets:
            aid = a.get("id")
            detail = get_asset(aid)
            if not detail.get("ok"):
                errors += 1
                write_detail(run_id, "export_assets", "ERROR", f"Activo {aid} no pudo leerse")
                continue

            data = detail["data"].get("asset") or detail["data"]
            info = extract_asset_info(data)

            # Vendor asociado a contrato (solo si Base de Programacion = SI)
            vendor = get_contract_vendor(aid)

            contrato_base = "SI" if vendor else "NO"
            payload = build_payload(info, vendor)

            rows.append([
                info["id"],
                info["name"],
                info["location"],
                info["frecuencia"],
                info["fecha_pri"],
                vendor or "MISSING",
                contrato_base,
                json.dumps(payload, ensure_ascii=False) if payload else "",
            ])
            processed += 1

            if payload:
                write_detail(run_id, "export_assets", "OK", f"Activo {info['name']} exportado con payload")
            else:
                write_detail(run_id, "export_assets", "WARNING", f"Activo {info['name']} incompleto")

        # ¿hay más páginas?
        li = res["data"].get("list_info") or {}
        if not li.get("has_more_rows"):
            break
        page += 1
        if limit_pages and page > limit_pages:
            break

    # Guardamos CSV en /data
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerows(rows)

    elapsed = round(time.time() - start, 2)
    print(f"✅ Exportados {processed} activos a {CSV_PATH}")

    # Registrar en logger general
    status = "OK" if errors == 0 else "WARNING"
    msg = f"Exportados {processed} activos con {errors} errores → {CSV_PATH.name}"
    write_dashboard(
        run_id=run_id,
        process="export_assets",
        status=status,
        rows_total=processed,
        rows_ok=processed - errors,
        rows_error=errors,
        duration_sec=elapsed,
        message=msg
    )

if __name__ == "__main__":
    # Para pruebas, limitamos a 2 páginas (1000 activos)
    export_assets(limit_pages=None, page_size=500)
