import asyncio
from datetime import datetime
import calendar
from backend.core.database import get_db_connection
from backend.modules.deploy.services.attendance_service import AttendanceService
from backend.modules.deploy.repositories.attendance_repo import AttendanceRepository
from backend.core.email_service_extended import send_bimonthly_report_email, send_weekly_dashboard_email
from backend.core.notification_settings import get_tenant_notification_setting
from backend.modules.deploy.services.notification_service import add_notification

def get_active_tenants():
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, company_name FROM public.tenants WHERE is_active = TRUE")
        return cur.fetchall()
    except Exception:
        return []
    finally:
        conn.close()

def run_missed_clockout_check():
    tenants = get_active_tenants()
    for tenant_id, company_name in tenants:
        try:
            service = AttendanceService(tenant_id=tenant_id)
            service.check_and_trigger_missed_clockout_reminders()
        except Exception as e:
            print(f"Error running missed clockout check for tenant {tenant_id}: {e}")

def run_bimonthly_report():
    today = datetime.now()
    year = today.year
    month = today.month
    day = today.day
    
    last_day = calendar.monthrange(year, month)[1]
    
    cycle = None
    if day == 15:
        cycle = 'mid'
    elif day == last_day:
        cycle = 'end'
        
    if not cycle:
        return
        
    # Check idempotency
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id FROM public.bimonthly_report_log WHERE year = %s AND month = %s AND cycle = %s",
            (year, month, cycle)
        )
        if cur.fetchone():
            return # Already sent
            
        cur.execute(
            "INSERT INTO public.bimonthly_report_log (year, month, cycle) VALUES (%s, %s, %s)",
            (year, month, cycle)
        )
        conn.commit()
    except Exception as e:
        print(f"Error checking/inserting bimonthly log: {e}")
        return
    finally:
        conn.close()

    cycle_num = 1 if cycle == 'mid' else 2
    period_label = f"1st - 15th {calendar.month_name[month]} {year}" if cycle == 'mid' else f"16th - {last_day}th {calendar.month_name[month]} {year}"

    tenants = get_active_tenants()
    for tenant_id, company_name in tenants:
        try:
            bimonthly_cfg = get_tenant_notification_setting(tenant_id, "bimonthly_attendance_report")
            if not bimonthly_cfg.get("email_enabled", True):
                continue
            allowed_roles = set(bimonthly_cfg.get("recipient_roles", ["org_admin", "manager"]))
            custom_emails = bimonthly_cfg.get("custom_emails", [])

            service = AttendanceService(tenant_id=tenant_id)
            repo = AttendanceRepository()
            sent_emails = set()

            # 1. Send Organization-Wide Report to Org Admin(s) & custom recipients
            if "org_admin" in allowed_roles or custom_emails:
                org_report_data = service.get_bimonthly_report(year, month, cycle_num, manager_code=None)
                if org_report_data:
                    if "org_admin" in allowed_roles:
                        org_admins = repo.get_tenant_org_admins(tenant_id)
                        for admin in org_admins:
                            admin_email = admin.get('email')
                            admin_name = admin.get('name') or f"{company_name} Administrator"
                            if not admin_email:
                                continue
                            send_bimonthly_report_email(
                                to_email=admin_email,
                                manager_name=admin_name,
                                report_data=org_report_data,
                                period_label=period_label,
                                company_name=company_name,
                                is_org_wide=True
                            )
                            sent_emails.add(admin_email.strip().lower())

                    for custom_email in custom_emails:
                        if custom_email.strip().lower() in sent_emails:
                            continue
                        send_bimonthly_report_email(
                            to_email=custom_email,
                            manager_name=f"{company_name} Team",
                            report_data=org_report_data,
                            period_label=period_label,
                            company_name=company_name,
                            is_org_wide=True
                        )
                        sent_emails.add(custom_email.strip().lower())

            # 2. Send Team-Specific Attendance Reports to Line Managers
            if "manager" in allowed_roles:
                managers = repo.get_all_managers(tenant_id)
                for manager_code in managers:
                    manager_email = repo.get_employee_email(manager_code, tenant_id)
                    manager_name = repo.get_employee_name(manager_code, tenant_id)
                    if not manager_email:
                        continue

                    # Skip if this manager is an Org Admin who already received the full organization-wide report
                    if manager_email.strip().lower() in sent_emails:
                        continue

                    report_data = service.get_bimonthly_report(year, month, cycle_num, manager_code=manager_code)
                    if not report_data:
                        continue

                    send_bimonthly_report_email(
                        to_email=manager_email,
                        manager_name=manager_name,
                        report_data=report_data,
                        period_label=period_label,
                        company_name=company_name,
                        is_org_wide=False
                    )
                    sent_emails.add(manager_email.strip().lower())
        except Exception as e:
            print(f"Error sending bimonthly report for tenant {tenant_id}: {e}")


def send_weekly_dashboard_for_tenant(
    tenant_id: str,
    company_name: str = None,
    reference_date: datetime = None,
) -> dict:
    """
    Compute and dispatch the Weekly Missing Hours Report & Defaulters for a single tenant:
    - Org Admins (if 'org_admin' enabled) + custom_emails: org-wide report
    - Line Managers (if 'manager' enabled): ONLY managers whose team has >= 1 defaulter
    - Defaulter Employees (if 'employee' enabled): all defaulters for the latest week
    """
    cfg = get_tenant_notification_setting(tenant_id, "weekly_attendance_dashboard")
    email_enabled = bool(cfg.get("email_enabled", True))
    in_app_enabled = bool(cfg.get("in_app_enabled", True))
    allowed_roles = set(cfg.get("recipient_roles", ["org_admin", "manager", "employee"]))
    custom_emails = cfg.get("custom_emails", [])

    if not email_enabled and not in_app_enabled:
        return {"emails_sent": 0, "in_app_sent": 0, "skipped": True}

    service = AttendanceService(tenant_id=tenant_id)
    repo = AttendanceRepository()
    resolved_company = company_name or repo.get_company_name(tenant_id)
    sent_emails = set()
    emails_sent = 0
    in_app_sent = 0

    org_dashboard = service.get_weekly_dashboard_summary(reference_date=reference_date, manager_code=None)
    org_latest = org_dashboard.get("latest_week") or {}
    org_defaulters = org_dashboard.get("defaulters") or []
    org_week_tag = f"{org_latest.get('quarter', '')} {org_latest.get('week_label', '')}".strip()

    # 1. Org-Wide Report to Org Admins & Custom Recipients
    if "org_admin" in allowed_roles or custom_emails:
        if email_enabled:
            if "org_admin" in allowed_roles:
                for admin in repo.get_tenant_org_admins(tenant_id):
                    admin_email = (admin.get("email") or "").strip()
                    if not admin_email or admin_email.lower() in sent_emails:
                        continue
                    admin_name = admin.get("name") or f"{resolved_company} Administrator"
                    if send_weekly_dashboard_email(
                        to_email=admin_email,
                        recipient_name=admin_name,
                        dashboard_data=org_dashboard,
                        company_name=resolved_company,
                        is_org_wide=True,
                    ):
                        emails_sent += 1
                    sent_emails.add(admin_email.lower())

            for ce in custom_emails:
                ce_clean = ce.strip().lower()
                if not ce_clean or ce_clean in sent_emails:
                    continue
                if send_weekly_dashboard_email(
                    to_email=ce_clean,
                    recipient_name=f"{resolved_company} Team",
                    dashboard_data=org_dashboard,
                    company_name=resolved_company,
                    is_org_wide=True,
                ):
                    emails_sent += 1
                sent_emails.add(ce_clean)

        if in_app_enabled and "org_admin" in allowed_roles:
            def_names = ", ".join(d["name"] for d in org_defaulters[:5])
            if len(org_defaulters) > 5:
                def_names += f" +{len(org_defaulters) - 5} more"
            summary_msg = (
                f"{org_week_tag} | Total Defaulters: {len(org_defaulters)} "
                f"({org_latest.get('attendance_logged', 0)}/{org_latest.get('total_employees', 0)} logged, "
                f"{org_latest.get('leave_applied', 0)} on leave)."
            )
            if org_defaulters:
                summary_msg += f" Defaulters: {def_names}."
            add_notification(
                title=f"Weekly Missing Hours Report ({org_week_tag})",
                message=summary_msg,
                employee_code=None,
                n_type="AdminAlert",
                tenant_id=tenant_id,
                event_key="weekly_attendance_dashboard",
            )
            in_app_sent += 1

    # 2. Team-Specific Report to Line Managers — ONLY if their team has defaulters
    if "manager" in allowed_roles:
        for manager_code in repo.get_all_managers(tenant_id):
            team_dashboard = service.get_weekly_dashboard_summary(reference_date=reference_date, manager_code=manager_code)
            latest = team_dashboard.get("latest_week") or {}
            defaulters = team_dashboard.get("defaulters") or []
            if latest.get("total_employees", 0) == 0 or not defaulters:
                continue

            week_tag = f"{latest.get('quarter', '')} {latest.get('week_label', '')}".strip()
            manager_email = (repo.get_employee_email(manager_code, tenant_id) or "").strip()
            manager_name = repo.get_employee_name(manager_code, tenant_id) or "Manager"

            if email_enabled and manager_email and manager_email.lower() not in sent_emails:
                if send_weekly_dashboard_email(
                    to_email=manager_email,
                    recipient_name=manager_name,
                    dashboard_data=team_dashboard,
                    company_name=resolved_company,
                    is_org_wide=False,
                ):
                    emails_sent += 1
                sent_emails.add(manager_email.lower())

            if in_app_enabled:
                def_names = ", ".join(d["name"] for d in defaulters[:5])
                if len(defaulters) > 5:
                    def_names += f" +{len(defaulters) - 5} more"
                msg = (
                    f"Team ({week_tag}) | Total Defaulters: {len(defaulters)}. "
                    f"Defaulters: {def_names}."
                )
                add_notification(
                    title=f"Team Missing Hours ({week_tag})",
                    message=msg,
                    employee_code=manager_code,
                    n_type="AdminAlert",
                    tenant_id=tenant_id,
                    event_key="weekly_attendance_dashboard",
                )
                in_app_sent += 1

    # 3. Direct Notification & Email to All Defaulters
    if "employee" in allowed_roles and org_defaulters:
        for defaulter in org_defaulters:
            emp_code = defaulter.get("code")
            if not emp_code:
                continue
            emp_email = (repo.get_employee_email(emp_code, tenant_id) or "").strip()
            emp_name = defaulter.get("name") or emp_code

            if email_enabled and emp_email and emp_email.lower() not in sent_emails:
                personal_dashboard = {
                    "rows": org_dashboard.get("rows") or [],
                    "latest_week": org_latest,
                    "defaulters": [defaulter],
                }
                if send_weekly_dashboard_email(
                    to_email=emp_email,
                    recipient_name=emp_name,
                    dashboard_data=personal_dashboard,
                    company_name=resolved_company,
                    is_org_wide=False,
                ):
                    emails_sent += 1
                sent_emails.add(emp_email.lower())

            if in_app_enabled:
                dates_str = ", ".join(defaulter.get("missing_dates") or [])
                add_notification(
                    title=f"Action Required: Missing Working Hours ({org_week_tag})",
                    message=f"Your working hours were not updated in Employee Central ({defaulter.get('missing_days', 0)} day(s): {dates_str}). Please update immediately.",
                    employee_code=emp_code,
                    n_type="Alert",
                    tenant_id=tenant_id,
                    event_key="weekly_attendance_dashboard",
                )
                in_app_sent += 1

    return {"emails_sent": emails_sent, "in_app_sent": in_app_sent, "skipped": False}


def run_weekly_attendance_dashboard():
    """Scheduled Tuesday 2:00 PM IST job: dispatch Weekly Attendance Dashboard per active tenant."""
    today = datetime.now()
    iso_year, iso_week, _ = today.isocalendar()

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id FROM public.weekly_report_log WHERE year = %s AND iso_week = %s",
            (iso_year, iso_week),
        )
        if cur.fetchone():
            return  # Already sent for this ISO week
        cur.execute(
            "INSERT INTO public.weekly_report_log (year, iso_week) VALUES (%s, %s)",
            (iso_year, iso_week),
        )
        conn.commit()
    except Exception as e:
        print(f"Error checking/inserting weekly_report_log: {e}")
        return
    finally:
        conn.close()

    for tenant_id, company_name in get_active_tenants():
        try:
            send_weekly_dashboard_for_tenant(tenant_id=tenant_id, company_name=company_name)
        except Exception as e:
            print(f"Error sending weekly attendance dashboard for tenant {tenant_id}: {e}")


async def run_weekly_market_pulse_sync():
    """Weekly background job: sync global external market pulse and refresh active tenant forecasts."""
    from backend.modules.source.services.market_pulse_service import MarketPulseService
    from backend.modules.source.services.skill_forecast_service import SkillForecastService

    try:
        pulse_svc = MarketPulseService(tenant_id="public")
        sync_res = await pulse_svc.sync_market_pulse(trigger_type="scheduled", recompute_tenant=False)
        print(f"[MarketPulse] Scheduled sync completed: {sync_res.get('status')}", flush=True)
    except Exception as e:
        print(f"[MarketPulse] Scheduled global sync error: {e}", flush=True)
        return

    tenants = await asyncio.to_thread(get_active_tenants)
    for tenant_id, _company_name in tenants:
        try:
            await asyncio.to_thread(SkillForecastService(tenant_id=tenant_id).recompute_forecasts)
        except Exception as e:
            print(f"[MarketPulse] Recompute failed for tenant {tenant_id}: {e}", flush=True)
