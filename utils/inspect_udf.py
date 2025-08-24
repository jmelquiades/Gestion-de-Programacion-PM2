import sys, json
from Models.SDP_Client import http_get, list_params
from Models.SDP_Assets import find_assets_by_name

def main():
    if len(sys.argv) < 2:
        print("Uso: python3 utils/inspect_udf.py \"ResourceName exacto\"")
        sys.exit(1)
    name = sys.argv[1]
    res = find_assets_by_name(name, exact=True, limit=5, page=1)
    if not res.get("ok") or not res.get("first"):
        print("No encontrado")
        sys.exit(2)
    aid = res["first"]["id"]
    r = http_get(f"/api/v3/assets/{aid}")
    data = r.json()
    asset = data.get("asset") or data
    udf = asset.get("udf_fields") or {}
    print(json.dumps({"asset_id": aid, "udf_fields": udf}, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
