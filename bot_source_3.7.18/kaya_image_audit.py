import httpx
from pathlib import Path

env = {}
for line in Path(".env").read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")

key = env.get("KAYA_API_KEY")
if not key:
    raise SystemExit("KAYA_API_KEY پیدا نشد")

headers = {"Authorization": f"Bearer {key}"}
base = "https://kayaai.ir/api"

with httpx.Client(timeout=30) as client:
    for path in ("/account", "/account/usage"):
        print("\n", "=" * 50)
        print("ENDPOINT:", path)
        r = client.get(
            base + path,
            headers=headers,
            params={"limit": 50, "offset": 0}
        )
        print("HTTP:", r.status_code)
        if r.status_code != 200:
            print(r.text[:500])
            continue

        data = r.json()

        if path == "/account":
            credits = data.get("credits", {})
            print("موجودی:", credits.get("balance"))
            print("کل مصرف:", credits.get("totalUsed"))
        else:
            print("Summary:", data.get("summary"))
            history = data.get("history", {})
            print("Total:", history.get("total"))
            for item in history.get("items", []):
                print({
                    "model": item.get("model"),
                    "type": item.get("requestType"),
                    "credits": item.get("credits"),
                    "status": item.get("status"),
                    "time": item.get("createdAt")
                })
