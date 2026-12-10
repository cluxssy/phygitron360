"""
Verify Module — Live Monitoring API & Telemetry Store
=====================================================
WebSocket hub and HTTP snapshot endpoints for monitoring 100+ concurrent candidates.

Architecture:
  - TelemetryStore: keeps high-frequency heartbeats & lightweight JPEG thumbnails
    in Redis (with 120s TTL) when REDIS_URL is reachable, or an in-memory TTL store
    in single-worker local mode (avoids high-frequency Postgres writes).
  - ConnectionManager: uses Redis Pub/Sub across Gunicorn/Uvicorn workers when
    available, falling back transparently to local in-process delivery.
  - Option A Live Feed: candidates stream compressed 320x240 JPEG thumbnails every
    10-15s (plus immediately on violation), switching to 1.5s fast mode only while
    a proctor actively inspects that candidate's drawer.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

from backend.core.dependencies import get_current_user, require_permission
from backend.core.permissions import P

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/verify/live-monitor", tags=["Verify - Live Monitor"])

REDIS_URL = os.getenv("REDIS_URL", "").strip()
TELEMETRY_TTL_SECONDS = 120
MAX_THUMBNAIL_BYTES = 180_000  # ~180 KB cap per compressed thumbnail


# ---------------------------------------------------------------------------
# Ephemeral Telemetry & Thumbnail Store (Redis + In-Memory TTL Fallback)
# ---------------------------------------------------------------------------

class LiveTelemetryStore:
    def __init__(self) -> None:
        self._mem_telemetry: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
        self._mem_thumbnails: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
        self._redis = None
        self._redis_failed_until: float = 0.0

    def _use_redis(self) -> bool:
        if not REDIS_URL or time.time() < self._redis_failed_until:
            return False
        # Skip attempting Redis connect when pointing at default localhost unconfigured
        if os.getenv("VERIFY_DISABLE_REDIS_LIVE", "").lower() == "true":
            return False
        return True

    async def _get_redis(self):
        if not self._use_redis():
            return None
        if self._redis is None:
            try:
                import redis.asyncio as aioredis
                client = aioredis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=1.5)
                await client.ping()
                self._redis = client
            except Exception as exc:
                logger.debug("Redis unavailable for live telemetry, using in-memory store: %s", exc)
                self._redis = None
                self._redis_failed_until = time.time() + 30.0
        return self._redis

    def _prune_expired(self) -> None:
        cutoff = time.time() - TELEMETRY_TTL_SECONDS
        for store in (self._mem_telemetry, self._mem_thumbnails):
            stale = [k for k, v in store.items() if float(v.get("_ts", 0)) < cutoff]
            for k in stale:
                store.pop(k, None)

    async def set_telemetry(self, tenant_id: str, asm_id: int, user_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        now = time.time()
        entry = {
            "user_id": user_id,
            "question_index": data.get("question_index"),
            "total_questions": data.get("total_questions"),
            "section_title": data.get("section_title") or "",
            "camera_ok": bool(data.get("camera_ok", True)),
            "mic_ok": bool(data.get("mic_ok", True)),
            "last_seen": datetime.now(timezone.utc).isoformat(),
            "_ts": now,
        }
        self._prune_expired()
        self._mem_telemetry[(tenant_id, asm_id, user_id)] = entry

        r = await self._get_redis()
        if r is not None:
            try:
                await r.hset(f"verify:telemetry:{tenant_id}:{asm_id}", str(user_id), json.dumps(entry))
                await r.expire(f"verify:telemetry:{tenant_id}:{asm_id}", TELEMETRY_TTL_SECONDS * 2)
            except Exception:
                pass
        return {k: v for k, v in entry.items() if k != "_ts"}

    async def set_thumbnail(self, tenant_id: str, asm_id: int, user_id: int, image: str) -> Dict[str, Any]:
        now = time.time()
        entry = {
            "user_id": user_id,
            "image": image,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "_ts": now,
        }
        self._prune_expired()
        self._mem_thumbnails[(tenant_id, asm_id, user_id)] = entry

        r = await self._get_redis()
        if r is not None:
            try:
                await r.hset(f"verify:thumbs:{tenant_id}:{asm_id}", str(user_id), json.dumps(entry))
                await r.expire(f"verify:thumbs:{tenant_id}:{asm_id}", TELEMETRY_TTL_SECONDS * 2)
            except Exception:
                pass
        return {k: v for k, v in entry.items() if k != "_ts"}

    async def get_snapshot(self, tenant_id: str, asm_id: int) -> Tuple[Dict[int, Dict[str, Any]], Dict[int, Dict[str, Any]]]:
        self._prune_expired()
        telemetry: Dict[int, Dict[str, Any]] = {}
        thumbnails: Dict[int, Dict[str, Any]] = {}

        r = await self._get_redis()
        if r is not None:
            try:
                raw_tel = await r.hgetall(f"verify:telemetry:{tenant_id}:{asm_id}")
                cutoff = time.time() - TELEMETRY_TTL_SECONDS
                for uid_str, raw_val in raw_tel.items():
                    parsed = json.loads(raw_val)
                    if float(parsed.get("_ts", 0)) >= cutoff:
                        telemetry[int(uid_str)] = {k: v for k, v in parsed.items() if k != "_ts"}
                raw_th = await r.hgetall(f"verify:thumbs:{tenant_id}:{asm_id}")
                for uid_str, raw_val in raw_th.items():
                    parsed = json.loads(raw_val)
                    if float(parsed.get("_ts", 0)) >= cutoff:
                        thumbnails[int(uid_str)] = {k: v for k, v in parsed.items() if k != "_ts"}
                return telemetry, thumbnails
            except Exception:
                pass

        for (t_id, a_id, u_id), val in self._mem_telemetry.items():
            if t_id == tenant_id and a_id == asm_id:
                telemetry[u_id] = {k: v for k, v in val.items() if k != "_ts"}
        for (t_id, a_id, u_id), val in self._mem_thumbnails.items():
            if t_id == tenant_id and a_id == asm_id:
                thumbnails[u_id] = {k: v for k, v in val.items() if k != "_ts"}
        return telemetry, thumbnails


telemetry_store = LiveTelemetryStore()


# ---------------------------------------------------------------------------
# WebSocket Connection Manager (with optional Redis Pub/Sub backplane)
# ---------------------------------------------------------------------------

class ConnectionManager:
    def __init__(self) -> None:
        self.active_connections: Dict[int, List[WebSocket]] = {}
        self.candidate_connections: Dict[Tuple[int, int], WebSocket] = {}
        self._pub_redis = None
        self._sub_task: Optional[asyncio.Task] = None
        self._redis_disabled_until: float = 0.0

    async def connect(self, websocket: WebSocket, asm_id: int) -> None:
        await websocket.accept()
        self.active_connections.setdefault(asm_id, []).append(websocket)
        await self._ensure_pubsub_listener()
        logger.info("Recruiter connected to monitor asm_id %s", asm_id)

    def disconnect(self, websocket: WebSocket, asm_id: int) -> None:
        conns = self.active_connections.get(asm_id)
        if conns and websocket in conns:
            conns.remove(websocket)
            if not conns:
                del self.active_connections[asm_id]

    async def connect_candidate(self, websocket: WebSocket, asm_id: int, user_id: int) -> None:
        await websocket.accept()
        self.candidate_connections[(asm_id, user_id)] = websocket
        await self._ensure_pubsub_listener()

    def disconnect_candidate(self, asm_id: int, user_id: int, websocket: Optional[WebSocket] = None) -> None:
        key = (asm_id, user_id)
        existing = self.candidate_connections.get(key)
        if existing is not None and (websocket is None or existing is websocket):
            del self.candidate_connections[key]

    async def _get_pub_redis(self):
        if not REDIS_URL or time.time() < self._redis_disabled_until:
            return None
        if os.getenv("VERIFY_DISABLE_REDIS_LIVE", "").lower() == "true":
            return None
        if self._pub_redis is None:
            try:
                import redis.asyncio as aioredis
                client = aioredis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=1.5)
                await client.ping()
                self._pub_redis = client
            except Exception as exc:
                logger.debug("Redis pub/sub unavailable, falling back locally: %s", exc)
                self._pub_redis = None
                self._redis_disabled_until = time.time() + 30.0
        return self._pub_redis

    async def _ensure_pubsub_listener(self) -> None:
        if self._sub_task is not None and not self._sub_task.done():
            return
        r = await self._get_pub_redis()
        if r is None:
            return
        try:
            import redis.asyncio as aioredis
            sub_client = aioredis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=1.5)
            pubsub = sub_client.pubsub()
            await pubsub.psubscribe("verify:live_monitor:*")

            async def _reader() -> None:
                try:
                    async for msg in pubsub.listen():
                        if msg.get("type") != "pmessage":
                            continue
                        try:
                            channel = str(msg.get("channel") or "")
                            asm_id = int(channel.rsplit(":", 1)[-1])
                            event = json.loads(msg.get("data") or "{}")
                            await self._deliver_local(asm_id, event)
                        except Exception:
                            continue
                except asyncio.CancelledError:
                    pass
                except Exception as exc:
                    logger.warning("Live monitor Redis pubsub stopped: %s", exc)
                finally:
                    try:
                        await pubsub.close()
                        await sub_client.close()
                    except Exception:
                        pass

            self._sub_task = asyncio.create_task(_reader())
        except Exception as exc:
            logger.debug("Could not initialize Redis pubsub listener: %s", exc)
            self._redis_disabled_until = time.time() + 30.0

    async def _deliver_local(self, asm_id: int, event: Dict[str, Any]) -> None:
        if event.get("event_type") == "proctor_command":
            target_uid = event.get("target_user_id")
            if target_uid is not None:
                ws = self.candidate_connections.get((asm_id, int(target_uid)))
                if ws is not None:
                    try:
                        await ws.send_json(event)
                    except Exception:
                        self.disconnect_candidate(asm_id, int(target_uid), ws)
            return

        connections = list(self.active_connections.get(asm_id, []))
        dead_connections = []
        for connection in connections:
            try:
                await connection.send_json(event)
            except Exception:
                dead_connections.append(connection)

        for dead in dead_connections:
            self.disconnect(dead, asm_id)

    async def broadcast_event(self, asm_id: int, event: Dict[str, Any]) -> None:
        """Broadcast via Redis Pub/Sub when available so all workers receive it, else locally."""
        r = await self._get_pub_redis()
        if r is not None:
            try:
                await r.publish(f"verify:live_monitor:{asm_id}", json.dumps(event))
                if not self._sub_task or self._sub_task.done():
                    await self._deliver_local(asm_id, event)
                return
            except Exception:
                self._pub_redis = None
                self._redis_disabled_until = time.time() + 30.0

        await self._deliver_local(asm_id, event)


manager = ConnectionManager()


# ---------------------------------------------------------------------------
# WebSocket Auth Helper
# ---------------------------------------------------------------------------

async def _authenticate_ws(websocket: WebSocket, asm_id: int, require_monitor: bool) -> Optional[Dict[str, Any]]:
    token = websocket.query_params.get("token") or websocket.cookies.get("session_token")
    if not token:
        await websocket.close(code=4001)
        return None

    from backend.core.database import get_db_connection
    from backend.core.auth import _normalize_roles, _resolve_permissions, _resolve_tenant_modules
    from backend.core.permissions import _is_platform_admin
    from psycopg2.extras import RealDictCursor

    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET search_path TO public")
            cur.execute(
                "SELECT user_id, tenant_id, expires_at FROM sessions WHERE session_token = %s",
                (token,),
            )
            sess = cur.fetchone()
            if not sess:
                await websocket.close(code=4001)
                return None

            expires_at = sess.get("expires_at")
            if isinstance(expires_at, str):
                try:
                    expires_at = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
                except Exception:
                    expires_at = None
            if expires_at and datetime.now() > expires_at:
                await websocket.close(code=4001)
                return None

            user_id = sess["user_id"]
            tenant_id = sess["tenant_id"] or "public"
            cur.execute(f'SET search_path TO "{tenant_id}", public')
            cur.execute(
                "SELECT role, roles, templates, is_active FROM users WHERE id = %s",
                (user_id,),
            )
            user_row = cur.fetchone()
            if not user_row or not user_row.get("is_active", 1):
                await websocket.close(code=4001)
                return None

            raw_roles = list(user_row.get("templates") or []) + list(user_row.get("roles") or [])
            raw_roles.append(user_row.get("role"))
            norm_roles = _normalize_roles(raw_roles)

            if require_monitor:
                if not _is_platform_admin(norm_roles):
                    modules_enabled = [m.lower() for m in _resolve_tenant_modules(tenant_id, cur)]
                    if "verify" not in modules_enabled:
                        await websocket.close(code=4003)
                        return None
                    perms = _resolve_permissions(user_id, norm_roles, tenant_id, cur)
                    if not perms.get(P.MODULE_VERIFY_ACCESS) or not perms.get(P.VERIFY_MONITORING_VIEW):
                        await websocket.close(code=4003)
                        return None
            else:
                cur.execute(
                    """
                    SELECT status, terminated_by_proctor
                    FROM assessment_assignments
                    WHERE assessment_id = %s AND user_id = %s
                    LIMIT 1
                    """,
                    (asm_id, user_id),
                )
                assign = cur.fetchone()
                if not assign or assign.get("terminated_by_proctor") or (assign.get("status") or "").lower() in (
                    "submitted", "graded", "terminated", "expired"
                ):
                    await websocket.close(code=4003)
                    return None

            return {"user_id": user_id, "tenant_id": tenant_id}
    except Exception as exc:
        logger.error("WebSocket auth error: %s", exc)
        await websocket.close(code=4000)
        return None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/{asm_id}/snapshot")
async def get_live_monitor_snapshot(
    asm_id: int,
    current_user: dict = Depends(require_permission([
        P.VERIFY_MONITORING_VIEW,
        P.VERIFY_ASSESS_ASSIGN,
        P.VERIFY_RESULTS_VIEW,
    ])),
):
    """Return initial candidate roster, recent strike history, active telemetry, and latest thumbnails."""
    from backend.modules.verify.repositories.assignment_repo import AssignmentRepository

    tenant_id = current_user.get("tenant_id", "public")
    repo = AssignmentRepository(tenant_id=tenant_id)
    candidates = repo.get_assignment_candidates(asm_id)
    strike_history = repo.get_strike_history(asm_id, limit=200)
    telemetry, thumbnails = await telemetry_store.get_snapshot(tenant_id, asm_id)
    return {
        "success": True,
        "data": {
            "candidates": candidates,
            "strike_history": strike_history,
            "telemetry": telemetry,
            "thumbnails": thumbnails,
        },
    }


@router.websocket("/{asm_id}")
async def live_monitor_endpoint(websocket: WebSocket, asm_id: int):
    """Recruiter live monitor WebSocket supporting focus requests for high-rate inspect frames."""
    ctx = await _authenticate_ws(websocket, asm_id, require_monitor=True)
    if not ctx:
        return
    finally:
        conn.close()

    await manager.connect(websocket, asm_id)
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if isinstance(msg, dict) and msg.get("action") == "focus_candidate" and msg.get("user_id"):
                await send_candidate_command(
                    asm_id,
                    int(msg["user_id"]),
                    "set_focus_rate",
                    {"focused": bool(msg.get("focused", False))},
                )
    except WebSocketDisconnect:
        manager.disconnect(websocket, asm_id)
        logger.info("Recruiter disconnected from asm_id %s", asm_id)


@router.websocket("/{asm_id}/candidate")
async def candidate_telemetry_endpoint(websocket: WebSocket, asm_id: int):
    """Candidate live telemetry WebSocket: receives heartbeats + compressed JPEG thumbnails and relays proctor commands."""
    ctx = await _authenticate_ws(websocket, asm_id, require_monitor=False)
    if not ctx:
        return

    user_id = ctx["user_id"]
    tenant_id = ctx["tenant_id"]
    await manager.connect_candidate(websocket, asm_id, user_id)
    await notify_live_monitor(asm_id, "candidate_online", user_id, {"online": True})

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if not isinstance(msg, dict):
                continue

            mtype = msg.get("type")
            if mtype == "heartbeat":
                tel = await telemetry_store.set_telemetry(tenant_id, asm_id, user_id, msg)
                await notify_live_monitor(asm_id, "candidate_heartbeat", user_id, tel)
            elif mtype == "snapshot":
                img = msg.get("image")
                if isinstance(img, str) and img.startswith("data:image/") and len(img) <= MAX_THUMBNAIL_BYTES:
                    snap = await telemetry_store.set_thumbnail(tenant_id, asm_id, user_id, img)
                    await notify_live_monitor(asm_id, "snapshot_updated", user_id, snap)
    except WebSocketDisconnect:
        manager.disconnect_candidate(asm_id, user_id, websocket)
        await notify_live_monitor(asm_id, "candidate_offline", user_id, {"online": False})


async def notify_live_monitor(asm_id: int, event_type: str, user_id: int, details: Optional[Dict[str, Any]] = None) -> None:
    """Broadcast a candidate or proctor event to connected monitors."""
    event = {
        "event_type": event_type,
        "user_id": user_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "details": details or {},
    }
    await manager.broadcast_event(asm_id, event)


async def send_candidate_command(asm_id: int, target_user_id: int, command: str, payload: Optional[Dict[str, Any]] = None) -> None:
    """Send a proctor control command (warn | extend_time | terminate | set_focus_rate) to a specific candidate."""
    event = {
        "event_type": "proctor_command",
        "target_user_id": target_user_id,
        "command": command,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "payload": payload or {},
    }
    await manager.broadcast_event(asm_id, event)
