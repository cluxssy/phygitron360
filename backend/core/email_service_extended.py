"""
Phygitron 360 — Extended HR & Operational Email Service
=========================================================
SMTP email suite for Talent Vault, Onboarding, Attendance, and Workforce exit management.
Supports automatic PDF attachment delivery and falls back to structured logging when offline.
All layouts adhere strictly to the Phygitron 360 White-Label Email Design standard.
"""

import smtplib
import logging
import os
from pathlib import Path
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
from typing import Optional

logger = logging.getLogger(__name__)

try:
    from dotenv import load_dotenv
    env_path = Path(__file__).parent.parent / '.env'
    load_dotenv(env_path)
    root_env_path = Path(__file__).parent.parent.parent / '.env'
    load_dotenv(root_env_path)
except ImportError:
    pass

try:
    from common.services.email_template_builder import (
        build_white_label_html, build_white_label_text, build_cta_button_html,
        build_info_box_html, build_key_value_table_html
    )
except ImportError:
    import sys
    sys.path.append(os.path.join(os.path.dirname(__file__), '..'))
    from common.services.email_template_builder import (
        build_white_label_html, build_white_label_text, build_cta_button_html,
        build_info_box_html, build_key_value_table_html
    )

# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------

def _get_smtp_config():
    host = os.getenv("SMTP_HOST") or os.getenv("SMTP_SERVER") or "smtp.gmail.com"
    port = int(os.getenv("SMTP_PORT", 587))
    user = os.getenv("SMTP_USER") or os.getenv("SMTP_USERNAME") or os.getenv("SENDER_EMAIL") or os.getenv("SMTP_SENDER") or ""
    password = os.getenv("SMTP_PASS") or os.getenv("SMTP_PASSWORD") or os.getenv("SENDER_PASSWORD") or ""
    return host, port, user, password


def _send_via_smtp(msg: MIMEMultipart) -> bool:
    host, port, user, password = _get_smtp_config()
    if not user or not password:
        return False
    try:
        with smtplib.SMTP(host, port) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)
        return True
    except Exception as exc:
        logger.error(f"SMTP dispatch failed: {exc}")
        return False


SENT_MOCK_EMAILS = []

def _mock_log(to_email: str, subject: str, plain_body: str):
    logger.warning("[EMAIL MOCK] SMTP offline or unconfigured — logging email instead.")
    print(f"\n--- 📧 MOCK EMAIL DISPATCH [Extended Service] ---")
    print(f"To:      {to_email}")
    print(f"Subject: {subject}")
    print(f"Body:\n{plain_body}")
    print(f"---------------------------------------------------\n")
    SENT_MOCK_EMAILS.append({"to": to_email, "subject": subject, "body": plain_body})


# ---------------------------------------------------------------------------
# Talent Acquisition & Candidate Emails
# ---------------------------------------------------------------------------

def send_invite_email(
    to_email: str,
    candidate_name: str,
    role_name: str,
    company_name: str,
    temp_password: str,
    deadline: Optional[str] = None,
    portal_link: Optional[str] = None,
    custom_subject: Optional[str] = None,
    custom_body: Optional[str] = None,
) -> bool:
    """Candidate Invitation Email (Template Library #2)"""
    subject = custom_subject if custom_subject else f"Invitation to Apply — {role_name} at {company_name}"
    link = portal_link or os.getenv("APP_BASE_URL", "https://app.phygitron.com")
    deadline_line = deadline if deadline else "Please submit at your earliest convenience"

    if custom_body:
        body_html = f"<div style='font-size: 15px; color: #334155; margin-bottom: 24px;'>{custom_body.replace(chr(10), '<br/>')}</div>"
        body_text = custom_body
    else:
        body_html = f"""
        <p style="font-size: 15px; color: #334155; margin: 0 0 16px 0;">Hello <strong>{candidate_name}</strong>,</p>
        <p style="font-size: 15px; color: #334155; margin: 0 0 20px 0;">Thank you for your interest in career opportunities with <strong>{company_name}</strong>. You have been officially invited to submit your candidate application for the position of <strong>{role_name}</strong>.</p>
        """
        body_html += build_key_value_table_html([
            ("Role / Position", role_name),
            ("Application Deadline", deadline_line),
            ("Portal Username", to_email),
            ("Temporary Password", f"<code style='color: #7000FF; font-weight: bold; font-size: 16px; background: #F1F5F9; padding: 4px 8px; border-radius: 4px;'>{temp_password}</code>")
        ])
        body_html += build_cta_button_html(link, "Access Candidate Portal &rarr;")
        body_html += build_info_box_html("We look forward to reviewing your profile and credentials. Should you have any questions or require support during your application submission, please reach out to our Talent Acquisition Team.")
        
        body_text = f"Hello {candidate_name},\n\nYou have been invited to apply for the position of {role_name} at {company_name}.\n\nDeadline: {deadline_line}\nUsername: {to_email}\nTemporary Password: {temp_password}\n\nPortal Link: {link}\n\nWe look forward to reviewing your application."

    html_content = build_white_label_html("Invitation to Apply", f"You have been invited to apply for {role_name}!", body_html, f"{company_name} Talent Acquisition Team", link)
    text_content = build_white_label_text("Invitation to Apply", f"Invitation to apply for {role_name}", body_text, f"{company_name} Talent Acquisition Team", link)

    host, _, user, _ = _get_smtp_config()
    if not all([host, user]):
        _mock_log(to_email, subject, text_content)
        return True

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = user
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(text_content, "plain"))
        msg.attach(MIMEText(html_content, "html"))
        if not _send_via_smtp(msg):
            _mock_log(to_email, subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_invite_email failed for {to_email}: {exc}")
        return False


def send_offer_letter_email(
    to_email: str,
    candidate_name: str,
    company_name: str,
    role_title: str,
    department: Optional[str] = "General",
    salary: Optional[str] = "As agreed",
    location: Optional[str] = "Headquarters / Remote",
    joining_date: Optional[str] = "To be advised",
    attachment_bytes: Optional[bytes] = None,
) -> bool:
    """Offer Letter Email (Template Library #5) with optional PDF attachment support"""
    subject = f"Offer Letter — {role_title} at {company_name}"

    body_html = f"""
    <p style="font-size: 15px; color: #334155; margin: 0 0 16px 0;">Dear <strong>{candidate_name}</strong>,</p>
    <p style="font-size: 15px; color: #334155; margin: 0 0 20px 0;">Congratulations! We are thrilled to extend an official offer of employment for the position of <strong>{role_title}</strong> at <strong>{company_name}</strong>.</p>
    """
    body_html += build_key_value_table_html([
        ("Position / Role", role_title),
        ("Department", department or "N/A"),
        ("Work Location", location or "N/A"),
        ("Expected Joining Date", joining_date or "To be confirmed"),
        ("Compensation", salary or "As discussed")
    ])
    body_html += build_info_box_html("<strong>Next Step:</strong> Please find your comprehensive formal Offer Letter attached to this email for your detailed review. We request you to review, sign, and return the document at your earliest convenience. We look forward to welcoming you to the team!", border_color="#10B981")

    html_content = build_white_label_html("Employment Offer", "Congratulations on your Offer!", body_html, f"{company_name} HR & Operations Team")
    body_text = f"Dear {candidate_name},\n\nCongratulations! We are pleased to extend an offer for the position of {role_title} at {company_name}.\n\nJoining Date: {joining_date}\nLocation: {location}\n\nPlease review the attached offer letter and respond at your earliest convenience."
    text_content = build_white_label_text("Employment Offer", "Congratulations on your Offer!", body_text, f"{company_name} HR & Operations Team")

    host, _, user, _ = _get_smtp_config()
    if not all([host, user]):
        _mock_log(to_email, subject, text_content)
        return True

    try:
        msg = MIMEMultipart("mixed")
        msg["From"] = user
        msg["To"] = to_email
        msg["Subject"] = subject

        alt = MIMEMultipart("alternative")
        alt.attach(MIMEText(text_content, "plain"))
        alt.attach(MIMEText(html_content, "html"))
        msg.attach(alt)

        if attachment_bytes:
            part = MIMEBase("application", "pdf")
            part.set_payload(attachment_bytes)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", 'attachment; filename="Offer_Letter.pdf"')
            msg.attach(part)

        if not _send_via_smtp(msg):
            _mock_log(to_email, subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_offer_letter_email failed: {exc}")
        return False


def send_assessment_notification_email(
    to_email: str,
    candidate_name: str,
    assessment_title: str,
    company_name: str = "Phygitron 360",
    deadline: Optional[str] = "Within 48 hours",
    duration_mins: Optional[int] = 60,
    question_count: Optional[int] = None,
    pass_score: Optional[float] = None,
    assessment_link: Optional[str] = None
) -> bool:
    """Universal Assessment Assigned Email for candidates and employees (Template Library #6)"""
    safe_company = (company_name or "").strip() or os.getenv("COMPANY_NAME") or "Phygitron 360"
    safe_title = (assessment_title or "Assessment").strip()
    subject = f"Assessment Invitation — {safe_title} | {safe_company}"
    
    env_base = os.getenv("APP_BASE_URL", "https://app.phygitron.com").rstrip("/")
    link = assessment_link or f"{env_base}/verify"

    # Clean display name
    clean_name = (candidate_name or "").strip()
    if clean_name:
        clean_name = clean_name.title()
    else:
        clean_name = to_email.split("@")[0].replace(".", " ").replace("_", " ").title() if to_email else "Team Member"

    # Format deadline
    deadline_str = deadline.strip() if deadline and str(deadline).strip() else "Within 48 hours"

    body_html = f"""
    <p style="font-size: 15px; color: #334155; margin: 0 0 16px 0;">Hello <strong>{clean_name}</strong>,</p>
    <p style="font-size: 15px; color: #334155; margin: 0 0 20px 0;">You have been invited to complete an assessment on <strong>{safe_company} Assessment Central</strong>.</p>
    <p style="font-size: 15px; color: #334155; margin: 0 0 24px 0;">Please review the assessment parameters below and access your portal to get started:</p>
    """

    duration_label = f"{duration_mins} Minutes" if (duration_mins and int(duration_mins) > 0) else "Untimed"
    details = [
        ("Assessment", safe_title),
        ("Time Limit", duration_label),
    ]
    if question_count and int(question_count) > 0:
        details.append(("Total Questions", f"{question_count} Questions"))
    if pass_score is not None and float(pass_score) > 0:
        details.append(("Qualifying Score", f"{pass_score}%"))
    details.append(("Completion Deadline", deadline_str))

    body_html += build_key_value_table_html(details)
    body_html += build_cta_button_html(link, "Start Assessment &rarr;")
    body_html += build_info_box_html("<strong>Important Note:</strong> Please ensure you have a stable internet connection and an uninterrupted environment before commencing. We recommend starting well in advance of the deadline.", border_color="#7000FF")

    html_content = build_white_label_html(
        title="Assessment Assigned",
        headline="You Have Been Assigned an Assessment",
        body_html=body_html,
        company_name=f"{safe_company} Assessment Team",
        fallback_url=link
    )

    questions_line = f"\n- Total Questions: {question_count}" if question_count else ""
    pass_score_line = f"\n- Qualifying Score: {pass_score}%" if (pass_score is not None and float(pass_score) > 0) else ""
    body_text = f"""Hello {clean_name},

You have been invited to complete an assessment on {safe_company} Assessment Central.

Assessment Details:
- Assessment: {safe_title}
- Time Limit: {duration_label}{questions_line}{pass_score_line}
- Completion Deadline: {deadline_str}

Please access your portal to get started: {link}

We recommend starting well in advance of the deadline in an uninterrupted environment.

We wish you the very best!"""

    text_content = build_white_label_text(
        title="Assessment Assigned",
        headline="You Have Been Assigned an Assessment",
        body_text=body_text,
        company_name=f"{safe_company} Assessment Team",
        fallback_url=link
    )

    host, port, user, password = _get_smtp_config()
    if not user or not password:
        _mock_log(to_email, subject, text_content)
        return True

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = f"{safe_company} Assessment Central <{user}>"
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(text_content, "plain"))
        msg.attach(MIMEText(html_content, "html"))
        if not _send_via_smtp(msg):
            _mock_log(to_email, subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_assessment_notification failed: {exc}")
        return False


# ---------------------------------------------------------------------------
# Employee & Internal Opportunities
# ---------------------------------------------------------------------------

def send_internal_opportunity_email(
    to_email: str,
    employee_name: str,
    job_title: str,
    department: str,
    application_deadline: str,
    company_name: str = "Phygitron 360",
    portal_link: Optional[str] = None
) -> bool:
    """[NEW] Internal Employee Application Invitation (Template Library #3)"""
    subject = f"Internal Opportunity — {job_title} ({department})"
    link = portal_link or os.getenv("APP_BASE_URL", "https://app.phygitron.com/internal-jobs")

    body_html = f"""
    <p style="font-size: 15px; color: #334155; margin: 0 0 16px 0;">Hello <strong>{employee_name}</strong>,</p>
    <p style="font-size: 15px; color: #334155; margin: 0 0 20px 0;">As part of our commitment to professional growth and internal career advancement at <strong>{company_name}</strong>, we are pleased to announce an exciting internal mobility opportunity:</p>
    """
    body_html += build_key_value_table_html([
        ("Position / Role", job_title),
        ("Department", department),
        ("Application Deadline", application_deadline)
    ])
    body_html += build_cta_button_html(link, "View Internal Opening &rarr;")
    body_html += build_info_box_html("If your qualifications match this profile and you are ready for your next career challenge, we invite you to securely submit your internal expression of interest via the Employee Central Portal. Best of luck!")

    html_content = build_white_label_html("Internal Opportunity", f"New Internal Role: {job_title}", body_html, f"{company_name} HR Team", link)
    body_text = f"Hello {employee_name},\n\nAn exciting internal opportunity is available within the organization.\nPosition: {job_title}\nDepartment: {department}\nDeadline: {application_deadline}\n\nApply via your portal: {link}"
    text_content = build_white_label_text("Internal Opportunity", f"New Internal Role: {job_title}", body_text, f"{company_name} HR Team", link)

    host, _, user, _ = _get_smtp_config()
    if not all([host, user]):
        _mock_log(to_email, subject, text_content)
        return True

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = user
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(text_content, "plain"))
        msg.attach(MIMEText(html_content, "html"))
        if not _send_via_smtp(msg):
            _mock_log(to_email, subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_internal_opportunity_email failed: {exc}")
        return False


def send_generic_notification_email(
    to_email: str,
    candidate_name: str,
    notification_subject: str,
    notification_message: str,
    company_name: str = "Phygitron 360",
    action_url: Optional[str] = None,
    action_label: str = "View Dashboard &rarr;"
) -> bool:
    """Generic HR Notification (Template Library #4 — e.g., Course assignment, updates)"""
    link = action_url or os.getenv("APP_BASE_URL", "https://app.phygitron.com/dashboard")
    
    body_html = f"""
    <p style="font-size: 15px; color: #334155; margin: 0 0 16px 0;">Hello <strong>{candidate_name}</strong>,</p>
    <div style="font-size: 15px; color: #334155; line-height: 1.6; margin-bottom: 24px;">
        {notification_message.replace(chr(10), '<br/>')}
    </div>
    """
    body_html += build_cta_button_html(link, action_label)
    body_html += build_info_box_html("Please log in to your employee or learning portal using your credentials to review additional details and complete any assigned objectives.")

    html_content = build_white_label_html("HR Notification", notification_subject, body_html, f"{company_name} HR Operations Team", link)
    body_text = f"Hello {candidate_name},\n\n{notification_message}\n\nAccess your portal here: {link}"
    text_content = build_white_label_text("HR Notification", notification_subject, body_text, f"{company_name} HR Operations Team", link)

    host, _, user, _ = _get_smtp_config()
    if not all([host, user]):
        _mock_log(to_email, notification_subject, text_content)
        return True

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = user
        msg["To"] = to_email
        msg["Subject"] = notification_subject
        msg.attach(MIMEText(text_content, "plain"))
        msg.attach(MIMEText(html_content, "html"))
        if not _send_via_smtp(msg):
            _mock_log(to_email, notification_subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_generic_notification failed: {exc}")
        return False


# ---------------------------------------------------------------------------
# Attendance, Time & Corrections
# ---------------------------------------------------------------------------

def send_clockout_reminder_email(
    to_email: str,
    employee_name: str,
    clockin_time: str,
    date: str,
    company_name: str = "Phygitron 360"
) -> bool:
    """Forgot to Clock Out Reminder (Template Library #13)"""
    subject = f"Attendance Reminder — Action Required for {date}"
    link = os.getenv("APP_BASE_URL", "https://app.phygitron.com/attendance")

    body_html = f"""
    <p style="font-size: 15px; color: #334155; margin: 0 0 16px 0;">Hello <strong>{employee_name}</strong>,</p>
    <p style="font-size: 15px; color: #334155; margin: 0 0 20px 0;">Our automated attendance records indicate that you clocked in on <strong>{date}</strong> at <strong>{clockin_time}</strong>, but we have not recorded a valid clock-out punch for the shift.</p>
    """
    body_html += build_key_value_table_html([
        ("Shift Date", date),
        ("Recorded Clock-In", clockin_time),
        ("Clock-Out Status", "<span style='color: #EF4444; font-weight: 600;'>Missing Punch / Pending</span>")
    ])
    body_html += build_cta_button_html(link, "Update Attendance &rarr;")
    body_html += build_info_box_html("Please log in to your employee Self-Service Portal as soon as possible to review your timesheets and submit a corresponding attendance correction request if required.", border_color="#F97316")

    html_content = build_white_label_html("Attendance Reminder", "Missing Clock-Out Record", body_html, f"{company_name} HR Operations Team", link)
    body_text = f"Hello {employee_name},\n\nOur records indicate that you may have forgotten to clock out on {date} (Clock-in: {clockin_time}).\n\nPlease review and update your attendance record at: {link}"
    text_content = build_white_label_text("Attendance Reminder", "Missing Clock-Out Record", body_text, f"{company_name} HR Operations Team", link)

    host, _, user, _ = _get_smtp_config()
    if not all([host, user]):
        _mock_log(to_email, subject, text_content)
        return True

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = user
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(text_content, "plain"))
        msg.attach(MIMEText(html_content, "html"))
        if not _send_via_smtp(msg):
            _mock_log(to_email, subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_clockout_reminder failed: {exc}")
        return False


def send_attendance_correction_request_email(
    to_email: str,
    manager_name: str,
    employee_name: str,
    date: str,
    reason: str,
    company_name: str = "Phygitron 360",
    portal_link: Optional[str] = None
) -> bool:
    """[NEW] Attendance Correction Approval Request (Template Library #14)"""
    subject = f"Attendance Correction Approval Required — {employee_name}"
    link = portal_link or os.getenv("APP_BASE_URL", "https://app.phygitron.com/approvals")

    body_html = f"""
    <p style="font-size: 15px; color: #334155; margin: 0 0 16px 0;">Hello <strong>{manager_name}</strong>,</p>
    <p style="font-size: 15px; color: #334155; margin: 0 0 20px 0;">A formal attendance correction and punch override request has been submitted by your team member, <strong>{employee_name}</strong>, requiring your managerial review.</p>
    """
    body_html += build_key_value_table_html([
        ("Employee Name", employee_name),
        ("Date of Record", date),
        ("Submitted Reason", f"<em style='color: #475569;'>{reason}</em>"),
        ("Approval Status", "<span style='color: #EAB308; font-weight: 600;'>Pending Manager Approval</span>")
    ])
    body_html += build_cta_button_html(link, "Review Request in Portal &rarr;")
    body_html += build_info_box_html("Please log in to your Manager Self-Service dashboard to verify shift timing logs and authorize or decline this correction request at your earliest convenience.")

    html_content = build_white_label_html("Approval Required", "Attendance Correction Request", body_html, f"{company_name} HR Operations", link)
    body_text = f"Hello {manager_name},\n\nAn attendance correction request has been submitted by {employee_name}.\nDate: {date}\nReason: {reason}\n\nPlease review and approve/reject the request at: {link}"
    text_content = build_white_label_text("Approval Required", "Attendance Correction Request", body_text, f"{company_name} HR Operations", link)

    host, _, user, _ = _get_smtp_config()
    if not all([host, user]):
        _mock_log(to_email, subject, text_content)
        return True

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = user
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(text_content, "plain"))
        msg.attach(MIMEText(html_content, "html"))
        if not _send_via_smtp(msg):
            _mock_log(to_email, subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_attendance_correction_request failed: {exc}")
        return False


def send_bimonthly_report_email(
    to_email: str,
    manager_name: str,
    report_data: list,
    period_label: str,
    company_name: str = "Phygitron 360",
    is_org_wide: bool = False
) -> bool:
    """Attendance Report Email (Template Library #15) with generated Excel (.xlsx) spreadsheet"""
    from backend.common.utils.excel_utils import generate_attendance_excel

    subject_prefix = "Organization Attendance Report" if is_org_wide else "Attendance Report"
    subject = f"{subject_prefix} — {period_label} ({company_name})"
    link = os.getenv("APP_BASE_URL", "https://app.phygitron.com/reports")

    scope_desc = "your entire organization" if is_org_wide else "your organizational department"
    scope_label = "Organization-Wide" if is_org_wide else "Team / Department"
    header_title = f"Organization Attendance Report: {period_label}" if is_org_wide else f"Team Attendance Report: {period_label}"

    body_html = f"""
    <p style="font-size: 15px; color: #334155; margin: 0 0 16px 0;">Hello <strong>{manager_name}</strong>,</p>
    <p style="font-size: 15px; color: #334155; margin: 0 0 20px 0;">Please find attached the formal workforce attendance and exception summary report for {scope_desc} covering the period <strong>{period_label}</strong>.</p>
    """
    body_html += build_key_value_table_html([
        ("Reporting Period", period_label),
        ("Scope", scope_label),
        ("Total Records", str(len(report_data))),
        ("Attachment Format", "Excel Spreadsheet (.xlsx)")
    ])
    body_html += build_cta_button_html(link, "Access Analytics Dashboard &rarr;")
    body_html += build_info_box_html("The accompanying Excel report details present shift hours, unexcused absences, half-days, leaves, and daily breakdown. Please review exceptions requiring attention.", border_color="#3B82F6")

    html_content = build_white_label_html(subject_prefix, header_title, body_html, f"{company_name} HR Operations", link)
    team_or_org = "organization" if is_org_wide else "team"
    body_text = f"Hello {manager_name},\n\nPlease find attached the attendance report spreadsheet for your {team_or_org} for the period {period_label}.\n\nThe attached Excel file contains attendance summaries and exceptions requiring attention."
    text_content = build_white_label_text(subject_prefix, header_title, body_text, f"{company_name} HR Operations", link)

    # Compile Excel workbook bytes
    excel_bytes = generate_attendance_excel(
        report_data=report_data,
        period_label=period_label,
        company_name=company_name,
        is_org_wide=is_org_wide
    )

    host, _, user, _ = _get_smtp_config()
    if not all([host, user]):
        _mock_log(to_email, subject, text_content)
        return True

    try:
        msg = MIMEMultipart("mixed")
        msg["From"] = user
        msg["To"] = to_email
        msg["Subject"] = subject

        alt = MIMEMultipart("alternative")
        alt.attach(MIMEText(text_content, "plain"))
        alt.attach(MIMEText(html_content, "html"))
        msg.attach(alt)

        part = MIMEBase("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        part.set_payload(excel_bytes)
        encoders.encode_base64(part)
        filename_prefix = "Organization_Attendance_Report" if is_org_wide else "Attendance_Report"
        part.add_header("Content-Disposition", f'attachment; filename="{filename_prefix}_{period_label.replace(" ", "_")}.xlsx"')
        msg.attach(part)

        if not _send_via_smtp(msg):
            _mock_log(to_email, subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_bimonthly_report failed: {exc}")
        return False


# ---------------------------------------------------------------------------
# Exit Management & Offboarding
# ---------------------------------------------------------------------------

def send_relieving_letter_email(
    to_email: str,
    employee_name: str,
    company_name: str = "Phygitron 360",
    last_working_day: Optional[str] = "Recorded date",
    designation: Optional[str] = "Team Member",
    attachment_bytes: Optional[bytes] = None,
    attachment_filename: str = "Relieving_Letter_and_Exit_Documents.pdf"
) -> bool:
    """[NEW] Relieving Letter & Exit Documents Email (Template Library #16) with PDF attachment"""
    subject = f"Relieving Letter and Exit Documents — {company_name}"
    portal_link = os.getenv("APP_BASE_URL", "https://app.phygitron.com")

    body_html = f"""
    <p style="font-size: 15px; color: #334155; margin: 0 0 16px 0;">Dear <strong>{employee_name}</strong>,</p>
    <p style="font-size: 15px; color: #334155; margin: 0 0 20px 0;">Thank you sincerely for your dedicated contributions during your employment tenure with <strong>{company_name}</strong>.</p>
    """
    body_html += build_key_value_table_html([
        ("Employee Name", employee_name),
        ("Last Designation", designation),
        ("Last Working Day", last_working_day),
        ("Enclosed Documents", "Formal Relieving Letter & Exit Pack")
    ])
    body_html += build_info_box_html("<strong>Enclosures Attached:</strong> Please find attached your official Relieving Letter and associated clearance exit documents for your professional archives.<br><br>We wish you continued growth, fulfillment, and success in all your future endeavors!", border_color="#7000FF")
    body_html += f"""
    <p style="font-size: 15px; color: #334155; margin: 20px 0 0 0;">Should you have any subsequent inquiries or require additional support regarding your post-employment benefits, tax certificates, or exit formalities, please feel free to reach out directly to the HR Operations team.</p>
    """

    html_content = build_white_label_html("Exit Formalities & Relieving Letter", "Thank you for your contributions", body_html, f"{company_name} HR & People Team")
    body_text = f"Dear {employee_name},\n\nThank you for your contributions to {company_name}.\n\nPlease find attached your relieving letter and associated exit documents for your records. We wish you continued success in your future endeavors.\n\nShould you have any questions regarding your exit formalities, please feel free to reach out to the HR team."
    text_content = build_white_label_text("Exit Formalities & Relieving Letter", "Thank you for your contributions", body_text, f"{company_name} HR & People Team")

    host, _, user, _ = _get_smtp_config()
    if not all([host, user]):
        _mock_log(to_email, subject, text_content)
        return True

    try:
        msg = MIMEMultipart("mixed")
        msg["From"] = user
        msg["To"] = to_email
        msg["Subject"] = subject

        alt = MIMEMultipart("alternative")
        alt.attach(MIMEText(text_content, "plain"))
        alt.attach(MIMEText(html_content, "html"))
        msg.attach(alt)

        if attachment_bytes:
            part = MIMEBase("application", "pdf")
            part.set_payload(attachment_bytes)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", f'attachment; filename="{attachment_filename}"')
            msg.attach(part)

        if not _send_via_smtp(msg):
            _mock_log(to_email, subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_relieving_letter_email failed: {exc}")
        return False


# ---------------------------------------------------------------------------
# Weekly Tuesday Attendance Dashboard & Defaulters
# ---------------------------------------------------------------------------

def send_weekly_dashboard_email(
    to_email,
    recipient_name: str,
    dashboard_data: dict,
    company_name: str = "Phygitron 360",
    is_org_wide: bool = False,
    cc_emails: Optional[list] = None,
    department_label: Optional[str] = None,
) -> bool:
    """
    Weekly Missing Hours Report (Published Every Monday)
    Crisp email body with Total Defaulters count on top and the Pending Updates table,
    plus the detailed Excel dashboard (.xlsx) with charts attached.
    Supports a single `to_email` string or a list of `to_email` recipients, plus optional `cc_emails`.
    """
    from datetime import datetime as _dt

    to_list = [e.strip().lower() for e in (to_email if isinstance(to_email, (list, tuple)) else [to_email]) if e and str(e).strip()]
    cc_list = [e.strip().lower() for e in (cc_emails or []) if e and str(e).strip() and e.strip().lower() not in to_list]
    if not to_list:
        return False
    to_header = ", ".join(to_list)
    cc_header = ", ".join(cc_list)

    rows = dashboard_data.get("rows") or []
    latest_week = dashboard_data.get("latest_week") or (rows[-1] if rows else {})
    defaulters = dashboard_data.get("defaulters") or []

    week_label = latest_week.get("week_label", "Current Week")
    quarter = latest_week.get("quarter", "")
    end_date_raw = latest_week.get("end_date") or ""
    try:
        week_ending_str = _dt.strptime(end_date_raw, "%Y-%m-%d").strftime("%d %B %Y") if end_date_raw else week_label
    except Exception:
        week_ending_str = end_date_raw or week_label

    total_defaulters = len(defaulters)
    scope_label = "Organization-Wide" if is_org_wide else (f"{department_label} Department" if department_label else "Team / Department")

    dept_suffix = f" [{department_label}]" if department_label and not is_org_wide else ""
    subject = f"Weekly Missing Hours Report | Week Ending {week_ending_str}{dept_suffix} — {company_name}"
    link = os.getenv("APP_BASE_URL", "https://app.phygitron.com/deploy")

    pending_ops = dashboard_data.get("pending_ops") or {}
    edit_items = (pending_ops.get("edit_requests") or {}).get("items") or []
    leave_items = (pending_ops.get("leave_requests") or {}).get("items") or []
    corr_items = (pending_ops.get("attendance_corrections") or {}).get("items") or []

    edit_count = (pending_ops.get("edit_requests") or {}).get("count", len(edit_items))
    leave_count = (pending_ops.get("leave_requests") or {}).get("count", len(leave_items))
    corr_count = (pending_ops.get("attendance_corrections") or {}).get("count", len(corr_items))

    # Top 4-Card Executive KPI Strip
    def_color = "#DC2626" if total_defaulters > 0 else "#059669"
    edit_color = "#7C3AED" if edit_count > 0 else "#059669"
    leave_color = "#D97706" if leave_count > 0 else "#059669"
    corr_color = "#0891B2" if corr_count > 0 else "#059669"

    top_count_html = f"""
    <p style="font-size: 12px; font-weight: 700; color: #64748B; text-transform: uppercase; letter-spacing: 0.05em; margin: 0 0 8px 0;">
        {scope_label} &bull; Week Ending {week_ending_str}
    </p>
    <table style="width: 100%; border-collapse: separate; border-spacing: 8px 0; margin: 0 -8px 20px -8px;">
        <tr>
            <td style="width: 25%; background: #FEF2F2; border: 1px solid #FECACA; border-radius: 8px; padding: 12px; text-align: center;">
                <div style="font-size: 22px; font-weight: 800; color: {def_color};">{total_defaulters}</div>
                <div style="font-size: 11px; font-weight: 700; color: #475569; text-transform: uppercase; margin-top: 2px;">Total Defaulters</div>
            </td>
            <td style="width: 25%; background: #F5F3FF; border: 1px solid #DDD6FE; border-radius: 8px; padding: 12px; text-align: center;">
                <div style="font-size: 22px; font-weight: 800; color: {edit_color};">{edit_count}</div>
                <div style="font-size: 11px; font-weight: 700; color: #475569; text-transform: uppercase; margin-top: 2px;">Pending Edits</div>
            </td>
            <td style="width: 25%; background: #FFFBEB; border: 1px solid #FDE68A; border-radius: 8px; padding: 12px; text-align: center;">
                <div style="font-size: 22px; font-weight: 800; color: {leave_color};">{leave_count}</div>
                <div style="font-size: 11px; font-weight: 700; color: #475569; text-transform: uppercase; margin-top: 2px;">Pending Leaves</div>
            </td>
            <td style="width: 25%; background: #ECFEFF; border: 1px solid #A5F3FC; border-radius: 8px; padding: 12px; text-align: center;">
                <div style="font-size: 22px; font-weight: 800; color: {corr_color};">{corr_count}</div>
                <div style="font-size: 11px; font-weight: 700; color: #475569; text-transform: uppercase; margin-top: 2px;">Pending Corrections</div>
            </td>
        </tr>
    </table>
    """

    # 1. Crisp Pending Updates Table (S. No. | Employee Name | Team | Missing Hours)
    if defaulters:
        def_rows_html = ""
        for idx, d in enumerate(defaulters, 1):
            row_bg = "#F8FAFC" if idx % 2 == 0 else "#FFFFFF"
            team_str = d.get("team") or "—"
            missing_days = d.get("missing_days", 0)
            status_text = f"Not Submitted ({missing_days}d)" if missing_days else "Not Submitted"
            def_rows_html += f"""
            <tr style="background: {row_bg};">
                <td style="padding: 8px 12px; border: 1px solid #BAE6FD; font-size: 13px; color: #1E293B; text-align: center;">{idx}</td>
                <td style="padding: 8px 12px; border: 1px solid #BAE6FD; font-size: 13px; color: #0F172A; font-weight: 600;">{d.get('name')}</td>
                <td style="padding: 8px 12px; border: 1px solid #BAE6FD; font-size: 13px; color: #334155;">{team_str}</td>
                <td style="padding: 8px 12px; border: 1px solid #BAE6FD; font-size: 13px; color: #B91C1C; font-weight: 600;">{status_text}</td>
            </tr>
            """
        table_html = f"""
        <p style="font-size: 14px; font-weight: 700; color: #1E293B; margin: 14px 0 8px 0;">
            1. Missing Working Hours &ndash; Week Ending {week_ending_str}
        </p>
        <table style="width: 100%; border-collapse: collapse; margin-bottom: 18px;">
            <thead>
                <tr style="background: #0891B2; color: #FFFFFF;">
                    <th style="padding: 9px 12px; border: 1px solid #0891B2; font-size: 12px; text-align: center; width: 64px;">S. No.</th>
                    <th style="padding: 9px 12px; border: 1px solid #0891B2; font-size: 12px; text-align: left;">Employee Name</th>
                    <th style="padding: 9px 12px; border: 1px solid #0891B2; font-size: 12px; text-align: left;">Team</th>
                    <th style="padding: 9px 12px; border: 1px solid #0891B2; font-size: 12px; text-align: left;">Missing Hours</th>
                </tr>
            </thead>
            <tbody>
                {def_rows_html}
            </tbody>
        </table>
        """
    else:
        table_html = build_info_box_html(
            f"<strong>Zero Defaulters:</strong> All employees logged their working hours or had approved leave/holidays for the week ending {week_ending_str}.",
            border_color="#10B981",
        )

    # 2. Pending Profile Edit Requests
    edit_html = ""
    if edit_items:
        edit_rows_html = ""
        for idx, it in enumerate(edit_items, 1):
            row_bg = "#FAF5FF" if idx % 2 == 0 else "#FFFFFF"
            edit_rows_html += f"""
            <tr style="background: {row_bg};">
                <td style="padding: 7px 10px; border: 1px solid #DDD6FE; font-size: 12px; text-align: center;">{idx}</td>
                <td style="padding: 7px 10px; border: 1px solid #DDD6FE; font-size: 12px; font-weight: 600; color: #1E293B;">{it.get('employee_name')}</td>
                <td style="padding: 7px 10px; border: 1px solid #DDD6FE; font-size: 12px; color: #475569;">{it.get('team', '—')}</td>
                <td style="padding: 7px 10px; border: 1px solid #DDD6FE; font-size: 12px; color: #334155;">{it.get('fields', 'Profile Details')}</td>
                <td style="padding: 7px 10px; border: 1px solid #DDD6FE; font-size: 12px; font-weight: 600; color: #6D28D9;">{it.get('actionee', 'Org Admin / HR')}</td>
            </tr>
            """
        edit_html = f"""
        <p style="font-size: 14px; font-weight: 700; color: #5B21B6; margin: 14px 0 8px 0;">
            2. Pending Profile Edit Requests ({edit_count})
        </p>
        <table style="width: 100%; border-collapse: collapse; margin-bottom: 18px;">
            <thead>
                <tr style="background: #6D28D9; color: #FFFFFF;">
                    <th style="padding: 8px 10px; border: 1px solid #6D28D9; font-size: 11px; text-align: center; width: 54px;">S. No.</th>
                    <th style="padding: 8px 10px; border: 1px solid #6D28D9; font-size: 11px; text-align: left;">Employee</th>
                    <th style="padding: 8px 10px; border: 1px solid #6D28D9; font-size: 11px; text-align: left;">Team</th>
                    <th style="padding: 8px 10px; border: 1px solid #6D28D9; font-size: 11px; text-align: left;">Requested Fields</th>
                    <th style="padding: 8px 10px; border: 1px solid #6D28D9; font-size: 11px; text-align: left;">Actionee</th>
                </tr>
            </thead>
            <tbody>{edit_rows_html}</tbody>
        </table>
        """

    # 3. Pending Leave Requests
    leave_html = ""
    if leave_items:
        leave_rows_html = ""
        for idx, it in enumerate(leave_items, 1):
            row_bg = "#FFFBEB" if idx % 2 == 0 else "#FFFFFF"
            period_l = f"{it.get('leave_type', 'Leave')} ({it.get('start_date', '')} to {it.get('end_date', '')})"
            leave_rows_html += f"""
            <tr style="background: {row_bg};">
                <td style="padding: 7px 10px; border: 1px solid #FDE68A; font-size: 12px; text-align: center;">{idx}</td>
                <td style="padding: 7px 10px; border: 1px solid #FDE68A; font-size: 12px; font-weight: 600; color: #1E293B;">{it.get('employee_name')}</td>
                <td style="padding: 7px 10px; border: 1px solid #FDE68A; font-size: 12px; color: #334155;">{period_l}</td>
                <td style="padding: 7px 10px; border: 1px solid #FDE68A; font-size: 12px; text-align: center; color: #334155;">{it.get('duration_days', 1)}d</td>
                <td style="padding: 7px 10px; border: 1px solid #FDE68A; font-size: 12px; font-weight: 600; color: #B45309;">{it.get('actionee', 'Org Admin / HR')}</td>
            </tr>
            """
        leave_html = f"""
        <p style="font-size: 14px; font-weight: 700; color: #B45309; margin: 14px 0 8px 0;">
            3. Pending Leave Approvals ({leave_count})
        </p>
        <table style="width: 100%; border-collapse: collapse; margin-bottom: 18px;">
            <thead>
                <tr style="background: #D97706; color: #FFFFFF;">
                    <th style="padding: 8px 10px; border: 1px solid #D97706; font-size: 11px; text-align: center; width: 54px;">S. No.</th>
                    <th style="padding: 8px 10px; border: 1px solid #D97706; font-size: 11px; text-align: left;">Employee</th>
                    <th style="padding: 8px 10px; border: 1px solid #D97706; font-size: 11px; text-align: left;">Leave Details</th>
                    <th style="padding: 8px 10px; border: 1px solid #D97706; font-size: 11px; text-align: center;">Days</th>
                    <th style="padding: 8px 10px; border: 1px solid #D97706; font-size: 11px; text-align: left;">Approver</th>
                </tr>
            </thead>
            <tbody>{leave_rows_html}</tbody>
        </table>
        """

    # 4. Pending Attendance Corrections
    corr_html = ""
    if corr_items:
        corr_rows_html = ""
        for idx, it in enumerate(corr_items, 1):
            row_bg = "#F8FAFC" if idx % 2 == 0 else "#FFFFFF"
            punch_str = f"{it.get('date', '')} ({it.get('clock_in', '—')} &rarr; {it.get('clock_out', '—')})"
            corr_rows_html += f"""
            <tr style="background: {row_bg};">
                <td style="padding: 7px 10px; border: 1px solid #CBD5E1; font-size: 12px; text-align: center;">{idx}</td>
                <td style="padding: 7px 10px; border: 1px solid #CBD5E1; font-size: 12px; font-weight: 600; color: #1E293B;">{it.get('employee_name')}</td>
                <td style="padding: 7px 10px; border: 1px solid #CBD5E1; font-size: 12px; color: #334155;">{punch_str}</td>
                <td style="padding: 7px 10px; border: 1px solid #CBD5E1; font-size: 12px; font-weight: 600; color: #0F172A;">{it.get('actionee', 'Org Admin / HR')}</td>
            </tr>
            """
        corr_html = f"""
        <p style="font-size: 14px; font-weight: 700; color: #0F172A; margin: 14px 0 8px 0;">
            4. Pending Attendance Corrections ({corr_count})
        </p>
        <table style="width: 100%; border-collapse: collapse; margin-bottom: 18px;">
            <thead>
                <tr style="background: #0F172A; color: #FFFFFF;">
                    <th style="padding: 8px 10px; border: 1px solid #0F172A; font-size: 11px; text-align: center; width: 54px;">S. No.</th>
                    <th style="padding: 8px 10px; border: 1px solid #0F172A; font-size: 11px; text-align: left;">Employee</th>
                    <th style="padding: 8px 10px; border: 1px solid #0F172A; font-size: 11px; text-align: left;">Date &amp; Requested Punch</th>
                    <th style="padding: 8px 10px; border: 1px solid #0F172A; font-size: 11px; text-align: left;">Approver</th>
                </tr>
            </thead>
            <tbody>{corr_rows_html}</tbody>
        </table>
        """

    body_html = f"""
    {top_count_html}
    <p style="font-size: 14px; color: #334155; margin: 0 0 10px 0;">Hi <strong>{recipient_name}</strong>,</p>
    <p style="font-size: 14px; color: #334155; margin: 0 0 14px 0;">
        Please find below your weekly summary of missing working hours and pending approvals in <strong>Phygitron Employee Central</strong>. A detailed Excel dashboard with charts and pending approvals is attached.
    </p>
    {table_html}
    {edit_html}
    {leave_html}
    {corr_html}
    <p style="font-size: 13px; color: #1E293B; margin: 14px 0 6px 0;">
        <strong>Action Required:</strong> Defaulters must update their working hours immediately, and listed approvers/actionees should clear pending requests.
    </p>
    <p style="font-size: 13px; color: #475569; margin: 0 0 18px 0;">
        Regards,<br/><strong>{company_name} HR Team</strong>
    </p>
    """
    body_html += build_cta_button_html(link, "Open Employee Central &rarr;")

    html_content = build_white_label_html(
        "Weekly Operations Dashboard",
        f"Weekly Missing Hours & Operations Dashboard | Week Ending {week_ending_str}",
        body_html,
        f"{company_name} HR Team",
        link,
        max_width=None,
    )

    text_lines = [
        f"Total Defaulters: {total_defaulters} | Pending Edits: {edit_count} | Pending Leaves: {leave_count} | Pending Corrections: {corr_count}",
        f"Weekly Missing Hours & Operations Dashboard | Week Ending {week_ending_str}",
        "",
        f"Hi {recipient_name},",
        "",
        "Please find below the summary of missing working hours and pending approvals in Phygitron Employee Central.",
        f"Pending Updates - Week Ending {week_ending_str}",
        "",
    ]
    if defaulters:
        text_lines.append("S. No. | Employee Name | Team | Missing Hours")
        for idx, d in enumerate(defaulters, 1):
            missing_days = d.get("missing_days", 0)
            status_text = f"Not Submitted ({missing_days}d)" if missing_days else "Not Submitted"
            text_lines.append(f"{idx} | {d.get('name')} | {d.get('team') or '—'} | {status_text}")
    else:
        text_lines.append("No defaulters for the previous week.")
    if edit_items:
        text_lines.extend(["", f"Pending Profile Edit Requests ({edit_count}):"])
        for it in edit_items:
            text_lines.append(f"- {it.get('employee_name')} ({it.get('team')}): {it.get('fields')} | Actionee: {it.get('actionee')}")
    if leave_items:
        text_lines.extend(["", f"Pending Leave Approvals ({leave_count}):"])
        for it in leave_items:
            text_lines.append(f"- {it.get('employee_name')}: {it.get('leave_type')} ({it.get('start_date')} to {it.get('end_date')}) | Approver: {it.get('actionee')}")
    if corr_items:
        text_lines.extend(["", f"Pending Attendance Corrections ({corr_count}):"])
        for it in corr_items:
            text_lines.append(f"- {it.get('employee_name')}: {it.get('date')} ({it.get('clock_in')}->{it.get('clock_out')}) | Approver: {it.get('actionee')}")
    text_lines.extend([
        "",
        "Action Required: Defaulters must update their working hours immediately, and listed approvers/actionees should clear pending requests.",
        "",
        f"Regards, {company_name} HR Team",
    ])

    body_text = "\n".join(text_lines)
    text_content = build_white_label_text(
        "Weekly Missing Hours Report",
        f"Weekly Missing Hours Report | Week Ending {week_ending_str}",
        body_text,
        f"{company_name} HR Team",
        link,
    )

    from backend.common.utils.excel_utils import generate_weekly_dashboard_excel

    excel_bytes = generate_weekly_dashboard_excel(
        dashboard_data=dashboard_data,
        company_name=company_name,
        is_org_wide=is_org_wide,
    )

    host, _, user, _ = _get_smtp_config()
    if not all([host, user]):
        _mock_log(f"{to_header}" + (f" (CC: {cc_header})" if cc_header else ""), subject, text_content)
        return True

    try:
        msg = MIMEMultipart("mixed")
        msg["From"] = user
        msg["To"] = to_header
        if cc_header:
            msg["Cc"] = cc_header
        msg["Subject"] = subject

        alt = MIMEMultipart("alternative")
        alt.attach(MIMEText(text_content, "plain"))
        alt.attach(MIMEText(html_content, "html"))
        msg.attach(alt)

        part = MIMEBase("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        part.set_payload(excel_bytes)
        encoders.encode_base64(part)
        scope_slug = "Org" if is_org_wide else (department_label or "Team").replace(" ", "_")
        safe_week = f"{quarter}_{week_label}".replace(" ", "_")
        part.add_header(
            "Content-Disposition",
            f'attachment; filename="Weekly_Attendance_Dashboard_{scope_slug}_{safe_week}.xlsx"',
        )
        msg.attach(part)

        if not _send_via_smtp(msg):
            _mock_log(f"{to_header}" + (f" (CC: {cc_header})" if cc_header else ""), subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_weekly_dashboard_email failed for {to_header}: {exc}")
        return False


def send_profile_completion_reminder_email(
    to_email: str,
    employee_name: str,
    missing_fields: list,
    company_name: str = "Phygitron 360",
    cadence: str = "daily_new",
    days_since_doj: Optional[int] = None,
) -> bool:
    """
    Send an incomplete profile reminder email to an employee:
    - cadence == 'daily_new': Daily reminder during the first 5 days from DOJ
    - cadence == 'weekly_friday': Weekly Friday reminder for existing employees (>5 days from DOJ)
    """
    to_email = str(to_email or "").strip().lower()
    if not to_email:
        return False

    link = os.getenv("APP_BASE_URL", "https://app.phygitron.com/deploy")
    is_new = cadence == "daily_new"

    if is_new:
        day_label = f"Day {days_since_doj} of 5 from Joining Date" if days_since_doj is not None else "New Joiner Reminder"
        subject = f"Action Required: Complete Your Employee Profile ({day_label}) — {company_name}"
        intro = (
            f"Welcome to <strong>{company_name}</strong>! Your employee profile in <strong>Phygitron Employee Central</strong> "
            f"is currently incomplete ({day_label}). Please complete the remaining details within your first 5 days of joining."
        )
    else:
        subject = f"Weekly Reminder: Complete Your Employee Profile — {company_name}"
        intro = (
            f"This is a weekly reminder that your employee profile in <strong>{company_name} Employee Central</strong> "
            f"still has pending details. Please update them at your earliest convenience."
        )

    fields_html = "".join(
        f"<li style='margin: 4px 0; color: #334155; font-size: 13px;'>{f}</li>"
        for f in (missing_fields or [])
    )
    body_html = f"""
    <p style="font-size: 15px; color: #334155; margin: 0 0 14px 0;">Hello <strong>{employee_name}</strong>,</p>
    <p style="font-size: 14px; color: #334155; margin: 0 0 16px 0;">{intro}</p>
    <div style="background: #FFFBEB; border: 1px solid #FDE68A; border-left: 4px solid #D97706; border-radius: 6px; padding: 14px 18px; margin: 0 0 18px 0;">
        <p style="font-size: 13px; font-weight: 700; color: #92400E; margin: 0 0 8px 0;">
            Pending Profile Details ({len(missing_fields or [])}):
        </p>
        <ul style="margin: 0; padding-left: 18px;">
            {fields_html}
        </ul>
    </div>
    """
    body_html += build_cta_button_html(link, "Complete My Profile &rarr;")

    html_content = build_white_label_html(
        "Complete Your Profile",
        "Profile Completion Reminder",
        body_html,
        f"{company_name} HR Team",
        link,
    )

    fields_text = "\n".join(f"- {f}" for f in (missing_fields or []))
    body_text = (
        f"Hello {employee_name},\n\n"
        f"Your employee profile in {company_name} Employee Central has pending details:\n"
        f"{fields_text}\n\n"
        f"Please log in to complete your profile: {link}"
    )
    text_content = build_white_label_text(
        "Complete Your Profile",
        "Profile Completion Reminder",
        body_text,
        f"{company_name} HR Team",
        link,
    )

    host, _, user, _ = _get_smtp_config()
    if not all([host, user]):
        _mock_log(to_email, subject, text_content)
        return True

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = user
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(text_content, "plain"))
        msg.attach(MIMEText(html_content, "html"))
        if not _send_via_smtp(msg):
            _mock_log(to_email, subject, text_content)
        return True
    except Exception as exc:
        logger.error(f"send_profile_completion_reminder_email failed for {to_email}: {exc}")
        return False
