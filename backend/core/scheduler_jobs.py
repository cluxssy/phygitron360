import asyncio
from datetime import datetime
import calendar
from backend.core.database import get_db_connection
from backend.modules.deploy.services.attendance_service import AttendanceService
from backend.modules.deploy.repositories.attendance_repo import AttendanceRepository
from backend.core.email_service_extended import (
    send_bimonthly_report_email,
    send_weekly_dashboard_email,
    send_profile_completion_reminder_email,
)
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


def _resolve_immediate_manager_code(
    emp_code: str,
    by_code: dict,
    by_name: dict,
) -> str:
    """Return the immediate reporting_manager's employee_code (1 level up), if any."""
    curr = by_code.get(emp_code)
    if not curr:
        return ""
    mgr_ref = (curr.get("reporting_manager") or "").strip()
    if not mgr_ref:
        return ""
    mgr_obj = by_code.get(mgr_ref) or by_name.get(mgr_ref.lower())
    m_code = mgr_obj.get("employee_code") if mgr_obj else mgr_ref
    return m_code if m_code and m_code != emp_code else ""


def _collect_upper_manager_codes(
    emp_code: str,
    by_code: dict,
    by_name: dict,
) -> list:
    """
    Walk up reporting_manager links starting ABOVE the immediate manager (2+ levels up)
    to return all upper-hierarchy manager employee_codes (PM, Senior Manager, AVP, VP, etc.).
    """
    immediate_code = _resolve_immediate_manager_code(emp_code, by_code, by_name)
    if not immediate_code:
        return []
    upper = []
    visited = {emp_code, immediate_code}
    curr = by_code.get(immediate_code)
    while curr:
        mgr_ref = (curr.get("reporting_manager") or "").strip()
        if not mgr_ref:
            break
        mgr_obj = by_code.get(mgr_ref) or by_name.get(mgr_ref.lower())
        if mgr_obj:
            m_code = mgr_obj.get("employee_code")
            if not m_code or m_code in visited:
                break
            visited.add(m_code)
            upper.append(m_code)
            curr = mgr_obj
        else:
            if mgr_ref not in visited:
                visited.add(mgr_ref)
                upper.append(mgr_ref)
            break
    return upper


def _filter_pending_ops(org_pending_ops: dict, emp_codes: set) -> dict:
    """Scope org-wide pending_ops to a specific set of employee_codes."""
    filtered = {}
    for key in ("edit_requests", "leave_requests", "attendance_corrections"):
        items = [
            it for it in ((org_pending_ops or {}).get(key) or {}).get("items", [])
            if it.get("employee_code") in emp_codes
        ]
        filtered[key] = {"count": len(items), "items": items}
    return filtered


def send_weekly_dashboard_for_tenant(
    tenant_id: str,
    company_name: str = None,
    reference_date: datetime = None,
) -> dict:
    """
    Compute and dispatch the Weekly Missing Hours Report & Defaulters for a single tenant
    in a 3-tier hierarchy (works for any custom role/reporting tree):
    1. Org Admins (+ custom_emails): full organization-wide report + .xlsx dashboard.
    2. Per Department with defaulters: ONE email with
       To = defaulter employees in that department (1 email per employee)
       CC = ONLY their immediate reporting_manager (1 level up).
    3. Upper-Hierarchy Managers (2+ levels up: PM, Senior Mgr, AVP, VP, etc.):
       each receives ONE rollup email + .xlsx dashboard scoped to all defaulters
       under their reporting subtree (skipped if 0 defaulters under them).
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
    emails_sent = 0
    in_app_sent = 0
    dispatches = []

    org_dashboard = service.get_weekly_dashboard_summary(reference_date=reference_date, manager_code=None)
    org_latest = org_dashboard.get("latest_week") or {}
    org_defaulters = org_dashboard.get("defaulters") or []
    org_week_tag = f"{org_latest.get('quarter', '')} {org_latest.get('week_label', '')}".strip()

    # Build reporting hierarchy lookup once
    all_emps = repo.get_employees_for_reporting(None, tenant_id) or []
    by_code = {e["employee_code"]: e for e in all_emps if e.get("employee_code")}
    by_name = {e["name"].strip().lower(): e for e in all_emps if e.get("name")}

    def _resolve_email(code: str) -> str:
        emp = by_code.get(code)
        em = (emp.get("email_id") if emp else None) or repo.get_employee_email(code, tenant_id) or ""
        return em.strip().lower()

    def _resolve_name(code: str) -> str:
        emp = by_code.get(code)
        return (emp.get("name") if emp else None) or repo.get_employee_name(code, tenant_id) or "Manager"

    # 1. Org-Wide Report to Org Admins & Custom Recipients
    org_admin_emails = set()
    if "org_admin" in allowed_roles or custom_emails:
        if email_enabled:
            if "org_admin" in allowed_roles:
                for admin in repo.get_tenant_org_admins(tenant_id):
                    admin_email = (admin.get("email") or "").strip().lower()
                    if not admin_email or admin_email in org_admin_emails:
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
                        dispatches.append({"scope": "Org-Wide (Org Admin)", "to": [admin_email], "cc": [], "defaulters_count": len(org_defaulters)})
                    org_admin_emails.add(admin_email)

            for ce in custom_emails:
                ce_clean = ce.strip().lower()
                if not ce_clean or ce_clean in org_admin_emails:
                    continue
                if send_weekly_dashboard_email(
                    to_email=ce_clean,
                    recipient_name=f"{resolved_company} Team",
                    dashboard_data=org_dashboard,
                    company_name=resolved_company,
                    is_org_wide=True,
                ):
                    emails_sent += 1
                    dispatches.append({"scope": "Org-Wide (Custom)", "to": [ce_clean], "cc": [], "defaulters_count": len(org_defaulters)})
                org_admin_emails.add(ce_clean)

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

    # 2. Group Defaulters by Department:
    #    ONE email per department -> To: defaulters in that department, CC: ONLY their immediate manager
    dept_groups = {}
    for d in org_defaulters:
        dept_name = (d.get("team") or "").strip() or "General"
        dept_groups.setdefault(dept_name, []).append(d)

    emailed_defaulters = set()
    emailed_managers = set(org_admin_emails)
    notified_managers = set()
    # Map upper_manager_code -> list of subtree defaulters (2+ levels below them)
    upper_manager_defaulters = {}

    for dept_name, dept_defaulters in dept_groups.items():
        to_emails = []
        cc_emails = []
        dept_immediate_mgr_codes = []

        for d in dept_defaulters:
            emp_code = d.get("code")
            if not emp_code:
                continue
            if "employee" in allowed_roles:
                emp_email = _resolve_email(emp_code)
                if emp_email and emp_email not in emailed_defaulters and emp_email not in to_emails:
                    to_emails.append(emp_email)
                    emailed_defaulters.add(emp_email)

            if "manager" in allowed_roles:
                imm_code = _resolve_immediate_manager_code(emp_code, by_code, by_name)
                if imm_code:
                    if imm_code not in dept_immediate_mgr_codes:
                        dept_immediate_mgr_codes.append(imm_code)
                    imm_email = _resolve_email(imm_code)
                    if imm_email and imm_email not in to_emails and imm_email not in cc_emails:
                        cc_emails.append(imm_email)
                        emailed_managers.add(imm_email)

                for up_code in _collect_upper_manager_codes(emp_code, by_code, by_name):
                    upper_manager_defaulters.setdefault(up_code, []).append(d)

        # Send ONE email for this department (To: defaulters, CC: immediate managers only)
        if email_enabled and (to_emails or cc_emails):
            dept_emp_codes = {
                e["employee_code"] for e in all_emps
                if ((e.get("team") or "").strip() or "General") == dept_name
            } | {d.get("code") for d in dept_defaulters if d.get("code")}
            dept_dashboard = {
                "rows": org_dashboard.get("rows") or [],
                "latest_week": org_latest,
                "defaulters": dept_defaulters,
                "pending_ops": _filter_pending_ops(org_dashboard.get("pending_ops") or {}, dept_emp_codes),
            }
            primary_to = to_emails if to_emails else cc_emails
            primary_cc = cc_emails if to_emails else []
            if send_weekly_dashboard_email(
                to_email=primary_to,
                recipient_name=f"{dept_name} Team",
                dashboard_data=dept_dashboard,
                company_name=resolved_company,
                is_org_wide=False,
                cc_emails=primary_cc,
                department_label=dept_name,
            ):
                emails_sent += 1
                dispatches.append({
                    "scope": f"{dept_name} Department",
                    "to": list(primary_to),
                    "cc": list(primary_cc),
                    "defaulters_count": len(dept_defaulters),
                })

        # In-app notifications for immediate managers & defaulters
        if in_app_enabled:
            if "manager" in allowed_roles:
                def_names = ", ".join(d["name"] for d in dept_defaulters[:5])
                if len(dept_defaulters) > 5:
                    def_names += f" +{len(dept_defaulters) - 5} more"
                for m_code in dept_immediate_mgr_codes:
                    if m_code in notified_managers:
                        continue
                    notified_managers.add(m_code)
                    add_notification(
                        title=f"{dept_name} Missing Hours ({org_week_tag})",
                        message=f"{dept_name} | Total Defaulters: {len(dept_defaulters)}. Defaulters: {def_names}.",
                        employee_code=m_code,
                        n_type="AdminAlert",
                        tenant_id=tenant_id,
                        event_key="weekly_attendance_dashboard",
                    )
                    in_app_sent += 1

            if "employee" in allowed_roles:
                for d in dept_defaulters:
                    emp_code = d.get("code")
                    if not emp_code:
                        continue
                    dates_str = ", ".join(d.get("missing_dates") or [])
                    add_notification(
                        title=f"Action Required: Missing Working Hours ({org_week_tag})",
                        message=f"Your working hours were not updated in Employee Central ({d.get('missing_days', 0)} day(s): {dates_str}). Please update immediately.",
                        employee_code=emp_code,
                        n_type="Alert",
                        tenant_id=tenant_id,
                        event_key="weekly_attendance_dashboard",
                    )
                    in_app_sent += 1

    # 3. Upper-Hierarchy Managers (PM, Senior Manager, AVP, VP, etc.):
    #    Receive ONE subtree rollup email + .xlsx of all defaulters (employees & team leads) under them
    if "manager" in allowed_roles:
        for up_code, subtree_defaulters in upper_manager_defaulters.items():
            # Deduplicate defaulters list in case of diamond/repeat references
            seen_def_codes = set()
            unique_defaulters = []
            for d in subtree_defaulters:
                c = d.get("code")
                if c not in seen_def_codes:
                    seen_def_codes.add(c)
                    unique_defaulters.append(d)

            up_email = _resolve_email(up_code)
            up_name = _resolve_name(up_code)
            if email_enabled and up_email and up_email not in org_admin_emails:
                subtree_codes = {d.get("code") for d in unique_defaulters if d.get("code")}
                for e in all_emps:
                    ec = e.get("employee_code")
                    if ec and up_code in _collect_upper_manager_codes(ec, by_code, by_name):
                        subtree_codes.add(ec)
                    elif ec and _resolve_immediate_manager_code(ec, by_code, by_name) == up_code:
                        subtree_codes.add(ec)
                rollup_dashboard = {
                    "rows": org_dashboard.get("rows") or [],
                    "latest_week": org_latest,
                    "defaulters": unique_defaulters,
                    "pending_ops": _filter_pending_ops(org_dashboard.get("pending_ops") or {}, subtree_codes),
                }
                if send_weekly_dashboard_email(
                    to_email=up_email,
                    recipient_name=up_name,
                    dashboard_data=rollup_dashboard,
                    company_name=resolved_company,
                    is_org_wide=False,
                ):
                    emails_sent += 1
                    emailed_managers.add(up_email)
                    dispatches.append({
                        "scope": f"Rollup ({up_name})",
                        "to": [up_email],
                        "cc": [],
                        "defaulters_count": len(unique_defaulters),
                    })

            if in_app_enabled and up_code not in notified_managers:
                notified_managers.add(up_code)
                def_names = ", ".join(d["name"] for d in unique_defaulters[:5])
                if len(unique_defaulters) > 5:
                    def_names += f" +{len(unique_defaulters) - 5} more"
                add_notification(
                    title=f"Hierarchy Missing Hours Rollup ({org_week_tag})",
                    message=f"Total Defaulters under you: {len(unique_defaulters)}. Defaulters: {def_names}.",
                    employee_code=up_code,
                    n_type="AdminAlert",
                    tenant_id=tenant_id,
                    event_key="weekly_attendance_dashboard",
                )
                in_app_sent += 1

    # 4. Managers with 0 Defaulters but Pending Leave / Attendance Correction Approvals
    if "manager" in allowed_roles:
        org_pending_ops = org_dashboard.get("pending_ops") or {}
        pending_emp_codes = set()
        for p_key in ("leave_requests", "attendance_corrections"):
            for it in (org_pending_ops.get(p_key) or {}).get("items", []):
                if it.get("employee_code"):
                    pending_emp_codes.add(it["employee_code"])

        pending_only_mgr_codes = []
        for p_emp in pending_emp_codes:
            imm_code = _resolve_immediate_manager_code(p_emp, by_code, by_name)
            if imm_code and imm_code not in pending_only_mgr_codes:
                pending_only_mgr_codes.append(imm_code)
            for up_code in _collect_upper_manager_codes(p_emp, by_code, by_name):
                if up_code not in pending_only_mgr_codes:
                    pending_only_mgr_codes.append(up_code)

        for m_code in pending_only_mgr_codes:
            m_email = _resolve_email(m_code)
            m_name = _resolve_name(m_code)

            # Build subtree employee codes for this manager
            subtree_codes = set()
            for e in all_emps:
                ec = e.get("employee_code")
                if not ec:
                    continue
                if _resolve_immediate_manager_code(ec, by_code, by_name) == m_code or m_code in _collect_upper_manager_codes(ec, by_code, by_name):
                    subtree_codes.add(ec)

            mgr_pending_ops = _filter_pending_ops(org_pending_ops, subtree_codes)
            leave_cnt = (mgr_pending_ops.get("leave_requests") or {}).get("count", 0)
            corr_cnt = (mgr_pending_ops.get("attendance_corrections") or {}).get("count", 0)
            if leave_cnt == 0 and corr_cnt == 0:
                continue

            if email_enabled and m_email and m_email not in emailed_managers and m_email not in emailed_defaulters:
                mgr_dashboard = {
                    "rows": org_dashboard.get("rows") or [],
                    "latest_week": org_latest,
                    "defaulters": [],
                    "pending_ops": mgr_pending_ops,
                }
                if send_weekly_dashboard_email(
                    to_email=m_email,
                    recipient_name=m_name,
                    dashboard_data=mgr_dashboard,
                    company_name=resolved_company,
                    is_org_wide=False,
                ):
                    emails_sent += 1
                    dispatches.append({
                        "scope": f"Pending Approvals ({m_name})",
                        "to": [m_email],
                        "cc": [],
                        "defaulters_count": 0,
                    })
                emailed_managers.add(m_email)

            if in_app_enabled and m_code not in notified_managers:
                notified_managers.add(m_code)
                add_notification(
                    title=f"Pending Approvals ({org_week_tag})",
                    message=f"0 defaulters in your team, but you have {leave_cnt} pending leave(s) and {corr_cnt} pending correction(s) to review.",
                    employee_code=m_code,
                    n_type="AdminAlert",
                    tenant_id=tenant_id,
                    event_key="weekly_attendance_dashboard",
                )
                in_app_sent += 1

    return {"emails_sent": emails_sent, "in_app_sent": in_app_sent, "skipped": False, "dispatches": dispatches}


def run_weekly_attendance_dashboard(now: datetime = None):
    """
    Scheduled per-minute IST checker: for each active tenant whose
    `weekly_attendance_dashboard` setting is `schedule_mode == 'auto'` and matches
    the configured `schedule_day` and `schedule_time` (HH:MM IST), dispatch once per ISO week.
    Tenants set to 'manual' are skipped and only run via the manual trigger endpoint.
    """
    from zoneinfo import ZoneInfo

    ist_now = now or datetime.now(ZoneInfo("Asia/Kolkata"))
    day_codes = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    curr_day = day_codes[ist_now.weekday()]
    curr_hhmm = ist_now.strftime("%H:%M")
    iso_year, iso_week, _ = ist_now.isocalendar()

    for tenant_id, company_name in get_active_tenants():
        try:
            cfg = get_tenant_notification_setting(tenant_id, "weekly_attendance_dashboard")
            if cfg.get("schedule_mode", "auto") != "auto":
                continue
            if cfg.get("schedule_day", "mon") != curr_day:
                continue
            target_time = cfg.get("schedule_time", "09:00")
            if curr_hhmm != target_time:
                continue

            # Per-tenant idempotency check for (tenant_id, iso_year, iso_week)
            conn = get_db_connection()
            already_sent = False
            try:
                cur = conn.cursor()
                cur.execute(
                    "SELECT id FROM public.weekly_report_log WHERE tenant_id = %s AND year = %s AND iso_week = %s",
                    (tenant_id, iso_year, iso_week),
                )
                if cur.fetchone():
                    already_sent = True
                else:
                    cur.execute(
                        "INSERT INTO public.weekly_report_log (tenant_id, year, iso_week) VALUES (%s, %s, %s)",
                        (tenant_id, iso_year, iso_week),
                    )
                    conn.commit()
            finally:
                conn.close()

            if already_sent:
                continue

            send_weekly_dashboard_for_tenant(tenant_id=tenant_id, company_name=company_name, reference_date=ist_now)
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


def _parse_doj_date(doj_str: str):
    """Parse common DOJ string formats into a date object, or return None."""
    raw = (doj_str or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw[:10], fmt).date()
        except ValueError:
            continue
    return None


def send_profile_completion_reminders_for_tenant(
    tenant_id: str,
    company_name: str = None,
    now: datetime = None,
) -> dict:
    """
    Send incomplete profile reminders for a tenant:
    - New employees (0 <= days_since_doj <= 5): sent DAILY.
    - Existing employees (days_since_doj > 5 or no DOJ): sent WEEKLY on Fridays.
    """
    from zoneinfo import ZoneInfo
    from backend.modules.deploy.repositories.employee_repo import EmployeeRepository

    ist_now = now or datetime.now(ZoneInfo("Asia/Kolkata"))
    today_date = ist_now.date()
    is_friday = ist_now.weekday() == 4

    cfg = get_tenant_notification_setting(tenant_id, "profile_completion_reminder")
    email_enabled = bool(cfg.get("email_enabled", True))
    in_app_enabled = bool(cfg.get("in_app_enabled", True))
    if not email_enabled and not in_app_enabled:
        return {"emails_sent": 0, "in_app_sent": 0, "skipped": True}

    emp_repo = EmployeeRepository()
    att_repo = AttendanceRepository()
    resolved_company = company_name or att_repo.get_company_name(tenant_id)
    incomplete_emps = emp_repo.get_incomplete_profile_employees(tenant_id)

    emails_sent = 0
    in_app_sent = 0

    for emp in incomplete_emps:
        emp_code = emp.get("employee_code")
        emp_email = (emp.get("email") or "").strip()
        emp_name = emp.get("name") or emp_code
        missing_fields = emp.get("missing_fields") or []
        if not emp_code or not missing_fields:
            continue

        doj_date = _parse_doj_date(emp.get("doj") or "")
        days_since_doj = (today_date - doj_date).days if doj_date else None

        if days_since_doj is not None and days_since_doj < 0:
            continue  # Future joiner — hasn't joined yet

        if days_since_doj is not None and 0 <= days_since_doj <= 5:
            cadence = "daily_new"
        else:
            if not is_friday:
                continue  # Existing employees only get reminded on Fridays
            cadence = "weekly_friday"

        # Daily idempotency check per (tenant_id, employee_code, reminder_date)
        conn = get_db_connection()
        already_sent = False
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT id FROM public.profile_completion_reminder_log WHERE tenant_id = %s AND employee_code = %s AND reminder_date = %s",
                (tenant_id, emp_code, today_date),
            )
            if cur.fetchone():
                already_sent = True
            else:
                cur.execute(
                    """
                    INSERT INTO public.profile_completion_reminder_log (tenant_id, employee_code, reminder_date, cadence)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (tenant_id, emp_code, today_date, cadence),
                )
                conn.commit()
        finally:
            conn.close()

        if already_sent:
            continue

        if email_enabled and emp_email:
            if send_profile_completion_reminder_email(
                to_email=emp_email,
                employee_name=emp_name,
                missing_fields=missing_fields,
                company_name=resolved_company,
                cadence=cadence,
                days_since_doj=days_since_doj,
            ):
                emails_sent += 1

        if in_app_enabled:
            fields_preview = ", ".join(missing_fields[:4])
            if len(missing_fields) > 4:
                fields_preview += f" +{len(missing_fields) - 4} more"
            add_notification(
                title="Complete Your Profile Details",
                message=f"Your profile is incomplete ({len(missing_fields)} missing: {fields_preview}). Please update it in Employee Central.",
                employee_code=emp_code,
                n_type="Alert",
                tenant_id=tenant_id,
                event_key="profile_completion_reminder",
            )
            in_app_sent += 1

    return {"emails_sent": emails_sent, "in_app_sent": in_app_sent, "skipped": False}


def run_profile_completion_reminders(now: datetime = None):
    """Daily 10:00 AM IST job: remind new hires (<=5 days from DOJ) daily, and existing employees on Fridays."""
    for tenant_id, company_name in get_active_tenants():
        try:
            send_profile_completion_reminders_for_tenant(
                tenant_id=tenant_id,
                company_name=company_name,
                now=now,
            )
        except Exception as e:
            print(f"Error running profile completion reminders for tenant {tenant_id}: {e}")
