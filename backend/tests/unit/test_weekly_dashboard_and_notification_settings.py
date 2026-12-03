from datetime import datetime
import io
from unittest.mock import MagicMock, patch
from openpyxl import load_workbook

from backend.common.utils.excel_utils import generate_weekly_dashboard_excel

from backend.core.notification_settings import EVENT_CATALOG_MAP
from backend.core.email_service_extended import send_weekly_dashboard_email, SENT_MOCK_EMAILS
from backend.core.scheduler_jobs import send_weekly_dashboard_for_tenant
from backend.modules.deploy.services.attendance_service import AttendanceService
from backend.modules.deploy.services.notification_service import add_notification


def test_permanent_emails_excluded_from_notification_settings():
    permanent_keys = {
        "welcome_email",
        "onboarding_invitation",
        "new_employee_credentials",
        "password_reset",
        "temporary_password",
        "password_changed",
        "candidate_invite",
        "offer_letter",
        "offer_approval",
    }
    assert permanent_keys.isdisjoint(set(EVENT_CATALOG_MAP.keys()))
    assert "weekly_attendance_dashboard" in EVENT_CATALOG_MAP


def test_add_notification_respects_in_app_setting():
    with patch("backend.core.notification_settings.is_in_app_enabled", return_value=False), \
         patch("backend.modules.deploy.services.notification_service.NotificationService") as mock_svc_cls:
        add_notification(
            title="Test",
            message="Should be skipped",
            employee_code="EMP01",
            tenant_id="tenant_acme",
            event_key="weekly_attendance_dashboard",
        )
        mock_svc_cls.assert_not_called()

    with patch("backend.core.notification_settings.is_in_app_enabled", return_value=True), \
         patch("backend.modules.deploy.services.notification_service.NotificationService") as mock_svc_cls:
        add_notification(
            title="Test",
            message="Should be created",
            employee_code="EMP01",
            tenant_id="tenant_acme",
            event_key="weekly_attendance_dashboard",
        )
        mock_svc_cls.assert_called_once_with(tenant_id="tenant_acme")


def test_get_weekly_dashboard_summary_counts_and_defaulters():
    svc = AttendanceService.__new__(AttendanceService)
    svc.tenant_id = "tenant_acme"

    def fake_report(start_date, end_date, manager_code=None):
        return [
            {
                "name": "Alice",
                "code": "EMP01",
                "team": "Eng",
                "designation": "SDE",
                "days": [{"date": start_date, "status": "Present"}],
                "stats": {"present": 5, "half_day": 0, "leave": 0, "absent": 0, "holiday": 0},
            },
            {
                "name": "Bob",
                "code": "EMP02",
                "team": "Eng",
                "designation": "QA",
                "days": [{"date": start_date, "status": "Leave"}],
                "stats": {"present": 0, "half_day": 0, "leave": 2, "absent": 0, "holiday": 0},
            },
            {
                "name": "Charlie",
                "code": "EMP03",
                "team": "Ops",
                "designation": "Analyst",
                "days": [
                    {"date": start_date, "status": "Absent"},
                    {"date": end_date, "status": "Absent"},
                ],
                "stats": {"present": 0, "half_day": 0, "leave": 0, "absent": 2, "holiday": 0},
            },
        ]

    svc.get_attendance_report = fake_report
    res = svc.get_weekly_dashboard_summary(reference_date=datetime(2026, 12, 1), num_weeks=4)

    assert len(res["rows"]) == 4
    latest = res["latest_week"]
    assert latest["total_employees"] == 3
    assert latest["leave_applied"] == 1
    assert latest["attendance_logged"] == 1
    assert latest["attendance_missing"] == 1
    assert len(res["defaulters"]) == 1
    assert res["defaulters"][0]["name"] == "Charlie"
    assert res["defaulters"][0]["missing_days"] == 2


def test_send_weekly_dashboard_email_mock():
    SENT_MOCK_EMAILS.clear()
    data = {
        "rows": [
            {
                "quarter": "Q4",
                "week_label": "Wk 48",
                "start_date": "2026-11-23",
                "end_date": "2026-11-29",
                "total_employees": 40,
                "leave_applied": 2,
                "attendance_logged": 30,
                "attendance_missing": 8,
            }
        ],
        "latest_week": {
            "quarter": "Q4",
            "week_label": "Wk 48",
            "start_date": "2026-11-23",
            "end_date": "2026-11-29",
            "total_employees": 40,
            "leave_applied": 2,
            "attendance_logged": 30,
            "attendance_missing": 8,
        },
        "defaulters": [
            {"name": "Charlie", "code": "EMP03", "team": "Ops", "missing_days": 2, "missing_dates": ["2026-11-24"]}
        ],
    }
    with patch("backend.core.email_service_extended._get_smtp_config", return_value=("", 587, "", "")):
        ok = send_weekly_dashboard_email(
            to_email="admin@acme.com",
            recipient_name="Acme Admin",
            dashboard_data=data,
            company_name="Acme Corp",
            is_org_wide=True,
        )
    assert ok is True
    assert len(SENT_MOCK_EMAILS) == 1
    assert "Weekly Missing Hours Report | Week Ending 29 November 2026" in SENT_MOCK_EMAILS[0]["subject"]
    assert "Total Defaulters: 1" in SENT_MOCK_EMAILS[0]["body"]
    assert "Charlie" in SENT_MOCK_EMAILS[0]["body"]


def test_send_weekly_dashboard_for_tenant_deduplicates_and_respects_settings():
    mock_service = MagicMock()

    def fake_summary(reference_date=None, manager_code=None):
        if manager_code == "MGR03":
            # Manager 3's team has ZERO defaulters -> should NOT receive email or in-app
            return {
                "rows": [{"quarter": "Q4", "week_label": "Wk 48", "total_employees": 5, "leave_applied": 0, "attendance_logged": 5, "attendance_missing": 0}],
                "latest_week": {"quarter": "Q4", "week_label": "Wk 48", "total_employees": 5, "leave_applied": 0, "attendance_logged": 5, "attendance_missing": 0},
                "defaulters": [],
            }
        return {
            "rows": [{"quarter": "Q4", "week_label": "Wk 48", "total_employees": 10, "leave_applied": 1, "attendance_logged": 8, "attendance_missing": 1}],
            "latest_week": {"quarter": "Q4", "week_label": "Wk 48", "total_employees": 10, "leave_applied": 1, "attendance_logged": 8, "attendance_missing": 1},
            "defaulters": [{"name": "Charlie", "code": "EMP03", "team": "Ops", "missing_days": 1, "missing_dates": ["2026-11-25"]}],
        }

    mock_service.get_weekly_dashboard_summary.side_effect = fake_summary

    mock_repo = MagicMock()
    mock_repo.get_tenant_org_admins.return_value = [{"email": "admin@acme.com", "name": "Admin"}]
    mock_repo.get_all_managers.return_value = ["MGR01", "MGR02", "MGR03"]
    mock_repo.get_employee_email.side_effect = lambda code, tid: {
        "MGR01": "admin@acme.com",
        "MGR02": "mgr2@acme.com",
        "MGR03": "mgr3@acme.com",
        "EMP03": "charlie@acme.com",
    }.get(code)
    mock_repo.get_employee_name.side_effect = lambda code, tid: {
        "MGR01": "Admin Mgr",
        "MGR02": "Manager Two",
        "MGR03": "Manager Three",
        "EMP03": "Charlie",
    }.get(code)

    cfg = {
        "email_enabled": True,
        "in_app_enabled": True,
        "recipient_roles": ["org_admin", "manager", "employee"],
        "custom_emails": ["hr@acme.com"],
    }

    with patch("backend.core.scheduler_jobs.get_tenant_notification_setting", return_value=cfg), \
         patch("backend.core.scheduler_jobs.AttendanceService", return_value=mock_service), \
         patch("backend.core.scheduler_jobs.AttendanceRepository", return_value=mock_repo), \
         patch("backend.core.scheduler_jobs.send_weekly_dashboard_email", return_value=True) as mock_send, \
         patch("backend.core.scheduler_jobs.add_notification") as mock_notif:
        res = send_weekly_dashboard_for_tenant("tenant_acme", company_name="Acme Corp")

    # Emails: 1 org admin + 1 custom (hr@acme.com) + 1 manager (MGR01 dup skipped, MGR03 has 0 defaulters skipped) + 1 defaulter (charlie@acme.com) = 4
    assert res["emails_sent"] == 4
    assert mock_send.call_count == 4
    # In-app: 1 admin + 2 managers with defaulters (MGR01, MGR02) + 1 defaulter (EMP03) = 4
    assert res["in_app_sent"] == 4
    assert mock_notif.call_count == 4


def test_generate_weekly_dashboard_excel_has_sheets_and_charts():
    data = {
        "rows": [
            {
                "quarter": "Q4",
                "week_label": "Wk 49",
                "start_date": "2026-11-30",
                "end_date": "2026-12-06",
                "total_employees": 40,
                "leave_applied": 2,
                "attendance_logged": 30,
                "attendance_missing": 8,
            },
            {
                "quarter": "Q4",
                "week_label": "Wk 50",
                "start_date": "2026-12-07",
                "end_date": "2026-12-13",
                "total_employees": 40,
                "leave_applied": 1,
                "attendance_logged": 39,
                "attendance_missing": 0,
            },
        ],
        "latest_week": {
            "quarter": "Q4",
            "week_label": "Wk 50",
            "start_date": "2026-12-07",
            "end_date": "2026-12-13",
            "total_employees": 40,
            "leave_applied": 1,
            "attendance_logged": 39,
            "attendance_missing": 0,
        },
        "defaulters": [
            {"name": "Charlie", "code": "EMP03", "team": "Ops", "designation": "Analyst", "missing_days": 2, "missing_dates": ["2026-12-08", "2026-12-09"]}
        ],
    }

    xlsx_bytes = generate_weekly_dashboard_excel(data, company_name="Acme Corp", is_org_wide=True)
    assert len(xlsx_bytes) > 0

    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Weekly Dashboard", "Defaulters"]

    ws_dash = wb["Weekly Dashboard"]
    assert len(ws_dash._charts) == 2
    assert ws_dash["A8"].value == "Q4"
    assert ws_dash["B8"].value == "Wk 49"

    ws_def = wb["Defaulters"]
    assert ws_def["B5"].value == "Charlie"
    assert ws_def["F5"].value == 2
