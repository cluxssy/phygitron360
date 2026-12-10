"""Opt-in metered JSON inference. No prompts, responses or credentials in ledger."""
import os
import uuid
import time
import json
import requests

MODELS = {'gemini': 'gemini-3.1-flash-lite', 'groq': 'openai/gpt-oss-20b'}
# Illustrative defaults from the project plan; verify before commercial billing.
RATES = {'gemini': (0.25, 1.50), 'groq': (0.17, 0.36)}

def enabled():
    return os.getenv('ENTERPRISE_AI_GATEWAY', 'false').lower() == 'true'

def reserve(tenant, provider):
    from backend.core.database import get_db_connection
    if not tenant:
        raise RuntimeError('AI tenant attribution required')
    request_id = str(uuid.uuid4())
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('ai:' + tenant,))
            if tenant != 'public':
                cur.execute('SELECT 1 FROM public.tenants WHERE id=%s AND is_active=true', (tenant,))
                if not cur.fetchone(): raise RuntimeError('Inactive or unknown tenant')
            cur.execute('SELECT monthly_requests FROM public.ai_usage_limits WHERE tenant_id=%s', (tenant,))
            row = cur.fetchone()
            limit = row[0] if row else int(os.getenv('AI_MONTHLY_REQUEST_LIMIT', '1000'))
            cur.execute("SELECT count(*) FROM public.ai_usage_events WHERE tenant_id=%s AND created_at >= date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'", (tenant,))
            if cur.fetchone()[0] >= limit: raise RuntimeError('Monthly AI request allowance exhausted')
            cur.execute("SELECT count(*) FROM public.ai_usage_events WHERE tenant_id=%s AND created_at >= now()-interval '1 minute'", (tenant,))
            if cur.fetchone()[0] >= int(os.getenv('AI_TENANT_RPM', '5')): raise RuntimeError('Tenant AI rate limit reached')
            cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('ai-provider:' + provider,))
            cur.execute("SELECT count(*) FROM public.ai_usage_events WHERE provider=%s AND created_at >= now()-interval '1 minute'", (provider,))
            if cur.fetchone()[0] >= int(os.getenv(provider.upper()+'_GATEWAY_RPM', '5')): raise RuntimeError('Provider AI rate limit reached')
            cur.execute('INSERT INTO public.ai_usage_events(id,tenant_id,provider,model,status) VALUES (%s,%s,%s,%s,%s)', (request_id,tenant,provider,MODELS[provider],'pending'))
        conn.commit()
    finally: conn.close()
    return request_id

def finish(request_id, status, usage, elapsed, provider):
    from backend.core.database import get_db_connection
    inp, out = usage
    rates = RATES[provider]
    cost = None if inp is None or out is None else (inp*rates[0]+out*rates[1])/1e6
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('UPDATE public.ai_usage_events SET status=%s,input_tokens=%s,output_tokens=%s,estimated_usd=%s,latency_ms=%s WHERE id=%s', (status,inp,out,cost,elapsed,request_id))
        conn.commit()
    finally: conn.close()

def infer(tenant, provider, prompt, system, parse, gemini_key, groq_key):
    if provider not in MODELS: raise RuntimeError('Unsupported gateway provider')
    key = gemini_key if provider == 'gemini' else groq_key
    if not key: raise RuntimeError('Selected AI provider has no configured key')
    if len(prompt)+len(system)>int(os.getenv('AI_MAX_PROMPT_CHARS','200000')): raise RuntimeError('AI input too large')
    rid = reserve(tenant,provider)
    start = time.monotonic(); usage = (None,None); status = 'failed'
    try:
        if provider == 'gemini':
            resp = requests.post('https://generativelanguage.googleapis.com/v1beta/models/'+MODELS[provider]+':generateContent',headers={'x-goog-api-key':key},json={'contents':[{'parts':[{'text':system+'\n\n'+prompt}]}],'generationConfig':{'responseMimeType':'application/json','maxOutputTokens':8192}},timeout=(5,60))
        else:
            resp = requests.post('https://api.groq.com/openai/v1/chat/completions',headers={'Authorization':'Bearer '+key},json={'model':MODELS[provider],'messages':[{'role':'system','content':system},{'role':'user','content':prompt}],'max_completion_tokens':8192,'response_format':{'type':'json_object'}},timeout=(5,60))
        if not resp.ok: raise RuntimeError('AI provider HTTP '+str(resp.status_code))
        data=resp.json()
        if provider=='gemini':
            u=data.get('usageMetadata',{}); out=u.get('candidatesTokenCount'); thought=u.get('thoughtsTokenCount',0)
            usage=(u.get('promptTokenCount'), None if out is None else out+thought)
            raw=''.join(p.get('text','') for p in data['candidates'][0]['content']['parts'] if not p.get('thought'))
        else:
            u=data.get('usage',{}); usage=(u.get('prompt_tokens'),u.get('completion_tokens')); raw=data['choices'][0]['message']['content']
        result=parse(raw); status='success'; return result
    except Exception:
        raise RuntimeError('AI request failed; check provider configuration or quota') from None
    finally:
        finish(rid,status,usage,int((time.monotonic()-start)*1000),provider)
