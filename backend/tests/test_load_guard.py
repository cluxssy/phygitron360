import asyncio
import unittest
from unittest.mock import patch
from backend.core.load_guard import LoadGuard

class LoadGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_heavy_limit_does_not_block_health_and_releases_slot(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def app(scope, receive, send):
            if scope['path'] != '/api/health':
                entered.set()
                await release.wait()
            await send({'type':'http.response.start','status':200,'headers':[]})
            await send({'type':'http.response.body','body':b'ok'})
        async def request(guard, path):
            messages = []
            async def send(message): messages.append(message)
            async def receive(): return {'type':'http.request','body':b''}
            await guard({'type':'http','path':path,'method':'GET'}, receive, send)
            return messages[0]['status']
        with patch.dict('os.environ', {'HTTP_MAX_INFLIGHT':'3','HTTP_MAX_HEAVY':'1'}):
            guard = LoadGuard(app)
        task = asyncio.create_task(request(guard, '/api/source/candidates/search'))
        await entered.wait()
        self.assertEqual(await request(guard, '/api/source/candidates/search'), 503)
        self.assertEqual(await request(guard, '/api/health'), 200)
        release.set()
        self.assertEqual(await task, 200)
        self.assertEqual(await request(guard, '/api/source/candidates/search'), 200)
        self.assertEqual((guard.active, guard.heavy), (0,0))

    async def test_release_on_failure(self):
        async def app(scope, receive, send): raise RuntimeError('test')
        guard = LoadGuard(app)
        with self.assertRaises(RuntimeError):
            await guard({'type':'http','path':'/api/source/candidates/search','method':'GET'},None,None)
        self.assertEqual((guard.active,guard.heavy),(0,0))
