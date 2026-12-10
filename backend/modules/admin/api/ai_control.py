import os
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from backend.core.dependencies import get_current_user
from backend.core.database import get_db_connection
from backend.common.services.ai.gateway import MODELS, enabled

router = APIRouter(prefix='/api/platform/ai', tags=['platform-ai'])

def platform_admin(user=Depends(get_current_user)):
    if user.get('tenant_id') != 'public' or user.get('role') != 'super_admin':
        raise HTTPException(403, 'Platform administrator required')
    return user

@router.get('/usage')
def usage(user=Depends(platform_admin)):
    from psycopg2.extras import RealDictCursor
    conn=get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('''WITH orgs AS (SELECT id,company_name FROM public.tenants UNION ALL SELECT 'public','Platform internal' WHERE NOT EXISTS (SELECT 1 FROM public.tenants WHERE id='public'))
            SELECT o.id AS tenant_id,o.company_name,COALESCE(l.monthly_requests,%s) AS monthly_requests,
            count(e.id) AS requests,count(e.id) FILTER (WHERE e.status='success') AS successes,
            count(e.id) FILTER (WHERE e.status='failed') AS failures,
            count(e.id) FILTER (WHERE e.status='pending') AS pending,
            count(e.id) FILTER (WHERE e.input_tokens IS NULL OR e.output_tokens IS NULL) AS unknown_usage,
            COALESCE(sum(e.input_tokens),0) AS input_tokens,COALESCE(sum(e.output_tokens),0) AS output_tokens,
            COALESCE(sum(e.estimated_usd),0) AS known_estimated_usd
            FROM orgs o LEFT JOIN public.ai_usage_limits l ON l.tenant_id=o.id
            LEFT JOIN public.ai_usage_events e ON e.tenant_id=o.id AND e.created_at>=date_trunc('month',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            GROUP BY o.id,o.company_name,l.monthly_requests ORDER BY o.company_name''',(int(os.getenv('AI_MONTHLY_REQUEST_LIMIT','1000')),))
            rows=[dict(r) for r in cur.fetchall()]
        return {'enabled':enabled(),'models':MODELS,'rows':rows,'coverage':'Shared JSON gateway only; not invoice totals'}
    finally: conn.close()

class Limit(BaseModel):
    monthly_requests:int=Field(ge=0,le=10000000)

@router.put('/limits/{tenant_id}')
def set_limit(tenant_id:str, body:Limit, user=Depends(platform_admin)):
    conn=get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',('ai:'+tenant_id,))
            if tenant_id!='public':
                cur.execute('SELECT 1 FROM public.tenants WHERE id=%s',(tenant_id,))
                if not cur.fetchone(): raise HTTPException(404,'Tenant not found')
            cur.execute('INSERT INTO public.ai_usage_limits(tenant_id,monthly_requests) VALUES (%s,%s) ON CONFLICT(tenant_id) DO UPDATE SET monthly_requests=excluded.monthly_requests',(tenant_id,body.monthly_requests))
        conn.commit(); return {'ok':True}
    finally: conn.close()
