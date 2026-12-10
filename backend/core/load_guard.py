"""Per-process admission control. Never queue unlimited expensive HTTP work."""
import os
import logging
import time
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

class LoadGuard:
    def __init__(self, app):
        self.app = app
        self.active = 0
        self.heavy = 0
        self.max_active = max(1, int(os.getenv('HTTP_MAX_INFLIGHT', '64')))
        self.max_heavy = max(1, int(os.getenv('HTTP_MAX_HEAVY', '4')))

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['path'] == '/api/health':
            return await self.app(scope, receive, send)
        path = scope['path']
        heavy = (path.startswith('/api/careers/') and scope['method'] == 'POST') or (path.startswith('/api/source/') and (any(part in path for part in ('/search', '/resume-preview')) or (scope['method'] == 'POST' and any(part in path for part in ('/upload', '/bulk-upload', '/import')))))
        if self.active >= self.max_active or (heavy and self.heavy >= self.max_heavy):
            return await JSONResponse({'detail':'Server busy. Please retry shortly.'}, status_code=503, headers={'Retry-After':'3'})(scope, receive, send)
        self.active += 1
        if heavy: self.heavy += 1
        start = time.monotonic()
        try:
            await self.app(scope, receive, send)
        finally:
            self.active -= 1
            if heavy: self.heavy -= 1
            elapsed = time.monotonic() - start
            if elapsed > 3:
                # No applicant names, query strings, resume content or tokens.
                logger.warning('Slow HTTP request method=%s elapsed=%.2fs', scope['method'], elapsed)
