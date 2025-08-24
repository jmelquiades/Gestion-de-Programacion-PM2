# test_connection.py
import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

SDP_URL = "https://servicedesk.chinalco.com.pe/api/v3/requests"
API_KEY = "B6060E84-264D-437C-AEFB-1E909C94FFEE"
PORTAL_ID = "301"

def main():
    print("=== TEST_CONNECTION v1 ===")
    print("Archivo:", __file__)
    print("URL:", SDP_URL)
    print("PORTALID:", PORTAL_ID)

    headers = {
        "TECHNICIAN_KEY": API_KEY,
        "portalId": PORTAL_ID,         # igual que en tu curl
        "Accept": "application/json",
        "User-Agent": "curl/7.68.0"    # imitamos curl
    }

    resp = requests.get(
        SDP_URL,
        headers=headers,
        verify=False,           # igual que probarías con curl si hiciera falta
        allow_redirects=False
    )

    print("HTTP Status:", resp.status_code)
    print("Content-Type:", resp.headers.get("Content-Type"))
    print("Content-Length:", len(resp.content))

    preview = (resp.text or "")[:500].replace("\n", " ")
    print("Preview (500 chars):", preview)

    # Parseo seguro solo si luce como JSON
    raw = (resp.text or "").lstrip()
    looks_json = (resp.headers.get("Content-Type","").lower().startswith("application/json")
                  or raw.startswith("{") or raw.startswith("["))
    if looks_json:
        try:
            data = resp.json()
            print("✅ JSON parseado correctamente.")
            reqs = data.get("requests", [])
            print(f"Total de tickets en payload: {len(reqs)}")
            if reqs:
                print("\nID        | Estado       | Solicitante            | Asunto")
                print("-"*90)
                for r in reqs[:5]:
                    rid = r.get("id")
                    st  = (r.get("status") or {}).get("name")
                    rq  = (r.get("requester") or {}).get("name")
                    sbj = (r.get("subject") or "")[:60]
                    print(f"{rid:<9} | {st:<12} | {rq:<21} | {sbj}")
        except Exception as e:
            print("ℹ️ Respuesta con formato distinto a JSON estándar. Detalle:", e)

if __name__ == "__main__":
    main()
