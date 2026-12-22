import sys
p = sys.argv[1] if len(sys.argv) > 1 else "bot.py"
s = open(p, encoding="utf-8").read()
if "KAYA_PAID_LOCK" in s:
    raise SystemExit("already patched")

anchor = "def _usage_with_id(data):"
assert anchor in s
helpers = '''class _LazyLock:
    def __init__(self): self._l = None
    def _get(self):
        if self._l is None: self._l = asyncio.Lock()
        return self._l
    async def acquire(self): return await self._get().acquire()
    def release(self): self._get().release()
    async def __aenter__(self): await self.acquire()
    async def __aexit__(self, *a): self.release()

KAYA_PAID_LOCK = _LazyLock()

async def kaya_account_total_used():
    if not KAYA_API_KEY:
        return None
    base = PROVIDERS["kaya"]["base"]
    if base.endswith("/v1"):
        base = base[:-3]
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
            r = await client.get(base + "/account", headers={"Authorization": f"Bearer {KAYA_API_KEY}"})
        if r.status_code != 200:
            return None
        return float((r.json().get("credits") or {}).get("totalUsed"))
    except Exception:
        return None

async def resolve_kaya_image_charge(user_id, model, usage, before_total):
    table = None
    counts = usage_token_counts(usage)
    if counts is not None and model in KAYA_RATES_TOMAN_PER_M:
        table = kaya_charge_tenths(model, counts[0], counts[1])
    if before_total is not None:
        for attempt in range(6):
            if attempt:
                await asyncio.sleep(1.5)
            after = await kaya_account_total_used()
            if after is not None and after - before_total > 1e-9:
                delta = after - before_total
                tenths = toman_to_wallet_tenths(apply_profit(delta * KAYA_TOMAN_PER_CREDIT))
                return tenths, "site_delta", f"credits_delta={delta:.4f} table={table}"
    if table is not None:
        return table, "rate_table", "account delta unavailable"
    inline = kaya_cost_to_wallet_tenths(usage)
    if inline is not None:
        return inline, "usage.cost", "no rate table for this model"
    return None, "none", "no cost source"

'''
s = s.replace(anchor, helpers + anchor, 1)

old = '''                img_started = datetime.now(timezone.utc)
                image_data, image_usage = await kaya_image_generate(prompt, image_model)
                image_billed = False
                final_cost, img_src, img_note = await resolve_kaya_charge(
                    user_id, image_model, image_usage, img_started, image_usage.get("_response_id"))
'''
assert old in s
s = s.replace(old, '''                async with KAYA_PAID_LOCK:
                    before_total = await kaya_account_total_used()
                    image_data, image_usage = await kaya_image_generate(prompt, image_model)
                    final_cost, img_src, img_note = await resolve_kaya_image_charge(
                        user_id, image_model, image_usage, before_total)
                image_billed = False
''', 1)

old = '''    req_started = datetime.now(timezone.utc)
    try:
        answer, usage, model, response_headers = await chat_completion(provider, history, active_model, user_id=user_id)'''
assert old in s
s = s.replace(old, '''    paid_lock_held = False
    if paid_text_reserved:
        await KAYA_PAID_LOCK.acquire()
        paid_lock_held = True
    req_started = datetime.now(timezone.utc)
    try:
        answer, usage, model, response_headers = await chat_completion(provider, history, active_model, user_id=user_id)''', 1)

old = '''            paid_text_reserved = False
        record_usage(user_id, provider, model, "text", usage, "ok"'''
assert s.count(old) == 1
s = s.replace(old, '''            paid_text_reserved = False
            if paid_lock_held:
                KAYA_PAID_LOCK.release()
                paid_lock_held = False
        record_usage(user_id, provider, model, "text", usage, "ok"''', 1)

old = '''        await status_msg.edit_text("⚠️ خطا:\\n" + msg[:3000])

async def jobs_command'''
assert old in s
s = s.replace(old, '''        await status_msg.edit_text("⚠️ خطا:\\n" + msg[:3000])
    finally:
        if paid_lock_held:
            KAYA_PAID_LOCK.release()

async def jobs_command''', 1)
open(p, "w", encoding="utf-8").write(s)
print("patched", p)
