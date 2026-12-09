from datetime import datetime
import io
from unittest.mock import MagicMock, patch
from openpyxl import load_workbook

from backend.common.utils.excel_utils import generate_weekly_dashboard_excel

from backend.core.notification_settings import EVENT_CATALOG_MAP
from backend.core.email_service_extended import send_weekly_dashboard_email, SENT_MOCK_EMAILS
from backend.core.scheduler_jobs import (
    send_weekly_dashboard_for_tenant,
    run_weekly_attendance_dashboard,
    send_profile_completion_reminders_for_tenant,
)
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
        "pending_ops": {
            "edit_requests": {
                "count": 1,
                "items": [{"employee_name": "Alice", "employee_code": "EMP01", "team": "Eng", "fields": "Phone", "actionee": "Org Admin / HR", "submitted_at": "2026-11-28"}],
            },
            "leave_requests": {
                "count": 1,
                "items": [{"employee_name": "Bob", "employee_code": "EMP02", "team": "Eng", "leave_type": "Casual Leave", "start_date": "2026-12-01", "end_date": "2026-12-02", "duration_days": 2, "actionee": "Manager One"}],
            },
            "attendance_corrections": {
                "count": 1,
                "items": [{"employee_name": "Charlie", "employee_code": "EMP03", "team": "Ops", "date": "2026-11-25", "clock_in": "09:30", "clock_out": "18:30", "actionee": "Team Lead One"}],
            },
        },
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
    assert "Pending Edits: 1" in SENT_MOCK_EMAILS[0]["body"]
    assert "Org Admin / HR" in SENT_MOCK_EMAILS[0]["body"]
    assert "Manager One" in SENT_MOCK_EMAILS[0]["body"]
    assert "Charlie" in SENT_MOCK_EMAILS[0]["body"]


def test_send_weekly_dashboard_for_tenant_deduplicates_and_respects_settings():
    mock_service = MagicMock()
    mock_service.get_weekly_dashboard_summary.return_value = {
        "rows": [{"quarter": "Q4", "week_label": "Wk 48", "total_employees": 10, "leave_applied": 1, "attendance_logged": 7, "attendance_missing": 2}],
        "latest_week": {"quarter": "Q4", "week_label": "Wk 48", "total_employees": 10, "leave_applied": 1, "attendance_logged": 7, "attendance_missing": 2},
        "defaulters": [
            {"name": "Charlie", "code": "EMP03", "team": "Ops", "missing_days": 1, "missing_dates": ["2026-11-25"]},
            {"name": "Dana", "code": "EMP04", "team": "Ops", "missing_days": 2, "missing_dates": ["2026-11-25", "2026-11-26"]},
        ],
    }

    mock_repo = MagicMock()
    mock_repo.get_tenant_org_admins.return_value = [{"email": "admin@acme.com", "name": "Admin"}]
    mock_repo.get_employees_for_reporting.return_value = [
        {"employee_code": "VP01", "name": "VP One", "email_id": "vp1@acme.com", "team": "Exec", "reporting_manager": None},
        {"employee_code": "PM01", "name": "PM One", "email_id": "pm1@acme.com", "team": "Ops", "reporting_manager": "VP01"},
        {"employee_code": "TL01", "name": "Team Lead One", "email_id": "tl1@acme.com", "team": "Ops", "reporting_manager": "PM01"},
        {"employee_code": "MGR03", "name": "Manager Three", "email_id": "mgr3@acme.com", "team": "Sales", "reporting_manager": None},
        {"employee_code": "EMP03", "name": "Charlie", "email_id": "charlie@acme.com", "team": "Ops", "reporting_manager": "TL01"},
        {"employee_code": "EMP04", "name": "Dana", "email_id": "dana@acme.com", "team": "Ops", "reporting_manager": "TL01"},
    ]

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

    # Emails:
    # 1. admin@acme.com (org-wide)
    # 2. hr@acme.com (custom org-wide)
    # 3. Ops dept: To=[charlie, dana], CC=[tl1] (ONLY immediate manager)
    # 4. PM01 subtree rollup
    # 5. VP01 subtree rollup
    # (MGR03 in Sales has 0 defaulters -> skipped)
    assert res["emails_sent"] == 5
    assert mock_send.call_count == 5
    dept_call = mock_send.call_args_list[2].kwargs
    assert dept_call["to_email"] == ["charlie@acme.com", "dana@acme.com"]
    assert dept_call["cc_emails"] == ["tl1@acme.com"]
    assert dept_call["department_label"] == "Ops"
    rollup_targets = {c.kwargs["to_email"] for c in mock_send.call_args_list[3:]}
    assert rollup_targets == {"pm1@acme.com", "vp1@acme.com"}
    # In-app: 1 admin + 1 immediate mgr (TL01) + 2 defaulters (EMP03, EMP04) + 2 upper mgrs (PM01, VP01) = 6
    assert res["in_app_sent"] == 6
    assert mock_notif.call_count == 6
    assert len(res["dispatches"]) == 5
    assert res["dispatches"][2]["to"] == ["charlie@acme.com", "dana@acme.com"]
    assert res["dispatches"][2]["cc"] == ["tl1@acme.com"]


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
        "pending_ops": {
            "edit_requests": {
                "count": 1,
                "items": [{"employee_name": "Alice", "employee_code": "EMP01", "team": "Eng", "fields": "Phone", "actionee": "Org Admin / HR", "submitted_at": "2026-12-05"}],
            },
            "leave_requests": {"count": 0, "items": []},
            "attendance_corrections": {"count": 0, "items": []},
        },
    }

    xlsx_bytes = generate_weekly_dashboard_excel(data, company_name="Acme Corp", is_org_wide=True)
    assert len(xlsx_bytes) > 0

    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Weekly Dashboard", "Defaulters", "Pending Approvals"]

    ws_dash = wb["Weekly Dashboard"]
    assert len(ws_dash._charts) == 2
    assert ws_dash["A8"].value == "Q4"
    assert ws_dash["B8"].value == "Wk 49"

    ws_def = wb["Defaulters"]
    assert ws_def["B5"].value == "Charlie"
    assert ws_def["F5"].value == 2


def test_run_weekly_attendance_dashboard_respects_auto_manual_and_time():
    from zoneinfo import ZoneInfo

    # Monday 2026-12-07 14:00 IST
    ist_now = datetime(2026, 12, 7, 14, 0, tzinfo=ZoneInfo("Asia/Kolkata"))

    tenant_cfgs = {
        # Auto, Monday 14:00 -> SHOULD RUN
        "t_auto_due": {"schedule_mode": "auto", "schedule_day": "mon", "schedule_time": "14:00"},
        # Auto, Monday 15:00 -> NOT YET
        "t_auto_later": {"schedule_mode": "auto", "schedule_day": "mon", "schedule_time": "15:00"},
        # Auto, Tuesday 09:00 -> WRONG DAY
        "t_wrong_day": {"schedule_mode": "auto", "schedule_day": "tue", "schedule_time": "09:00"},
        # Manual only -> SKIPPED
        "t_manual": {"schedule_mode": "manual", "schedule_day": "mon", "schedule_time": "09:00"},
    }

    mock_conn = MagicMock()
    mock_cur = MagicMock()
    mock_conn.cursor.return_value = mock_cur
    mock_cur.fetchone.return_value = None  # not sent yet

    with patch(
        "backend.core.scheduler_jobs.get_active_tenants",
        return_value=[(k, k) for k in tenant_cfgs],
    ), patch(
        "backend.core.scheduler_jobs.get_tenant_notification_setting",
        side_effect=lambda tid, _key: tenant_cfgs[tid],
    ), patch(
        "backend.core.scheduler_jobs.get_db_connection",
        return_value=mock_conn,
    ), patch(
        "backend.core.scheduler_jobs.send_weekly_dashboard_for_tenant"
    ) as mock_dispatch:
        run_weekly_attendance_dashboard(now=ist_now)

    mock_dispatch.assert_called_once()
    assert mock_dispatch.call_args.kwargs["tenant_id"] == "t_auto_due"


def test_manager_with_zero_defaulters_but_pending_approvals_is_notified():
    mock_service = MagicMock()
    mock_service.get_weekly_dashboard_summary.return_value = {
        "rows": [{"quarter": "Q4", "week_label": "Wk 49", "total_employees": 5, "leave_applied": 1, "attendance_logged": 5, "attendance_missing": 0}],
        "latest_week": {"quarter": "Q4", "week_label": "Wk 49", "total_employees": 5, "leave_applied": 1, "attendance_logged": 5, "attendance_missing": 0},
        "defaulters": [],
        "pending_ops": {
            "edit_requests": {"count": 0, "items": []},
            "leave_requests": {
                "count": 1,
                "items": [{"employee_name": "Sales Rep", "employee_code": "SLS01", "team": "Sales", "leave_type": "Casual Leave", "start_date": "2026-12-08", "end_date": "2026-12-09", "duration_days": 2, "actionee": "Manager Three"}],
            },
            "attendance_corrections": {"count": 0, "items": []},
        },
    }

    mock_repo = MagicMock()
    mock_repo.get_tenant_org_admins.return_value = [{"email": "admin@acme.com", "name": "Admin"}]
    mock_repo.get_employees_for_reporting.return_value = [
        {"employee_code": "MGR03", "name": "Manager Three", "email_id": "mgr3@acme.com", "team": "Sales", "reporting_manager": None},
        {"employee_code": "SLS01", "name": "Sales Rep", "email_id": "sls1@acme.com", "team": "Sales", "reporting_manager": "MGR03"},
    ]

    cfg = {
        "email_enabled": True,
        "in_app_enabled": True,
        "recipient_roles": ["org_admin", "manager", "employee"],
        "custom_emails": [],
    }

    with patch("backend.core.scheduler_jobs.get_tenant_notification_setting", return_value=cfg), \
         patch("backend.core.scheduler_jobs.AttendanceService", return_value=mock_service), \
         patch("backend.core.scheduler_jobs.AttendanceRepository", return_value=mock_repo), \
         patch("backend.core.scheduler_jobs.send_weekly_dashboard_email", return_value=True) as mock_send, \
         patch("backend.core.scheduler_jobs.add_notification") as mock_notif:
        res = send_weekly_dashboard_for_tenant("tenant_acme", company_name="Acme Corp")

    # 1 org admin + 1 manager (MGR03 has 0 defaulters but 1 pending leave approval) = 2 emails
    assert res["emails_sent"] == 2
    assert mock_send.call_count == 2
    assert mock_send.call_args_list[1].kwargs["to_email"] == "mgr3@acme.com"
    assert mock_send.call_args_list[1].kwargs["dashboard_data"]["defaulters"] == []
    assert mock_send.call_args_list[1].kwargs["dashboard_data"]["pending_ops"]["leave_requests"]["count"] == 1
    assert res["in_app_sent"] == 2
    assert mock_notif.call_count == 2


def test_profile_completion_reminders_daily_for_5_days_and_friday_for_existing():
    from zoneinfo import ZoneInfo

    incomplete_emps = [
        {"employee_code": "NEW01", "name": "New Hire", "email": "new@acme.com", "doj": "2026-12-06", "team": "Eng", "missing_fields": ["PAN Number"]},
        {"employee_code": "OLD01", "name": "Existing Emp", "email": "old@acme.com", "doj": "2026-11-20", "team": "Ops", "missing_fields": ["CV / Resume"]},
        {"employee_code": "FUT01", "name": "Future Joiner", "email": "fut@acme.com", "doj": "2026-12-15", "team": "Ops", "missing_fields": ["ID Proof"]},
    ]

    mock_emp_repo = MagicMock()
    mock_emp_repo.get_incomplete_profile_employees.return_value = incomplete_emps
    mock_att_repo = MagicMock()
    mock_att_repo.get_company_name.return_value = "Acme Corp"
    mock_conn = MagicMock()
    mock_cur = MagicMock()
    mock_conn.cursor.return_value = mock_cur
    mock_cur.fetchone.return_value = None

    cfg = {"email_enabled": True, "in_app_enabled": True}

    # 1. Tuesday 2026-12-08 (days_since_doj: NEW01=2, OLD01=18, FUT01=-7)
    tuesday_now = datetime(2026, 12, 8, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    with patch("backend.core.scheduler_jobs.get_tenant_notification_setting", return_value=cfg), \
         patch("backend.modules.deploy.repositories.employee_repo.EmployeeRepository", return_value=mock_emp_repo), \
         patch("backend.core.scheduler_jobs.AttendanceRepository", return_value=mock_att_repo), \
         patch("backend.core.scheduler_jobs.get_db_connection", return_value=mock_conn), \
         patch("backend.core.scheduler_jobs.send_profile_completion_reminder_email", return_value=True) as mock_send, \
         patch("backend.core.scheduler_jobs.add_notification"):
        res_tue = send_profile_completion_reminders_for_tenant("tenant_acme", now=tuesday_now)

    assert res_tue["emails_sent"] == 1
    assert mock_send.call_args.kwargs["to_email"] == "new@acme.com"
    assert mock_send.call_args.kwargs["cadence"] == "daily_new"

    # 2. Friday 2026-12-11 (days_since_doj: NEW01=5 -> still daily_new; OLD01=21 -> weekly_friday)
    friday_now = datetime(2026, 12, 11, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    with patch("backend.core.scheduler_jobs.get_tenant_notification_setting", return_value=cfg), \
         patch("backend.modules.deploy.repositories.employee_repo.EmployeeRepository", return_value=mock_emp_repo), \
         patch("backend.core.scheduler_jobs.AttendanceRepository", return_value=mock_att_repo), \
         patch("backend.core.scheduler_jobs.get_db_connection", return_value=mock_conn), \
         patch("backend.core.scheduler_jobs.send_profile_completion_reminder_email", return_value=True) as mock_send, \
         patch("backend.core.scheduler_jobs.add_notification"):
        res_fri = send_profile_completion_reminders_for_tenant("tenant_acme", now=friday_now)

    assert res_fri["emails_sent"] == 2
    sent_map = {c.kwargs["to_email"]: c.kwargs["cadence"] for c in mock_send.call_args_list}
    assert sent_map == {"new@acme.com": "daily_new", "old@acme.com": "weekly_friday"}
