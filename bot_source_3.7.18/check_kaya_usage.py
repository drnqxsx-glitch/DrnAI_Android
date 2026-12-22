import httpx
from pathlib import Path
from datetime import datetime

env = {}
for line in Path(".env").read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")

key = env.get("KAYA_API_KEY")
if not key:
    raise SystemExit("KAYA_API_KEY پیدا نشد.")

url = "https://kayaai.ir/api/account/usage"

try:
    r = httpx.get(
        url,
        params={"limit": 50, "offset": 0},
        headers={"Authorization": f"Bearer {key}"},
        timeout=30
    )

    print("HTTP:", r.status_code)
    r.raise_for_status()
    data = r.json()

    history = data.get("history", {})
    items = history.get("items", [])

    print("\nتعداد کل درخواست‌ها:", history.get("total"))
    print("=" * 65)

    for x in reversed(items):
        print("ID:", x.get("id"))
        print("مدل:", x.get("model"))
        print("نوع:", x.get("requestType"))
        print("هزینه:", x.get("credits"), "اعتبار")
        print("وضعیت:", x.get("status"))
        print("زمان:", x.get("createdAt"))
        print("-" * 65)

except Exception as e:
    print("خطا:", type(e).__name__, str(e))
