"""Public, explicitly enabled tenant careers intake. No authenticated HR endpoints exposed."""
import os, re, tempfile, time
from collections import defaultdict, deque
from fastapi import APIRouter, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import FileResponse
from psycopg2 import sql
from psycopg2.extras import RealDictCursor
from backend.core.database import DATA_DIR, get_db_connection
from backend.modules.source.services.candidate_service import CandidateService, invalidate_candidate_caches
from backend.modules.source.services.ats_tasks import _run_score_new_candidate_for_all_roles
from backend.modules.source.services.source_settings_service import (
    DEFAULT_CAREERS_BRANDING,
    SourceSettingsService,
)
from backend.common.utils.name_utils import split_full_name
import asyncio

router = APIRouter(prefix='/api/careers', tags=['Public careers'])
MAX_BYTES = 5 * 1024 * 1024
_attempts = defaultdict(deque)

def throttle(request, slug):
    # Local guard only; deploy a shared gateway rate limit before enabling public intake.
    now = time.monotonic()
    for key in list(_attempts):
        while _attempts[key] and now - _attempts[key][0] > 3600: _attempts[key].popleft()
        if not _attempts[key]: del _attempts[key]
    key = (request.client.host if request.client else 'unknown', slug)
    q = _attempts[key]
    if len(q) >= 12 or len(_attempts) > 10000: raise HTTPException(429, 'Please try again later')
    q.append(now)

def resolve(slug):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,63}', slug): raise HTTPException(404, 'Careers page not found')
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT id, company_name, settings FROM public.tenants WHERE (id=%s OR subdomain=%s) AND is_active AND 'source'=ANY(modules_enabled) AND subscription_status IN ('active','trial')", (slug,slug))
            rows = cur.fetchall()
            if len(rows) != 1: raise HTTPException(404, 'Careers page not found')
            tenant = dict(rows[0])
            if not re.fullmatch(r'[a-zA-Z0-9_]{1,63}', tenant['id']): raise HTTPException(404, 'Careers page not found')
            cur.execute("SELECT count(*) AS n FROM information_schema.tables WHERE table_schema=%s AND table_name IN ('candidates','job_roles','candidate_applications','candidate_education','candidate_experience')", (tenant['id'],))
            if cur.fetchone()['n'] != 5: raise HTTPException(503, 'Careers temporarily unavailable')
            return tenant
    finally: conn.close()

def _intake_enabled() -> bool:
    return os.getenv('PUBLIC_CAREERS_INTAKE', 'false').lower() == 'true'


def roles(tenant, role_id=None):
    from backend.modules.source.services.ats_engine import merge_and_dedupe_role_skills

    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            query = sql.SQL(
                'SELECT id,title,description,required_skills,min_experience,education_requirements,created_at '
                'FROM {}.job_roles WHERE careers_published=TRUE'
            ).format(sql.Identifier(tenant['id']))
            if role_id is not None:
                query += sql.SQL(' AND id=%s')
            cur.execute(query + sql.SQL(' ORDER BY id DESC'), (role_id,) if role_id is not None else ())
            items = []
            for row in cur.fetchall():
                item = dict(row)
                item['required_skills'] = merge_and_dedupe_role_skills(item.get('required_skills'))
                item['education_requirements'] = [
                    str(ed).strip() for ed in (item.get('education_requirements') or []) if str(ed).strip()
                ]
                if item.get('created_at') is not None and hasattr(item['created_at'], 'isoformat'):
                    item['created_at'] = item['created_at'].isoformat()
                items.append(item)
            return items
    finally:
        conn.close()


@router.get('/{slug}/jobs')
def public_jobs(slug: str):
    import copy
    tenant = resolve(slug)
    try:
        branding = SourceSettingsService(tenant['id']).get_settings().get('careers_branding') or copy.deepcopy(DEFAULT_CAREERS_BRANDING)
    except Exception:
        branding = copy.deepcopy(DEFAULT_CAREERS_BRANDING)
    return {
        'company': tenant['company_name'],
        'slug': tenant['id'],
        'intake_enabled': _intake_enabled(),
        'branding': branding,
        'jobs': roles(tenant),
    }


@router.get('/{slug}/logo/{filename}')
def public_logo(slug: str, filename: str):
    tenant = resolve(slug)
    if not re.fullmatch(r'careers_logo_[a-f0-9]{12}\.(?:png|jpg|webp)', filename):
        raise HTTPException(404, 'Logo not found')
    logo_dir = os.path.realpath(os.path.join(DATA_DIR, tenant['id'], 'source', 'company_logo'))
    target = os.path.realpath(os.path.join(logo_dir, filename))
    if not target.startswith(logo_dir + os.sep) or not os.path.isfile(target):
        raise HTTPException(404, 'Logo not found')
    media = 'image/png' if filename.endswith('.png') else ('image/webp' if filename.endswith('.webp') else 'image/jpeg')
    return FileResponse(target, media_type=media, headers={'Cache-Control': 'public, max-age=86400'})

async def read_resume(file):
    ext = os.path.splitext(file.filename or '')[1].lower()
    if ext not in ('.pdf','.docx','.txt'): raise HTTPException(400,'Use PDF, DOCX or TXT')
    try: content = await file.read(MAX_BYTES+1)
    finally: await file.close()
    if not content or len(content)>MAX_BYTES: raise HTTPException(400,'Resume must be under 5 MB')
    if ext=='.pdf' and not content.startswith(b'%PDF'): raise HTTPException(400,'Invalid PDF')
    if ext=='.docx':
        import io, zipfile
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                if sum(i.file_size for i in z.infolist()) > 30*1024*1024 or 'word/document.xml' not in z.namelist(): raise ValueError()
        except (ValueError,zipfile.BadZipFile): raise HTTPException(400,'Invalid DOCX')
    return content,ext

@router.post('/{slug}/preview')
async def preview(slug: str, request: Request, file: UploadFile=File(...)):
    if not _intake_enabled():
        raise HTTPException(503, 'Online intake is not enabled')
    tenant = resolve(slug)
    throttle(request, slug)
    content, ext = await read_resume(file)
    service = CandidateService(tenant['id'])
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
            f.write(content)
            tmp_path = f.name
        txt = await asyncio.to_thread(service._extract_text, tmp_path, ext)
        if not (txt or '').strip():
            raise ValueError('Empty resume text')
        pre = service.ai_agents.ai.pre_extract_resume(txt[:50000]) or {}
        data = {}
        try:
            data = await service.ai_agents.parse_resume(txt[:50000]) or {}
        except Exception:
            data = {}
        exp_val = data.get('x') if data.get('x') is not None else data.get('experience_years_total')
        if exp_val in (None, '') and pre.get('experience_years_total') is not None:
            exp_val = pre.get('experience_years_total')
        try:
            exp_num = round(max(0.0, float(exp_val or 0)), 1)
        except (TypeError, ValueError):
            exp_num = 0
        return {
            'name': data.get('n') or data.get('name') or pre.get('name') or '',
            'email': data.get('e') or data.get('email') or pre.get('email') or '',
            'phone': data.get('p') or data.get('phone') or pre.get('phone') or '',
            'location': data.get('l') or data.get('location') or pre.get('location') or '',
            'experience': exp_num,
        }
    except Exception:
        raise HTTPException(422, 'Could not prefill fields; enter them manually')
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@router.post('/{slug}/apply')
async def apply(
    slug: str,
    request: Request,
    role_id: int = Form(...),
    consent: bool = Form(False),
    file: UploadFile = File(...),
    name: str = Form(''),
    email: str = Form(''),
    phone: str = Form(''),
    location: str = Form(''),
    experience: float = Form(0),
):
    if not _intake_enabled():
        raise HTTPException(503, 'Online intake is not enabled')
    tenant = resolve(slug)
    throttle(request, slug)
    if not consent:
        raise HTTPException(400, 'Please confirm application consent before submitting')
    clean_name = name.strip()
    clean_email = email.strip().lower()
    if clean_name and len(clean_name) > 150:
        raise HTTPException(400, 'Name is too long')
    if clean_email and (len(clean_email) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', clean_email)):
        raise HTTPException(400, 'Invalid email format')
    if len(phone) > 60 or len(location) > 150 or not 0 <= experience <= 80:
        raise HTTPException(400, 'Check form fields')
    jobs = roles(tenant, role_id)
    if not jobs:
        raise HTTPException(404, 'This role is no longer available')
    content, ext = await read_resume(file)
    orig_name = os.path.basename(file.filename or '')
    safe_filename = orig_name if orig_name.lower().endswith(ext) else ('application' + ext)
    careers_override = {'intake_source': 'Careers'}
    if clean_name:
        first, middle, last = split_full_name(clean_name)
        careers_override.update({
            'full_name': clean_name,
            'first_name': first,
            'middle_name': middle,
            'last_name': last,
        })
    if clean_email:
        careers_override['email'] = clean_email
    if phone.strip():
        careers_override['phone'] = phone.strip()
    if location.strip():
        careers_override['location'] = location.strip()
    if experience:
        careers_override['total_experience_years'] = experience
    service = CandidateService(tenant['id'])
    try:
        result = await service.process_and_save_resume(
            content,
            safe_filename,
            tags=[jobs[0]['title']],
            careers_form=careers_override,
        )
        cid = result['candidate_id']
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL(
                        'INSERT INTO {}.candidate_applications(candidate_id,job_role_id) '
                        'SELECT %s,id FROM {}.job_roles WHERE id=%s AND careers_published ON CONFLICT DO NOTHING'
                    ).format(sql.Identifier(tenant['id']), sql.Identifier(tenant['id'])),
                    (cid, role_id),
                )
                if not cur.rowcount:
                    raise HTTPException(409, 'Role closed during submission; contact recruitment')
                conn.commit()
        finally:
            conn.close()
        invalidate_candidate_caches(tenant['id'])
        asyncio.get_running_loop().run_in_executor(None, _run_score_new_candidate_for_all_roles, cid, tenant['id'])
        return {'success': True, 'message': 'Application received'}
    except HTTPException:
        raise
    except ValueError as exc:
        msg = str(exc).strip()
        if 'already exists' in msg.lower():
            raise HTTPException(400, msg)
        raise HTTPException(400, 'Unable to accept this resume or duplicate application. Contact recruitment if needed.')
    except Exception:
        raise HTTPException(500, 'Application could not be processed. Contact recruitment.')
