import sys, os, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path: sys.path.append(ROOT)

from Models.SDP_Contracts import get_contract

if len(sys.argv) < 2:
    print("Uso: python3 -m utils.dump_contract <contract_id>")
    sys.exit(1)

cid = sys.argv[1]
data = get_contract(cid)
print(json.dumps(data, indent=2, ensure_ascii=False))
