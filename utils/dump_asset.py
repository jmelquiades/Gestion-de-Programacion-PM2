import sys, os, json
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Models.SDP_Assets import find_assets_by_name, get_asset

def main(asset_name: str):
    res = find_assets_by_name(asset_name, exact=True, limit=1)
    if not res.get("ok") or not res.get("first"):
        print(f"Activo {asset_name} no encontrado")
        return
    aid = res["first"]["id"]

    data = get_asset(aid)["data"]
    print(json.dumps(data, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python3 -m utils.dump_asset \"NombreActivo\"")
    else:
        main(sys.argv[1])
