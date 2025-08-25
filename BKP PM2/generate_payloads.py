# PM2/generate_payloads.py
# ------------------------------------------------------------------------------
# Genera payloads de tickets de Mantenimiento Preventivo (PM-2)
# a partir de los activos en SDP. Guarda los payloads en CSV para revisión.
#
# Salida: logs/payloads_pm2.csv
# ------------------------------------------------------------------------------

import os, sys, csv, json
from datetime import datetime, timedelta
from pathlib import Path

# Importamos funciones existentes del proyecto
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from Models.SDP_Assets import get_assets, get_asset
from Models.SDP_Contracts import get_contract_for_asset
from Models.SDP_Maintenance import calcular_proxima_fecha, build_ticket_payload

# Config
LOG_DIR = Path("logs")
LOG_DIR.mkdir(exist_ok=True)
OUT_FILE = LOG_DIR / "payloads_pm2.csv"

def fetch_all_assets(limit=200):
    """Descarga todos los activos con paginación"""
    page = 1
    all_assets = []
    while True:
        resp = get_assets(limit=limit, page=page)
        if not resp.get("ok"):
            print("❌ Error al obtener activos:", resp.get("debug"))
            break
        data = resp["data"].get("assets") or []
        if not data:
            break
        all_assets.extend(data)
        if not (resp["data"].get("list_info") or {}).get("has_more_rows"):
            break
        page += 1
    return all_assets

def main():
    print(f"🔎 Generando payloads para PM-2...")
    assets = fetch_all_assets(limit=200)
    print(f"Total activos descargados: {len(assets)}")

    with open(OUT_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "asset_id", "asset_name", "contratista", "frecuencia", "fecha_programada", "payload_json"
        ])

        for a in assets:
            aid = a.get("id")
            name = a.get("name", "")
            # Traemos detalle completo para ver UDF
            detail = get_asset(aid)
            if not detail.get("ok"):
                continue
            asset = detail["data"].get("asset") or {}
            udf = asset.get("udf_fields") or {}

            frecuencia = udf.get("udf_pick_100000312")  # Frecuencia PM2
            fecha_ini = udf.get("udf_date_100004203", {}).get("display_value")

            # Solo procesamos si tiene frecuencia y fecha inicial
            if not frecuencia or not fecha_ini:
                continue

            # Contratista desde contrato asociado
            contratista = None
            contract_info = get_contract_for_asset(aid)
            if contract_info.get("ok"):
                contratista = contract_info.get("vendor_name")

            # Calcular próxima fecha
            fecha_prog = calcular_proxima_fecha(fecha_ini, frecuencia)

            # Construir payload de ticket
            payload = build_ticket_payload(
                asset_name=name,
                location=asset.get("location", "-"),
                codigo_activo=udf.get("udf_sline_100000317") or name,
                contratista=contratista or "-",
                fecha_prog=fecha_prog
            )

            # Guardar en CSV
            writer.writerow([
                aid,
                name,
                contratista or "-",
                frecuencia,
                fecha_prog,
                json.dumps(payload, ensure_ascii=False)
            ])

    print(f"✅ Payloads guardados en {OUT_FILE}")

if __name__ == "__main__":
    main()
