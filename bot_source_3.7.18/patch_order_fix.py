import sys
p = sys.argv[1] if len(sys.argv) > 1 else "bot.py"
s = open(p, encoding="utf-8").read()
if "LAST_SITE_DEBUG" in s:
    raise SystemExit("already patched")
old = "def _parse_site_time(value):"
assert old in s
s = s.replace(old, 'LAST_SITE_DEBUG = ""\n\n' + old, 1)
old = '''    lo = started_at.timestamp() - 90
    for attempt in range(attempts):'''
assert old in s
s = s.replace(old, '''    lo = started_at.timestamp() - 90
    global LAST_SITE_DEBUG
    LAST_SITE_DEBUG = "no_response"
    for attempt in range(attempts):''', 1)
old = '''        if len(cands) == 1:
            return cands[0]
        if len(cands) > 1:
            return None
    return None'''
assert old in s
s = s.replace(old, '''        LAST_SITE_DEBUG = f"site_items={len(items)} cands={len(cands)} models={sorted({str(i.get('model')) for i in items[:5]})} types={sorted({str(i.get('requestType')) for i in items[:5]})}"
        if len(cands) == 1:
            return cands[0]
        if len(cands) > 1:
            return None
    return None''', 1)
old = s[s.index('    inline = kaya_cost_to_wallet_tenths(usage)\n    if inline is not None:'):s.index('    return None, "none", "no cost source"')]
new = '''    if table is not None:
        return table, "rate_table", f"site_match_failed: {LAST_SITE_DEBUG}"
    inline = kaya_cost_to_wallet_tenths(usage)
    if inline is not None:
        return inline, "usage.cost", "no rate table for this model"
'''
s = s.replace(old, new, 1)
open(p, "w", encoding="utf-8").write(s)
print("patched", p)
