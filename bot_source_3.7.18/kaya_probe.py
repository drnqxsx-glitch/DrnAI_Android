#!/usr/bin/env python3
"""Safe KayaAI API diagnostic for Drn AI. Never prints API keys or auth headers."""
import json, os, re, sys, urllib.request, urllib.error
from pathlib import Path

ROOT = Path.home() / 'telegram_ai_bot_v250'
ENV = ROOT / '.env'

def load_env(path):
    out = {}
    if not path.exists(): return out
    for raw in path.read_text(encoding='utf-8', errors='ignore').splitlines():
        s = raw.strip()
        if not s or s.startswith('#') or '=' not in s: continue
        k, v = s.split('=', 1)
        v = v.strip().strip('"').strip("'")
        out[k.strip()] = v
    return out

def scrub_url(u):
    return re.sub(r'(?i)(key|token|secret|password)=([^&]+)', r'\1=[REDACTED]', u)

def get_json(url, key):
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + key, 'Accept':'application/json', 'User-Agent':'DrnAI-Kaya-Diagnostic/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024: return {'_error':'response_too_large'}
            try: return json.loads(raw.decode('utf-8'))
            except Exception: return {'_error':'non_json_response','_http_status':r.status}
    except urllib.error.HTTPError as e:
        return {'_error':'http_error','_http_status':e.code}
    except Exception as e:
        return {'_error':type(e).__name__}

def shape(v, depth=0):
    if depth > 3: return type(v).__name__
    if isinstance(v, dict): return {str(k):shape(x, depth+1) for k,x in list(v.items())[:40]}
    if isinstance(v, list): return {'type':'list','length':len(v),'first_item_shape':shape(v[0],depth+1) if v else None}
    if isinstance(v, str): return '<string>'
    if isinstance(v, (int,float,bool)) or v is None: return type(v).__name__
    return type(v).__name__

def main():
    env = load_env(ENV)
    key = env.get('KAYA_API_KEY') or os.getenv('KAYA_API_KEY','')
    base = (env.get('KAYA_API_BASE_URL') or os.getenv('KAYA_API_BASE_URL') or 'https://kayaai.ir/api').rstrip('/')
    if not base.endswith('/v1'): base += '/v1'
    if not key:
        print('ERROR: KAYA_API_KEY در .env مسیر پروژه پیدا نشد.')
        sys.exit(2)
    print('Drn AI / KayaAI diagnostic (secrets hidden)')
    print('Project:', ROOT)
    print('Base URL:', base)
    data = get_json(base + '/models', key)
    print('\n[GET /models]')
    if isinstance(data, dict) and data.get('_error'):
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        items = data if isinstance(data,list) else data.get('data',[]) if isinstance(data,dict) else []
        print('Response top-level shape:', json.dumps(shape(data),ensure_ascii=False))
        print('Models found:',len(items) if isinstance(items,list) else 'unknown')
        for item in (items[:500] if isinstance(items,list) else []):
            if isinstance(item,str):
                print(json.dumps({'id':item,'pricing_fields':{}},ensure_ascii=False))
                continue
            if not isinstance(item,dict): continue
            pricing = {k:item[k] for k in item if re.search(r'price|cost|credit|rate|input|output|currency|billing|token',str(k),re.I)}
            safe = {'id':item.get('id') or item.get('name') or item.get('model'), 'name':item.get('name'), 'pricing_fields':pricing, 'all_field_names':sorted(map(str,item.keys()))}
            print(json.dumps(safe,ensure_ascii=False,default=str))
    root = base[:-3] if base.endswith('/v1') else base
    for endpoint in ('/account','/account/usage'):
        result = get_json(root + endpoint, key)
        print('\n[GET '+endpoint+']')
        if isinstance(result,dict) and result.get('_error'):
            print(json.dumps(result,ensure_ascii=False))
        else:
            print('Schema only (values redacted):')
            print(json.dumps(shape(result),ensure_ascii=False,indent=2))
    print('\nDiagnostic complete. No API key, balance value, usage record, or authorization header was printed.')

if __name__ == '__main__': main()
