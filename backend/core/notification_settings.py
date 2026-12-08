"""
Per-Tenant Notification Settings Registry & Service
====================================================
Controls configurable email & in-app notifications per tenant.
Permanent/system-critical emails (welcome, onboarding invite, temp passwords,
password resets, password changed, external candidate invites, offer letters,
and offer approvals) are intentionally excluded so core workflows never break.
"""

from typing import Dict, List, Any, Optional
import logging
from psycopg2.extras import RealDictCursor
from backend.core.database import get_db_connection

logger = logging.getLogger(__name__)

# Ordered catalog of configurable notification events
NOTIFICATION_EVENTS: List[Dict[str, Any]] = [
    {
        "event_key": "weekly_attendance_dashboard",
        "label": "Weekly Missing Hours Report & Defaulters",
        "category": "Employee Central — Attendance",
        "description": "Crisp weekly missing working-hours report + detailed Excel dashboard sent every Monday to defaulters, org admins, and managers with defaulting team members.",
        "supports_email": True,
        "supports_in_app": True,
        "default_email_enabled": True,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["org_admin", "manager", "employee"],
        "default_recipient_roles": ["org_admin", "manager", "employee"],
        "supports_schedule": True,
        "default_schedule_mode": "auto",
        "default_schedule_day": "mon",
        "default_schedule_time": "09:00",
    },
    {
        "event_key": "bimonthly_attendance_report",
        "label": "Bi-Monthly Attendance Report (.xlsx)",
        "category": "Employee Central — Attendance",
        "description": "Excel attendance summary & daily matrix emailed on the 15th and last day of every month.",
        "supports_email": True,
        "supports_in_app": False,
        "default_email_enabled": True,
        "default_in_app_enabled": False,
        "allowed_recipient_roles": ["org_admin", "manager"],
        "default_recipient_roles": ["org_admin", "manager"],
    },
    {
        "event_key": "missed_clockout_reminder",
        "label": "Missed Clock-Out Reminder",
        "category": "Employee Central — Attendance",
        "description": "Automated reminder when an employee clocks in without a matching clock-out punch.",
        "supports_email": True,
        "supports_in_app": True,
        "default_email_enabled": True,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["employee", "manager", "org_admin"],
        "default_recipient_roles": ["employee"],
    },
    {
        "event_key": "attendance_correction_request",
        "label": "Attendance Correction Request & Approval",
        "category": "Employee Central — Attendance",
        "description": "Notifications when an employee submits an attendance correction or a manager approves/rejects it.",
        "supports_email": True,
        "supports_in_app": True,
        "default_email_enabled": True,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["manager", "org_admin", "employee"],
        "default_recipient_roles": ["manager", "employee"],
    },
    {
        "event_key": "leave_notifications",
        "label": "Leave Requests & Approvals",
        "category": "Employee Central — Leave",
        "description": "In-app notifications for leave applications, approvals, rejections, and cancellations.",
        "supports_email": False,
        "supports_in_app": True,
        "default_email_enabled": False,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["manager", "org_admin", "employee"],
        "default_recipient_roles": ["manager", "employee"],
    },
    {
        "event_key": "relieving_letter",
        "label": "Relieving Letter & Exit Email",
        "category": "Employee Central — Exit",
        "description": "Email sent to an exited employee with relieving & exit details upon offboarding.",
        "supports_email": True,
        "supports_in_app": False,
        "default_email_enabled": True,
        "default_in_app_enabled": False,
        "allowed_recipient_roles": ["employee", "org_admin"],
        "default_recipient_roles": ["employee"],
    },
    {
        "event_key": "offboarding_initiated",
        "label": "Offboarding Initiated",
        "category": "Employee Central — Exit",
        "description": "In-app alert when offboarding is initiated for an employee.",
        "supports_email": False,
        "supports_in_app": True,
        "default_email_enabled": False,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["employee", "org_admin"],
        "default_recipient_roles": ["employee"],
    },
    {
        "event_key": "payroll_payslip_available",
        "label": "Payslip Available",
        "category": "Employee Central — Payroll",
        "description": "In-app alert when a monthly payslip is processed and ready to view.",
        "supports_email": False,
        "supports_in_app": True,
        "default_email_enabled": False,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["employee"],
        "default_recipient_roles": ["employee"],
    },
    {
        "event_key": "training_assigned",
        "label": "Training Assigned",
        "category": "Employee Central — Learning",
        "description": "In-app alert when a training program is assigned to an employee.",
        "supports_email": False,
        "supports_in_app": True,
        "default_email_enabled": False,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["employee"],
        "default_recipient_roles": ["employee"],
    },
    {
        "event_key": "performance_review_updates",
        "label": "Performance Review Updates",
        "category": "Employee Central — Performance",
        "description": "In-app alerts for self-assessment submissions and manager review completions.",
        "supports_email": False,
        "supports_in_app": True,
        "default_email_enabled": False,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["org_admin", "manager", "employee"],
        "default_recipient_roles": ["org_admin", "employee"],
    },
    {
        "event_key": "profile_edit_requests",
        "label": "Profile Update & Edit Requests",
        "category": "Employee Central — Profiles",
        "description": "In-app alerts when employees request profile changes or admins update profiles.",
        "supports_email": False,
        "supports_in_app": True,
        "default_email_enabled": False,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["org_admin", "employee"],
        "default_recipient_roles": ["org_admin", "employee"],
    },
    {
        "event_key": "profile_completion_reminder",
        "label": "Incomplete Profile Reminders",
        "category": "Employee Central — Profiles",
        "description": "Daily reminders for new hires (first 5 days from DOJ) and weekly Friday reminders for existing employees with incomplete profiles.",
        "supports_email": True,
        "supports_in_app": True,
        "default_email_enabled": True,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["employee"],
        "default_recipient_roles": ["employee"],
    },
    {
        "event_key": "assessment_assigned",
        "label": "Assessment Assigned / Invitation",
        "category": "Assessment Central (Verify)",
        "description": "Email and in-app notification when an assessment is assigned to an employee or candidate.",
        "supports_email": True,
        "supports_in_app": True,
        "default_email_enabled": True,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["employee", "candidate"],
        "default_recipient_roles": ["employee", "candidate"],
    },
    {
        "event_key": "assessment_result_released",
        "label": "Assessment Result Released",
        "category": "Assessment Central (Verify)",
        "description": "In-app notification when assessment scores and feedback are released.",
        "supports_email": False,
        "supports_in_app": True,
        "default_email_enabled": False,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["employee", "candidate"],
        "default_recipient_roles": ["employee", "candidate"],
    },
    {
        "event_key": "internal_job_opportunity",
        "label": "Internal Job Opportunity",
        "category": "Talent Central (Source)",
        "description": "Email and in-app notification when an internal employee is invited to apply for an internal role.",
        "supports_email": True,
        "supports_in_app": True,
        "default_email_enabled": True,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["employee"],
        "default_recipient_roles": ["employee"],
    },
    {
        "event_key": "candidate_status_update",
        "label": "Candidate Status Update / Generic Notification",
        "category": "Talent Central (Source)",
        "description": "Email and in-app notifications for candidate pipeline status updates or general HR messages.",
        "supports_email": True,
        "supports_in_app": True,
        "default_email_enabled": True,
        "default_in_app_enabled": True,
        "allowed_recipient_roles": ["candidate"],
        "default_recipient_roles": ["candidate"],
    },
]

EVENT_CATALOG_MAP: Dict[str, Dict[str, Any]] = {
    e["event_key"]: e for e in NOTIFICATION_EVENTS
}


class NotificationSettingsService:
    """Manages per-tenant notification settings in the tenant's schema."""

    def __init__(self, tenant_id: str = "public"):
        self.tenant_id = tenant_id or "public"

    def _set_path(self, cur):
        cur.execute(f'SET search_path TO "{self.tenant_id}", public')

    def _ensure_table(self, cur):
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS notification_settings (
                event_key TEXT PRIMARY KEY,
                email_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                in_app_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                recipient_roles TEXT[] NOT NULL DEFAULT '{}'::text[],
                custom_emails TEXT[] NOT NULL DEFAULT '{}'::text[],
                schedule_mode TEXT NOT NULL DEFAULT 'auto',
                schedule_day TEXT NOT NULL DEFAULT 'mon',
                schedule_time TEXT NOT NULL DEFAULT '09:00',
                updated_by TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cur.execute("ALTER TABLE notification_settings ADD COLUMN IF NOT EXISTS schedule_mode TEXT NOT NULL DEFAULT 'auto'")
        cur.execute("ALTER TABLE notification_settings ADD COLUMN IF NOT EXISTS schedule_day TEXT NOT NULL DEFAULT 'mon'")
        cur.execute("ALTER TABLE notification_settings ADD COLUMN IF NOT EXISTS schedule_time TEXT NOT NULL DEFAULT '09:00'")

    def _default_for_event(self, meta: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "event_key": meta["event_key"],
            "label": meta["label"],
            "category": meta["category"],
            "description": meta["description"],
            "supports_email": meta["supports_email"],
            "supports_in_app": meta["supports_in_app"],
            "supports_schedule": bool(meta.get("supports_schedule", False)),
            "allowed_recipient_roles": list(meta["allowed_recipient_roles"]),
            "email_enabled": meta["default_email_enabled"],
            "in_app_enabled": meta["default_in_app_enabled"],
            "recipient_roles": list(meta["default_recipient_roles"]),
            "custom_emails": [],
            "schedule_mode": meta.get("default_schedule_mode", "auto"),
            "schedule_day": meta.get("default_schedule_day", "mon"),
            "schedule_time": meta.get("default_schedule_time", "09:00"),
            "updated_by": None,
            "updated_at": None,
        }

    def _apply_saved_row(self, item: Dict[str, Any], saved: Dict[str, Any], meta: Dict[str, Any]) -> Dict[str, Any]:
        if meta["supports_email"]:
            item["email_enabled"] = bool(saved.get("email_enabled", item["email_enabled"]))
        if meta["supports_in_app"]:
            item["in_app_enabled"] = bool(saved.get("in_app_enabled", item["in_app_enabled"]))
        saved_roles = saved.get("recipient_roles")
        if saved_roles is not None:
            allowed = set(meta["allowed_recipient_roles"])
            item["recipient_roles"] = [r for r in saved_roles if r in allowed]
        saved_custom = saved.get("custom_emails")
        if saved_custom is not None:
            item["custom_emails"] = [e.strip().lower() for e in saved_custom if e and e.strip()]
        if meta.get("supports_schedule"):
            mode = (saved.get("schedule_mode") or item["schedule_mode"]).strip().lower()
            if mode in ("auto", "manual"):
                item["schedule_mode"] = mode
            day = (saved.get("schedule_day") or item["schedule_day"]).strip().lower()
            if day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun"):
                item["schedule_day"] = day
            tm = (saved.get("schedule_time") or item["schedule_time"]).strip()
            if len(tm) == 5 and tm[2] == ":" and tm[:2].isdigit() and tm[3:].isdigit():
                item["schedule_time"] = tm
        item["updated_by"] = saved.get("updated_by")
        if saved.get("updated_at"):
            item["updated_at"] = saved["updated_at"].isoformat()
        return item

    def get_all_settings(self) -> List[Dict[str, Any]]:
        db_rows: Dict[str, Dict[str, Any]] = {}
        conn = None
        try:
            conn = get_db_connection()
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_path(cur)
                self._ensure_table(cur)
                conn.commit()
                cur.execute("SELECT * FROM notification_settings")
                for row in cur.fetchall():
                    db_rows[row["event_key"]] = dict(row)
        except Exception as e:
            logger.warning("Failed to load notification_settings for tenant %s: %s", self.tenant_id, e)
        finally:
            if conn:
                conn.close()

        result: List[Dict[str, Any]] = []
        for meta in NOTIFICATION_EVENTS:
            item = self._default_for_event(meta)
            saved = db_rows.get(meta["event_key"])
            if saved:
                self._apply_saved_row(item, saved, meta)
            result.append(item)
        return result

    def get_event_setting(self, event_key: str) -> Dict[str, Any]:
        meta = EVENT_CATALOG_MAP.get(event_key)
        if not meta:
            return {
                "event_key": event_key,
                "email_enabled": True,
                "in_app_enabled": True,
                "recipient_roles": [],
                "custom_emails": [],
            }
        item = self._default_for_event(meta)
        conn = None
        try:
            conn = get_db_connection()
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_path(cur)
                self._ensure_table(cur)
                conn.commit()
                cur.execute("SELECT * FROM notification_settings WHERE event_key = %s", (event_key,))
                saved = cur.fetchone()
                if saved:
                    self._apply_saved_row(item, dict(saved), meta)
        except Exception as e:
            logger.warning("Failed to fetch setting %s for tenant %s: %s", event_key, self.tenant_id, e)
        finally:
            if conn:
                conn.close()
        return item

    def update_settings(self, updates: List[Dict[str, Any]], updated_by: str) -> List[Dict[str, Any]]:
        valid_days = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_path(cur)
                self._ensure_table(cur)
                for upd in updates:
                    event_key = upd.get("event_key")
                    meta = EVENT_CATALOG_MAP.get(event_key)
                    if not meta:
                        raise ValueError(f"Unknown notification event_key: {event_key}")

                    email_enabled = bool(upd.get("email_enabled", meta["default_email_enabled"])) if meta["supports_email"] else False
                    in_app_enabled = bool(upd.get("in_app_enabled", meta["default_in_app_enabled"])) if meta["supports_in_app"] else False

                    allowed = set(meta["allowed_recipient_roles"])
                    raw_roles = upd.get("recipient_roles")
                    if raw_roles is None:
                        recipient_roles = list(meta["default_recipient_roles"])
                    else:
                        recipient_roles = [r for r in raw_roles if r in allowed]

                    raw_custom = upd.get("custom_emails") or []
                    custom_emails = []
                    seen = set()
                    for em in raw_custom:
                        clean = str(em or "").strip().lower()
                        if clean and "@" in clean and clean not in seen:
                            seen.add(clean)
                            custom_emails.append(clean)

                    schedule_mode = str(upd.get("schedule_mode") or meta.get("default_schedule_mode", "auto")).strip().lower()
                    if schedule_mode not in ("auto", "manual"):
                        raise ValueError("schedule_mode must be 'auto' or 'manual'")
                    schedule_day = str(upd.get("schedule_day") or meta.get("default_schedule_day", "mon")).strip().lower()
                    if schedule_day not in valid_days:
                        raise ValueError("schedule_day must be one of mon..sun")
                    schedule_time = str(upd.get("schedule_time") or meta.get("default_schedule_time", "09:00")).strip()
                    if not (len(schedule_time) == 5 and schedule_time[2] == ":" and schedule_time[:2].isdigit() and schedule_time[3:].isdigit()):
                        raise ValueError("schedule_time must be in HH:MM 24-hour format")
                    hh, mm = int(schedule_time[:2]), int(schedule_time[3:])
                    if not (0 <= hh <= 23 and 0 <= mm <= 59):
                        raise ValueError("schedule_time hours/minutes out of range")

                    cur.execute(
                        """
                        INSERT INTO notification_settings (
                            event_key, email_enabled, in_app_enabled, recipient_roles, custom_emails,
                            schedule_mode, schedule_day, schedule_time, updated_by, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                        ON CONFLICT (event_key) DO UPDATE SET
                            email_enabled = EXCLUDED.email_enabled,
                            in_app_enabled = EXCLUDED.in_app_enabled,
                            recipient_roles = EXCLUDED.recipient_roles,
                            custom_emails = EXCLUDED.custom_emails,
                            schedule_mode = EXCLUDED.schedule_mode,
                            schedule_day = EXCLUDED.schedule_day,
                            schedule_time = EXCLUDED.schedule_time,
                            updated_by = EXCLUDED.updated_by,
                            updated_at = CURRENT_TIMESTAMP
                        """,
                        (
                            event_key, email_enabled, in_app_enabled, recipient_roles, custom_emails,
                            schedule_mode, schedule_day, schedule_time, updated_by,
                        ),
                    )
                conn.commit()
        finally:
            conn.close()
        return self.get_all_settings()


# ── Convenience Guard Helpers ────────────────────────────────────────────────

def get_tenant_notification_setting(tenant_id: str, event_key: str) -> Dict[str, Any]:
    return NotificationSettingsService(tenant_id=tenant_id).get_event_setting(event_key)


def is_email_enabled(tenant_id: str, event_key: str) -> bool:
    return bool(get_tenant_notification_setting(tenant_id, event_key).get("email_enabled", True))


def is_in_app_enabled(tenant_id: str, event_key: str) -> bool:
    return bool(get_tenant_notification_setting(tenant_id, event_key).get("in_app_enabled", True))


def is_recipient_role_enabled(tenant_id: str, event_key: str, role: str) -> bool:
    roles = get_tenant_notification_setting(tenant_id, event_key).get("recipient_roles", [])
    return role in roles
