# utils/test_contract_vendor.py
# ------------------------------------------------------------------------------
# Prueba rápida: dado el nombre de un activo, busca si tiene contrato asociado
# con UDF "Base de Programacion" = "SI" y devuelve el proveedor (vendor).
# ------------------------------------------------------------------------------

import sys, os
import json

# --- para poder importar desde Models ---
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.append(ROOT)

from Models.SDP_Assets import find_assets_by_name
from Models.SDP_Contracts import get_vendor_if_base_programacion_for_asset


def main(asset_name: str):
    # Buscar activo por nombre exacto
    res = find_assets_by_name(asset_name, exact=True, limit=5, page=1)
    if not res.get("ok") or not res.get("first"):
        print(f"❌ Activo '{asset_name}' no encontrado")
        return

    aid = res["first"]["id"]
    print(f"🔎 Activo '{asset_name}' encontrado con ID {aid}")

    # Buscar vendor del contrato válido
    vendor = get_vendor_if_base_programacion_for_asset(aid)
    if vendor:
        print(f"✅ Vendor asociado (Base de Programacion=SI): {vendor}")
    else:
        print(f"⚠️ Activo {asset_name} no tiene contrato con 'Base de Programacion=SI'")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python3 -m utils.test_contract_vendor \"NombreActivo\"")
    else:
        main(sys.argv[1])
