"""Bounded, tenant-scoped original PDF / plain-text Word preview."""
import io
import os
from pathlib import Path
import tempfile
import zipfile
from fastapi import HTTPException
from backend.core.database import DATA_DIR
from backend.common.services import storage_service as storage

MAX_BYTES = 20 * 1024 * 1024
MAX_TEXT = 300_000


def read_resume(path, tenant):
    if path.startswith(('https://', 'http://')):
        prefix = (f'{storage._S3_ENDPOINT}/{storage._S3_BUCKET}/' if storage._S3_ENDPOINT else f'https://{storage._S3_BUCKET}.s3.{storage._S3_REGION}.amazonaws.com/')
        if not storage._USE_S3 or not path.startswith(prefix):
            raise HTTPException(404, 'Resume storage unavailable')
        key = path[len(prefix):]
        if not key.startswith(f'{tenant}/'):
            raise HTTPException(404, 'Resume not found')
        obj = storage._get_s3().get_object(Bucket=storage._S3_BUCKET, Key=key)
        body = obj['Body']
        try:
            if obj.get('ContentLength', 0) > MAX_BYTES:
                raise HTTPException(413, 'Resume too large for preview; download the original instead')
            data = body.read(MAX_BYTES + 1)
        finally:
            body.close()
    else:
        file = Path(path).resolve()
        root = Path(DATA_DIR).resolve()
        allowed = (root / tenant, root / 'uploads' / tenant)
        if not any(file.is_relative_to(p) for p in allowed) or not file.is_file():
            raise HTTPException(404, 'Resume not found in tenant storage')
        with file.open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, 'Resume too large for preview; download the original instead')
    return data


def render_preview(path, tenant, extract_text):
    ext = os.path.splitext(path.split('?')[0])[1].lower()
    if ext not in ('.pdf', '.docx', '.doc', '.txt'):
        raise HTTPException(415, 'Preview supports PDF, Word and text documents')
    data = read_resume(path, tenant)
    if ext == '.pdf':
        if not data.startswith(b'%PDF-'):
            raise HTTPException(422, 'Invalid PDF')
        return data, 'application/pdf'
    if ext == '.txt':
        return data.decode('utf-8', errors='replace')[:MAX_TEXT], 'text/plain'
    if ext == '.docx':
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if len(archive.infolist()) > 2000 or sum(x.file_size for x in archive.infolist()) > 40 * 1024 * 1024 or 'word/document.xml' not in archive.namelist():
                    raise ValueError('Invalid Word archive')
        except (ValueError, zipfile.BadZipFile):
            raise HTTPException(422, 'Word file is invalid or too large to preview')
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / ('resume' + ext)
        file.write_bytes(data)
        text = extract_text(str(file), ext)
    if not text.strip():
        raise HTTPException(422, 'No readable text; download the original file')
    return text[:MAX_TEXT], 'text/plain'
