# PM2/runner_pm2.py
# ------------------------------------------------------------------------------
# Runner para crear tickets de Mantenimientos PM2 en SDP
# Lee export_pm2_valid.csv y crea tickets en lotes controlados.
# ------------------------------------------------------------------------------

import csv
import os
import time
import argparse
from pathlib import Path
from typing import Dict, Any
from Models.SDP_Maintenance import crear_ticket_preventivo
from applog import write_log

# Ruta al archivo exportado
EXPORT_FILE = "PM2/export_pm2_valid.csv"

def process_batch(start: int = 0, limit: int = 100, sleep_between: float = 0.5):
    """
    Procesa un rango de activos desde el CSV exportado.
    - start: índice inicial (0-based)
    - limit: cuántos tickets crear en esta corrida
    - sleep_between: pausa entre tickets en segundos
    """
    if not Path(EXPORT_FILE).exists():
        print(f"⚠️ No existe el archivo {EXPORT_FILE}")
        return

    with open(EXPORT_FILE, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    total = len(rows)
    end = min(start + limit, total)

    print(f"▶ Procesando activos {start+1} a {end} de {total}")

    for idx, row in enumerate(rows[start:end], start=start+1):
        try:
            # Plan y payload
            plan = {
                "proxima_mantenimiento": row["next_pm_date"],
                "fecha_creacion_ticket": row["fecha_creacion"]
            }
            payload: Dict[str, Any] = {
                "asset_name": row["asset_name"],
                "serial": row["serial"],
                "location": row["location"],
                "contratista": row["vendor"],
                "plan": plan
            }

            print(f"\n[{idx}] Creando ticket para {row['asset_name']} ...")
            result = crear_ticket_preventivo(payload)

            if result.get("ok"):
                ticket_id = result.get("id")
                msg = f"Ticket creado ID={ticket_id}"
                print(f"✅ {msg}")
                write_log(ticket_id, "OK", msg)
            else:
                msg = f"Error al crear ticket: {result.get('debug') or result}"
                print(f"❌ {msg}")
                write_log(row["asset_name"], "ERROR", msg)

        except Exception as e:
            msg = f"Excepción: {e}"
            print(f"💥 {msg}")
            write_log(row.get("asset_name", "UNKNOWN"), "ERROR", msg)

        time.sleep(sleep_between)

    print(f"\n✅ Lote terminado: {start+1} a {end} procesados.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Runner PM2 - Creación de tickets en lotes")
    parser.add_argument("--start", type=int, default=0, help="Índice inicial (0-based)")
    parser.add_argument("--limit", type=int, default=100, help="Cantidad de tickets a procesar")
    parser.add_argument("--sleep", type=float, default=0.5, help="Pausa entre tickets (segundos)")
    args = parser.parse_args()

    process_batch(start=args.start, limit=args.limit, sleep_between=args.sleep)
