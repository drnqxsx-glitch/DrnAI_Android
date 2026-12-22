#!/usr/bin/env python3
"""Print redacted KayaAI usage cost data for Drn AI; never prints credentials or PII."""
import json, os, sys, urllib.request, urllib.error
from pathlib import Path

ROOT = Path.home() / 'telegram_ai_bot_v250'
ENV = ROOT / '.env'

def load_env(path):
    out = {}
    if path.exists():
        for raw in path.read_text(encoding='utf-8', errors='ignore').splitlines():
            s = raw.strip()
            if not s or s.startswith('#') or '=' not in s: continue
            k, v = s.split('=', 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out

def main():
    env = load_env(ENV)
    key = env.get('KAYA_API_KEY') or os.getenv('KAYA_API_KEY', '')
    base = (env.get('KAYA_API_BASE_URL') or os.getenv('KAYA_API_BASE_URL') or 'https://kayaai.ir/api').rstrip('/')
    if not base.endswith('/v1'): base += '/v1'
    if not key:
        print('ERROR: KAYA_API_KEY در .env پیدا نشد.'); return 2
    url = base[:-3] + '/account/usage'
    req = urllib.request.Request(url, headers={'Authorization':'Bearer '+key, 'Accept':'application/json', 'User-Agent':'DrnAI-Kaya-Usage-Report/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read(8*1024*1024).decode('utf-8'))
    except urllib.error.HTTPError as e:
        print('HTTP_ERROR:', e.code); return 1
    except Exception as e:
        print('REQUEST_ERROR:', type(e).__name__); return 1
    if not isinstance(data, dict):
        print('Unexpected response type:', type(data).__name__); return 1
    summary = data.get('summary') or {}
    print('KayaAI usage report (credentials and personal data hidden)')
    print('Summary:')
    for k in ('totalRequests','successfulRequests','failedRequests','successRate','totalInputTokens','totalOutputTokens','totalCredits'):
        if k in summary: print(f'  {k}: {summary[k]}')
    print('\nCost by model:')
    for x in (summary.get('byModel') or []):
        if not isinstance(x,dict): continue
        print(json.dumps({k:x.get(k) for k in ('model','provider','requests','inputTokens','outputTokens','credits') if k in x}, ensure_ascii=False))
    hist = data.get('history') or {}
    items = hist.get('items') or []
    print(f'\nRecent history: {len(items)} rows (total={hist.get("total", "?")}, hasMore={hist.get("hasMore", "?")})')
    for x in items:
        if not isinstance(x,dict): continue
        row = {k:x.get(k) for k in ('model','provider','requestType','inputTokens','outputTokens','credits','status','createdAt') if k in x}
        print(json.dumps(row, ensure_ascii=False))
    print('\nNo API key, account ID, email, phone, balance, masked key, or authorization header was printed.')
    return 0

if __name__ == '__main__': sys.exit(main())
