import pytest
from unittest.mock import MagicMock, patch
from backend.modules.deploy.services.attendance_service import AttendanceService
from backend.modules.deploy.schemas.attendance import EditAttendanceRequest


@patch("backend.modules.deploy.services.attendance_service.add_notification")
def test_self_service_correction_cancels_pending_leave(mock_notif):
    service = AttendanceService(tenant_id="test_tenant")
    service.repo = MagicMock()
    service.repo.get_todays_attendance.return_value = None
    service.repo.get_leaves_covering_date.return_value = [
        {
            "id": 21,
            "employee_code": "EMP001",
            "leave_type": "Casual",
            "start_date": "2026-12-01",
            "end_date": "2026-12-01",
            "duration_days": 1.0,
            "start_day_type": "Full Day",
            "end_day_type": "Full Day",
            "status": "Pending",
        }
    ]
    service.holiday_repo = MagicMock()
    service.holiday_repo.get_holidays_in_range.return_value = []

    with patch.object(service, "_is_self_service_date", return_value=True):
        res = service.apply_self_service_correction(
            employee_code="EMP001",
            date_str="2026-12-01",
            clock_in="09:30:00",
            clock_out="18:30:00",
            reason="Worked instead of taking leave",
            client_date="2026-12-01",
        )

    assert res["success"] is True
    service.repo.update_leave_status.assert_called_once_with(
        21, "Cancelled", "Cancelled/adjusted by employee self-service attendance log", "test_tenant"
    )
    service.repo.revert_leave_balance.assert_not_called()
    service.repo.upsert_attendance.assert_called_once()


def test_self_service_correction_blocked_on_approved_leave():
    service = AttendanceService(tenant_id="test_tenant")
    service.repo = MagicMock()
    service.repo.get_leaves_covering_date.return_value = [
        {
            "id": 22,
            "employee_code": "EMP001",
            "leave_type": "Sick",
            "start_date": "2026-12-01",
            "end_date": "2026-12-01",
            "duration_days": 1.0,
            "status": "Approved",
        }
    ]
    service.holiday_repo = MagicMock()
    service.holiday_repo.get_holidays_in_range.return_value = []

    with patch.object(service, "_is_self_service_date", return_value=True):
        with pytest.raises(ValueError) as exc:
            service.apply_self_service_correction(
                employee_code="EMP001",
                date_str="2026-12-01",
                clock_in="09:30:00",
                clock_out="18:30:00",
                reason="Worked on approved leave",
                client_date="2026-12-01",
            )
    assert "approved leave" in str(exc.value).lower()


@patch("backend.modules.deploy.services.attendance_service.add_notification")
def test_correction_request_allowed_inside_window_for_approved_leave_and_approval_restores_quota(mock_notif):
    service = AttendanceService(tenant_id="test_tenant")
    service.repo = MagicMock()
    service.repo.get_leaves_covering_date.return_value = [
        {
            "id": 23,
            "employee_code": "EMP001",
            "leave_type": "Casual",
            "start_date": "2026-12-01",
            "end_date": "2026-12-01",
            "duration_days": 1.0,
            "start_day_type": "Full Day",
            "end_day_type": "Full Day",
            "status": "Approved",
        }
    ]
    service.repo.get_manager_code.return_value = "MGR001"
    service.repo.get_employee_email.return_value = None
    service.holiday_repo = MagicMock()
    service.holiday_repo.get_holidays_in_range.return_value = []

    with patch.object(service, "_is_self_service_date", return_value=True):
        with patch("backend.core.notification_settings.get_tenant_notification_setting", return_value={"recipient_roles": [], "email_enabled": False}):
            req_res = service.apply_correction_request(
                employee_code="EMP001",
                date_str="2026-12-01",
                clock_in="09:00:00",
                clock_out="18:00:00",
                reason="Worked on leave day",
                client_date="2026-12-01",
            )
    assert req_res["success"] is True
    service.repo.create_correction_request.assert_called_once()

    # Now manager approves
    service.repo.get_correction_request_by_id.return_value = {
        "id": 100,
        "employee_code": "EMP001",
        "date": "2026-12-01",
        "clock_in": "09:00:00",
        "clock_out": "18:00:00",
        "clock_out_date": "2026-12-01",
        "reason": "Worked on leave day",
        "correction_track": "requested",
        "status": "Pending",
    }
    service.repo.get_user_role.return_value = "Employee"
    service.repo.get_todays_attendance.return_value = None
    service.get_leave_balance = MagicMock(return_value={
        "total_leaves": 15.0,
        "used_leaves": 4.0,
        "extended_leaves": 0.0,
    })

    app_res = service.approve_reject_correction_request(100, "Approved", None, "manager", "MGR001")
    assert app_res["success"] is True
    assert "quota restored" in app_res["message"]
    service.repo.update_leave_status.assert_called_once_with(
        23, "Cancelled", "Overridden by approved attendance correction", "test_tenant"
    )
    service.repo.revert_leave_balance.assert_called_once_with("EMP001", 1.0, 0.0, "test_tenant")
    service.repo.upsert_attendance.assert_called_once()


def test_multiday_approved_leave_split_when_middle_day_worked():
    service = AttendanceService(tenant_id="test_tenant")
    service.repo = MagicMock()
    service.holiday_repo = MagicMock()
    service.holiday_repo.get_holidays_in_range.return_value = []
    # 2026-12-01 (Tue), 2026-12-02 (Wed), 2026-12-03 (Thu) -> 3 working days
    service.repo.get_leaves_covering_date.return_value = [
        {
            "id": 30,
            "employee_code": "EMP001",
            "leave_type": "Casual",
            "start_date": "2026-12-01",
            "end_date": "2026-12-03",
            "duration_days": 3.0,
            "start_day_type": "Full Day",
            "end_day_type": "Full Day",
            "reason": "Trip",
            "status": "Approved",
        }
    ]
    service.get_leave_balance = MagicMock(return_value={
        "total_leaves": 15.0,
        "used_leaves": 3.0,
        "extended_leaves": 0.0,
    })

    adj = service._remove_day_from_leave("EMP001", "2026-12-02", "Worked middle day")
    assert adj is not None
    assert adj["restored_days"] == 1.0
    service.repo.update_leave_range.assert_called_once_with(
        30, "2026-12-01", "2026-12-01", 1.0, "Full Day", "Full Day", "test_tenant"
    )
    service.repo.create_leave_request.assert_called_once_with(
        "EMP001", "2026-12-03", "2026-12-03", 1.0, "Full Day", "Full Day", "Casual", "Trip", "Approved", "test_tenant"
    )
    service.repo.revert_leave_balance.assert_called_once_with("EMP001", 1.0, 0.0, "test_tenant")


@patch("backend.modules.deploy.services.attendance_service.add_notification")
def test_management_edit_attendance_overrides_approved_leave_and_restores_quota(mock_notif):
    service = AttendanceService(tenant_id="test_tenant")
    service.repo = MagicMock()
    service.holiday_repo = MagicMock()
    service.holiday_repo.get_holidays_in_range.return_value = []
    service.repo.get_leaves_covering_date.return_value = [
        {
            "id": 40,
            "employee_code": "EMP005",
            "leave_type": "Casual",
            "start_date": "2026-12-01",
            "end_date": "2026-12-01",
            "duration_days": 1.0,
            "start_day_type": "Full Day",
            "end_day_type": "Full Day",
            "status": "Approved",
        }
    ]
    service.get_leave_balance = MagicMock(return_value={
        "total_leaves": 15.0,
        "used_leaves": 2.0,
        "extended_leaves": 0.0,
    })

    req = EditAttendanceRequest(
        employee_code="EMP005",
        date="2026-12-01",
        clock_in="09:00:00",
        clock_out="18:00:00",
        work_log="Worked on site",
        cancel_overlapping_leave=True,
    )
    res = service.edit_attendance(req)
    assert res["success"] is True
    assert res["status"] == "Present"
    assert res["leave_adjusted"] is True
    assert res["restored_days"] == 1.0
    service.repo.update_leave_status.assert_called_once_with(
        40, "Cancelled", "Overridden by management attendance edit", "test_tenant"
    )
    service.repo.revert_leave_balance.assert_called_once_with("EMP005", 1.0, 0.0, "test_tenant")
    service.repo.upsert_attendance.assert_called_once()


def test_correction_window_includes_pending_and_approved_leave_info():
    service = AttendanceService(tenant_id="test_tenant")
    service.repo = MagicMock()
    service.holiday_repo = MagicMock()
    service.holiday_repo.get_holidays_in_range.return_value = []
    service.repo.get_employee_doj.return_value = None
    service.repo.get_attendance_in_range.return_value = []
    service.repo.get_my_corrections.return_value = []
    service.repo.get_employee_leaves.return_value = [
        {
            "id": 51,
            "leave_type": "Casual",
            "status": "Pending",
            "start_date": "2026-12-01",
            "end_date": "2026-12-01",
            "duration_days": 1.0,
            "start_day_type": "Full Day",
            "end_day_type": "Full Day",
        },
        {
            "id": 52,
            "leave_type": "Sick",
            "status": "Approved",
            "start_date": "2026-11-30",
            "end_date": "2026-11-30",
            "duration_days": 1.0,
            "start_day_type": "Full Day",
            "end_day_type": "Full Day",
        },
    ]

    window = service.get_correction_window("EMP001", client_date="2026-12-01")
    days_by_date = {d["date"]: d for d in window["days"]}

    assert days_by_date["2026-12-01"]["leave_info"]["id"] == 51
    assert days_by_date["2026-12-01"]["leave_info"]["status"] == "Pending"
    assert days_by_date["2026-12-01"]["is_leave"] is False

    assert days_by_date["2026-11-30"]["leave_info"]["id"] == 52
    assert days_by_date["2026-11-30"]["leave_info"]["status"] == "Approved"
    assert days_by_date["2026-11-30"]["is_leave"] is True
