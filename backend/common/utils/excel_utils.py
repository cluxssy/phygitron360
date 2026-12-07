import io
from datetime import datetime
from typing import List, Dict, Any, Optional
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

def generate_attendance_excel(
    report_data: List[Dict[str, Any]],
    period_label: str,
    company_name: str = "Phygitron 360",
    is_org_wide: bool = False
) -> bytes:
    """
    Generate an executive, professional Excel workbook (.xlsx) for workforce attendance reports.
    Contains:
    - Sheet 1: 'Attendance Summary' (Totals, counts, zebra striping, grand totals)
    - Sheet 2: 'Daily Status Matrix' (Date-by-date status for each employee with color badges)
    """
    wb = Workbook()
    font_family = "Segoe UI"

    purple_header_fill = PatternFill(start_color="5B21B6", end_color="5B21B6", fill_type="solid")
    purple_sub_fill = PatternFill(start_color="EDE9FE", end_color="EDE9FE", fill_type="solid")
    table_hdr_fill = PatternFill(start_color="6D28D9", end_color="6D28D9", fill_type="solid")
    total_fill = PatternFill(start_color="F5F3FF", end_color="F5F3FF", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")

    thin_border = Border(
        left=Side(style='thin', color='E2E8F0'),
        right=Side(style='thin', color='E2E8F0'),
        top=Side(style='thin', color='E2E8F0'),
        bottom=Side(style='thin', color='E2E8F0')
    )

    double_bottom_border = Border(
        left=Side(style='thin', color='E2E8F0'),
        right=Side(style='thin', color='E2E8F0'),
        top=Side(style='thin', color='E2E8F0'),
        bottom=Side(style='double', color='6D28D9')
    )

    # ── SHEET 1: ATTENDANCE SUMMARY ──
    ws_summary = wb.active
    ws_summary.title = "Attendance Summary"
    ws_summary.views.sheetView[0].showGridLines = True

    # 1. Main Banner Header
    ws_summary.merge_cells('A1:I1')
    c_title = ws_summary['A1']
    scope_str = "Organization-Wide" if is_org_wide else "Team"
    c_title.value = f"{company_name} — {scope_str} Attendance Report"
    c_title.fill = purple_header_fill
    c_title.font = Font(name=font_family, size=14, bold=True, color="FFFFFF")
    c_title.alignment = Alignment(horizontal='center', vertical='center')
    ws_summary.row_dimensions[1].height = 32

    # 2. Metadata Subtitle
    ws_summary.merge_cells('A2:I2')
    c_sub = ws_summary['A2']
    now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")
    c_sub.value = f"Reporting Period: {period_label}   |   Scope: {scope_str} ({len(report_data)} Records)   |   Exported: {now_str}"
    c_sub.fill = purple_sub_fill
    c_sub.font = Font(name=font_family, size=10, bold=True, color="4C1D95")
    c_sub.alignment = Alignment(horizontal='center', vertical='center')
    ws_summary.row_dimensions[2].height = 22

    ws_summary.row_dimensions[3].height = 10

    # 3. Table Column Headers
    headers = [
        "S.No", "Employee Name", "Employee Code", "Department",
        "Present (Days)", "Absent (Days)", "Half-Day (Days)", "Leave (Days)", "Total Worked (Days)"
    ]
    for col_idx, h in enumerate(headers, 1):
        cell = ws_summary.cell(row=4, column=col_idx, value=h)
        cell.fill = table_hdr_fill
        cell.font = Font(name=font_family, size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = thin_border
    ws_summary.row_dimensions[4].height = 26

    # 4. Populate Employee Data Rows
    curr_row = 5
    tot_present = 0.0
    tot_absent = 0.0
    tot_half_day = 0.0
    tot_leave = 0.0
    tot_worked = 0.0

    for idx, emp in enumerate(report_data, 1):
        stats = emp.get("stats", {})
        pres = float(stats.get("present", 0))
        absn = float(stats.get("absent", 0))
        hday = float(stats.get("half_day", 0))
        leav = float(stats.get("leave", 0))
        worked = pres + (hday * 0.5)

        tot_present += pres
        tot_absent += absn
        tot_half_day += hday
        tot_leave += leav
        tot_worked += worked

        row_fill = zebra_fill if idx % 2 == 0 else white_fill

        row_vals = [
            (idx, Alignment(horizontal='center', vertical='center'), Font(name=font_family, size=10)),
            (emp.get("name", ""), Alignment(horizontal='left', vertical='center'), Font(name=font_family, size=10, bold=True)),
            (emp.get("code", ""), Alignment(horizontal='center', vertical='center'), Font(name=font_family, size=10)),
            (emp.get("team") or emp.get("department") or "—", Alignment(horizontal='left', vertical='center'), Font(name=font_family, size=10)),
            (int(pres) if pres.is_integer() else pres, Alignment(horizontal='center', vertical='center'), Font(name=font_family, size=10, bold=True, color="16A34A" if pres > 0 else "64748B")),
            (int(absn) if absn.is_integer() else absn, Alignment(horizontal='center', vertical='center'), Font(name=font_family, size=10, bold=True, color="DC2626" if absn > 0 else "64748B")),
            (int(hday) if hday.is_integer() else hday, Alignment(horizontal='center', vertical='center'), Font(name=font_family, size=10, bold=True, color="D97706" if hday > 0 else "64748B")),
            (int(leav) if leav.is_integer() else leav, Alignment(horizontal='center', vertical='center'), Font(name=font_family, size=10, bold=True, color="2563EB" if leav > 0 else "64748B")),
            (int(worked) if worked.is_integer() else worked, Alignment(horizontal='center', vertical='center'), Font(name=font_family, size=10, bold=True, color="0F172A")),
        ]

        for col_idx, (val, align, font) in enumerate(row_vals, 1):
            cell = ws_summary.cell(row=curr_row, column=col_idx, value=val)
            cell.fill = row_fill
            cell.font = font
            cell.alignment = align
            cell.border = thin_border

        ws_summary.row_dimensions[curr_row].height = 22
        curr_row += 1

    # 5. Grand Totals Summary Row
    ws_summary.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=4)
    tot_label = ws_summary.cell(row=curr_row, column=1, value="Total Summary")
    tot_label.font = Font(name=font_family, size=10, bold=True, color="4C1D95")
    tot_label.alignment = Alignment(horizontal='right', vertical='center')

    totals = [
        (int(tot_present) if tot_present.is_integer() else tot_present, "16A34A"),
        (int(tot_absent) if tot_absent.is_integer() else tot_absent, "DC2626"),
        (int(tot_half_day) if tot_half_day.is_integer() else tot_half_day, "D97706"),
        (int(tot_leave) if tot_leave.is_integer() else tot_leave, "2563EB"),
        (int(tot_worked) if tot_worked.is_integer() else tot_worked, "0F172A")
    ]
    for c_offset, (val, col_color) in enumerate(totals, 5):
        cell = ws_summary.cell(row=curr_row, column=c_offset, value=val)
        cell.font = Font(name=font_family, size=10, bold=True, color=col_color)
        cell.alignment = Alignment(horizontal='center', vertical='center')

    for c in range(1, 10):
        c_cell = ws_summary.cell(row=curr_row, column=c)
        c_cell.fill = total_fill
        c_cell.border = double_bottom_border

    ws_summary.row_dimensions[curr_row].height = 24
    ws_summary.freeze_panes = "A5"

    min_widths = {1: 7, 2: 24, 3: 16, 4: 18, 5: 15, 6: 15, 7: 16, 8: 15, 9: 18}
    for col_idx in range(1, 10):
        col_letter = get_column_letter(col_idx)
        ws_summary.column_dimensions[col_letter].width = min_widths.get(col_idx, 15)

    # ── SHEET 2: DAILY STATUS MATRIX ──
    if report_data and report_data[0].get("days"):
        ws_matrix = wb.create_sheet(title="Daily Matrix")
        ws_matrix.views.sheetView[0].showGridLines = True

        first_days = report_data[0]["days"]
        num_cols = len(first_days) + 2

        # Header Title
        ws_matrix.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
        m_title = ws_matrix.cell(row=1, column=1, value=f"{company_name} — Daily Attendance Matrix ({period_label})")
        m_title.fill = purple_header_fill
        m_title.font = Font(name=font_family, size=13, bold=True, color="FFFFFF")
        m_title.alignment = Alignment(horizontal='center', vertical='center')
        ws_matrix.row_dimensions[1].height = 28

        # Date Header Row
        ws_matrix.cell(row=2, column=1, value="Code").fill = table_hdr_fill
        ws_matrix.cell(row=2, column=1).font = Font(name=font_family, size=9, bold=True, color="FFFFFF")
        ws_matrix.cell(row=2, column=1).alignment = Alignment(horizontal='center', vertical='center')
        ws_matrix.cell(row=2, column=1).border = thin_border

        ws_matrix.cell(row=2, column=2, value="Employee Name").fill = table_hdr_fill
        ws_matrix.cell(row=2, column=2).font = Font(name=font_family, size=9, bold=True, color="FFFFFF")
        ws_matrix.cell(row=2, column=2).alignment = Alignment(horizontal='left', vertical='center')
        ws_matrix.cell(row=2, column=2).border = thin_border

        for d_idx, day_info in enumerate(first_days, 3):
            d_val = day_info.get("day") or d_idx - 2
            cell = ws_matrix.cell(row=2, column=d_idx, value=d_val)
            cell.fill = table_hdr_fill
            cell.font = Font(name=font_family, size=9, bold=True, color="FFFFFF")
            cell.alignment = Alignment(horizontal='center', vertical='center')
            cell.border = thin_border
            col_let = get_column_letter(d_idx)
            ws_matrix.column_dimensions[col_let].width = 5.5

        ws_matrix.row_dimensions[2].height = 22

        status_styles = {
            'Present': (PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid"), Font(name=font_family, size=9, bold=True, color="15803D"), "P"),
            'Active': (PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid"), Font(name=font_family, size=9, bold=True, color="15803D"), "P"),
            'Absent': (PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid"), Font(name=font_family, size=9, bold=True, color="B91C1C"), "A"),
            'Leave': (PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid"), Font(name=font_family, size=9, bold=True, color="1D4ED8"), "L"),
            'Half Day': (PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid"), Font(name=font_family, size=9, bold=True, color="B45309"), "HD"),
            'Weekend': (PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid"), Font(name=font_family, size=9, color="94A3B8"), "W"),
            'Holiday': (PatternFill(start_color="F3E8FF", end_color="F3E8FF", fill_type="solid"), Font(name=font_family, size=9, bold=True, color="7C3AED"), "H"),
            'Not Started': (PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid"), Font(name=font_family, size=9, color="CBD5E1"), "-"),
            'Future': (PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid"), Font(name=font_family, size=9, color="CBD5E1"), "-"),
        }

        for r_idx, emp in enumerate(report_data, 3):
            c_code = ws_matrix.cell(row=r_idx, column=1, value=emp.get("code", ""))
            c_code.font = Font(name=font_family, size=9)
            c_code.alignment = Alignment(horizontal='center', vertical='center')
            c_code.border = thin_border

            c_name = ws_matrix.cell(row=r_idx, column=2, value=emp.get("name", ""))
            c_name.font = Font(name=font_family, size=9, bold=True)
            c_name.alignment = Alignment(horizontal='left', vertical='center')
            c_name.border = thin_border

            for c_idx, d_obj in enumerate(emp.get("days", []), 3):
                st = d_obj.get("status", "Absent")
                matched = None
                for key in status_styles:
                    if st.startswith(key):
                        matched = status_styles[key]
                        break
                if not matched:
                    matched = status_styles['Absent']

                fill, font, short_txt = matched
                d_cell = ws_matrix.cell(row=r_idx, column=c_idx, value=short_txt)
                d_cell.fill = fill
                d_cell.font = font
                d_cell.alignment = Alignment(horizontal='center', vertical='center')
                d_cell.border = thin_border

            ws_matrix.row_dimensions[r_idx].height = 20

        ws_matrix.freeze_panes = "C3"
        ws_matrix.column_dimensions["A"].width = 14
        ws_matrix.column_dimensions["B"].width = 24

    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()


def generate_weekly_dashboard_excel(
    dashboard_data: Dict[str, Any],
    company_name: str = "Phygitron 360",
    is_org_wide: bool = False,
) -> bytes:
    """
    Generate an executive Weekly Attendance Dashboard Excel workbook (.xlsx) with:
    - Sheet 1: 'Weekly Dashboard' (KPI cards, weekly trend table, BarChart, and PieChart)
    - Sheet 2: 'Defaulters' (employees with missing attendance for the latest week)
    """
    from openpyxl.chart import BarChart, PieChart, Reference

    rows = dashboard_data.get("rows") or []
    latest = dashboard_data.get("latest_week") or (rows[-1] if rows else {})
    defaulters = dashboard_data.get("defaulters") or []

    wb = Workbook()
    font_family = "Segoe UI"

    purple_header_fill = PatternFill(start_color="5B21B6", end_color="5B21B6", fill_type="solid")
    purple_sub_fill = PatternFill(start_color="EDE9FE", end_color="EDE9FE", fill_type="solid")
    table_hdr_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    card_label_fill = PatternFill(start_color="F5F3FF", end_color="F5F3FF", fill_type="solid")
    zebra_fill = PatternFill(start_color="FFFDF5", end_color="FFFDF5", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    red_soft_fill = PatternFill(start_color="FEF2F2", end_color="FEF2F2", fill_type="solid")
    green_soft_fill = PatternFill(start_color="ECFDF5", end_color="ECFDF5", fill_type="solid")

    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    # ── SHEET 1: WEEKLY DASHBOARD ──
    ws = wb.active
    ws.title = "Weekly Dashboard"
    ws.views.sheetView[0].showGridLines = True

    scope_str = "Organization-Wide" if is_org_wide else "Team / Department"
    latest_label = f"{latest.get('quarter', '')} {latest.get('week_label', '')}".strip() or "Latest Week"
    now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")

    # Banner
    ws.merge_cells("A1:H1")
    ws["A1"].value = f"{company_name} — Weekly Attendance Dashboard ({scope_str})"
    ws["A1"].fill = purple_header_fill
    ws["A1"].font = Font(name=font_family, size=14, bold=True, color="FFFFFF")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 32

    ws.merge_cells("A2:H2")
    ws["A2"].value = (
        f"Published Every Tuesday by 2:00 PM IST   |   Latest Week: {latest_label}   |   "
        f"Defaulters: {len(defaulters)}   |   Exported: {now_str}"
    )
    ws["A2"].fill = purple_sub_fill
    ws["A2"].font = Font(name=font_family, size=10, bold=True, color="4C1D95")
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 22
    ws.row_dimensions[3].height = 10

    # KPI Summary Cards (Rows 4-5)
    total_emp = int(latest.get("total_employees", 0) or 0)
    leave_app = int(latest.get("leave_applied", 0) or 0)
    att_logged = int(latest.get("attendance_logged", 0) or 0)
    att_missing = int(latest.get("attendance_missing", 0) or 0)
    compliance_pct = round(((total_emp - att_missing) / total_emp) * 100, 1) if total_emp > 0 else 100.0

    kpis = [
        ("A", "B", "Total Employees", total_emp, "1E293B", card_label_fill),
        ("C", "C", "Leave Applied", leave_app, "D97706", card_label_fill),
        ("D", "E", "Attendance Logged", att_logged, "047857", green_soft_fill),
        ("F", "G", "Attendance Missing", att_missing, "DC2626" if att_missing > 0 else "047857", red_soft_fill if att_missing > 0 else green_soft_fill),
        ("H", "H", "Compliance %", f"{compliance_pct}%", "5B21B6", card_label_fill),
    ]
    ws.row_dimensions[4].height = 18
    ws.row_dimensions[5].height = 28
    for c_start, c_end, k_label, k_val, val_color, val_fill in kpis:
        if c_start != c_end:
            ws.merge_cells(f"{c_start}4:{c_end}4")
            ws.merge_cells(f"{c_start}5:{c_end}5")
        lbl_cell = ws[f"{c_start}4"]
        lbl_cell.value = k_label
        lbl_cell.fill = purple_sub_fill
        lbl_cell.font = Font(name=font_family, size=9, bold=True, color="4C1D95")
        lbl_cell.alignment = Alignment(horizontal="center", vertical="center")

        val_cell = ws[f"{c_start}5"]
        val_cell.value = k_val
        val_cell.fill = val_fill
        val_cell.font = Font(name=font_family, size=14, bold=True, color=val_color)
        val_cell.alignment = Alignment(horizontal="center", vertical="center")

        # Apply borders across merged range
        for row_idx in (4, 5):
            for col_letter in (c_start, c_end):
                ws[f"{col_letter}{row_idx}"].border = thin_border

    ws.row_dimensions[6].height = 12

    # Weekly Table (Starts at Row 7)
    hdr_row = 7
    headers = [
        "Q of Year",
        "Week of Year",
        "Period",
        "Total Employees",
        "Leave Applied",
        "Attendance Logged",
        "Attendance Missing",
        "Compliance %",
    ]
    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=hdr_row, column=col_idx, value=h)
        cell.fill = table_hdr_fill
        cell.font = Font(name=font_family, size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border
    ws.row_dimensions[hdr_row].height = 24

    data_start_row = hdr_row + 1
    curr_row = data_start_row
    for idx, r in enumerate(rows):
        row_fill = zebra_fill if idx % 2 == 0 else white_fill
        r_total = int(r.get("total_employees", 0) or 0)
        r_leave = int(r.get("leave_applied", 0) or 0)
        r_logged = int(r.get("attendance_logged", 0) or 0)
        r_missing = int(r.get("attendance_missing", 0) or 0)
        r_comp = round(((r_total - r_missing) / r_total) * 100, 1) if r_total > 0 else 100.0
        period = f"{r.get('start_date', '')} → {r.get('end_date', '')}".strip(" →")

        vals = [
            r.get("quarter", ""),
            r.get("week_label", ""),
            period,
            r_total,
            r_leave,
            r_logged,
            r_missing,
            r_comp,
        ]
        for col_idx, val in enumerate(vals, 1):
            c = ws.cell(row=curr_row, column=col_idx, value=val)
            c.fill = row_fill
            c.border = thin_border
            if col_idx <= 3:
                c.alignment = Alignment(horizontal="center" if col_idx < 3 else "left", vertical="center")
                c.font = Font(name=font_family, size=10, bold=(col_idx <= 2), color="1E293B")
            elif col_idx == 7:
                c.alignment = Alignment(horizontal="right", vertical="center")
                c.font = Font(name=font_family, size=10, bold=True, color="DC2626" if r_missing > 0 else "059669")
            elif col_idx == 8:
                c.alignment = Alignment(horizontal="right", vertical="center")
                c.number_format = '0.0"%"'
                c.font = Font(name=font_family, size=10, bold=True, color="5B21B6")
            else:
                c.alignment = Alignment(horizontal="right", vertical="center")
                c.font = Font(name=font_family, size=10, color="334155")
        ws.row_dimensions[curr_row].height = 20
        curr_row += 1

    data_end_row = max(data_start_row, curr_row - 1)

    # Latest Week Breakdown mini-table for PieChart (hidden/cleanly placed below or beside; we place at row+2 in cols A:B)
    chart_anchor_row = curr_row + 2
    if rows:
        # 1. Clustered Column Chart: Weekly Attendance Trend
        bar = BarChart()
        bar.type = "col"
        bar.style = 10
        bar.grouping = "clustered"
        bar.title = "Weekly Attendance Trend"
        bar.y_axis.title = "Employees"
        bar.x_axis.title = "Week"
        bar.width = 16
        bar.height = 9

        # Data: Leave Applied (col 5), Attendance Logged (col 6), Attendance Missing (col 7)
        data_ref = Reference(ws, min_col=5, min_row=hdr_row, max_col=7, max_row=data_end_row)
        cats_ref = Reference(ws, min_col=2, min_row=data_start_row, max_row=data_end_row)
        bar.add_data(data_ref, titles_from_data=True)
        bar.set_categories(cats_ref)
        ws.add_chart(bar, f"A{chart_anchor_row}")

        # 2. Pie Chart: Latest Week Breakdown (reference single-row latest week across E:G)
        pie_tbl_row = chart_anchor_row + 19
        ws.cell(row=pie_tbl_row, column=1, value="Category").font = Font(name=font_family, size=9, bold=True, color="475569")
        ws.cell(row=pie_tbl_row, column=2, value=latest_label).font = Font(name=font_family, size=9, bold=True, color="475569")
        pie_items = [
            ("Attendance Logged", att_logged),
            ("Leave Applied", leave_app),
            ("Attendance Missing", att_missing),
        ]
        for idx, (p_lbl, p_val) in enumerate(pie_items, 1):
            ws.cell(row=pie_tbl_row + idx, column=1, value=p_lbl).font = Font(name=font_family, size=9, color="334155")
            ws.cell(row=pie_tbl_row + idx, column=2, value=p_val).font = Font(name=font_family, size=9, bold=True, color="1E293B")

        pie = PieChart()
        pie.title = f"Latest Week Breakdown ({latest_label})"
        pie.width = 12
        pie.height = 9
        pie_data = Reference(ws, min_col=2, min_row=pie_tbl_row, max_row=pie_tbl_row + 3)
        pie_cats = Reference(ws, min_col=1, min_row=pie_tbl_row + 1, max_row=pie_tbl_row + 3)
        pie.add_data(pie_data, titles_from_data=True)
        pie.set_categories(pie_cats)
        ws.add_chart(pie, f"F{chart_anchor_row}")

    col_widths = {1: 12, 2: 15, 3: 26, 4: 17, 5: 15, 6: 19, 7: 19, 8: 15}
    for c_idx, width in col_widths.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = width
    ws.freeze_panes = "A8"

    # ── SHEET 2: DEFAULTERS ──
    ws_def = wb.create_sheet(title="Defaulters")
    ws_def.views.sheetView[0].showGridLines = True

    ws_def.merge_cells("A1:G1")
    ws_def["A1"].value = f"{company_name} — Attendance Defaulters ({latest_label})"
    ws_def["A1"].fill = purple_header_fill
    ws_def["A1"].font = Font(name=font_family, size=13, bold=True, color="FFFFFF")
    ws_def["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws_def.row_dimensions[1].height = 30

    ws_def.merge_cells("A2:G2")
    ws_def["A2"].value = (
        f"Scope: {scope_str}   |   Total Defaulters: {len(defaulters)}   |   "
        f"Period: {latest.get('start_date', '')} to {latest.get('end_date', '')}"
    )
    ws_def["A2"].fill = purple_sub_fill
    ws_def["A2"].font = Font(name=font_family, size=10, bold=True, color="4C1D95")
    ws_def["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws_def.row_dimensions[2].height = 22

    def_headers = ["S.No", "Employee Name", "Employee Code", "Team / Department", "Designation", "Missing Days", "Missing Dates"]
    for col_idx, h in enumerate(def_headers, 1):
        c = ws_def.cell(row=4, column=col_idx, value=h)
        c.fill = table_hdr_fill
        c.font = Font(name=font_family, size=10, bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = thin_border
    ws_def.row_dimensions[4].height = 24

    if defaulters:
        for idx, d in enumerate(defaulters, 1):
            r_idx = 4 + idx
            r_fill = zebra_fill if idx % 2 == 0 else white_fill
            dates_str = ", ".join(d.get("missing_dates") or []) or "—"
            row_vals = [
                idx,
                d.get("name", ""),
                d.get("code", ""),
                d.get("team") or "—",
                d.get("designation") or "—",
                d.get("missing_days", 0),
                dates_str,
            ]
            for col_idx, val in enumerate(row_vals, 1):
                c = ws_def.cell(row=r_idx, column=col_idx, value=val)
                c.fill = r_fill
                c.border = thin_border
                if col_idx in (1, 3, 6):
                    c.alignment = Alignment(horizontal="center", vertical="center")
                else:
                    c.alignment = Alignment(horizontal="left", vertical="center")
                if col_idx == 6:
                    c.font = Font(name=font_family, size=10, bold=True, color="DC2626")
                elif col_idx == 2:
                    c.font = Font(name=font_family, size=10, bold=True, color="1E293B")
                else:
                    c.font = Font(name=font_family, size=10, color="334155")
            ws_def.row_dimensions[r_idx].height = 20
    else:
        ws_def.merge_cells("A5:G5")
        c = ws_def["A5"]
        c.value = "Zero Defaulters — All employees logged attendance or had approved leave/holidays."
        c.fill = green_soft_fill
        c.font = Font(name=font_family, size=10, bold=True, color="047857")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = thin_border
        ws_def.row_dimensions[5].height = 24

    def_widths = {1: 8, 2: 24, 3: 16, 4: 20, 5: 20, 6: 15, 7: 36}
    for c_idx, width in def_widths.items():
        ws_def.column_dimensions[get_column_letter(c_idx)].width = width
    ws_def.freeze_panes = "A5"

    # ── SHEET 3: PENDING APPROVALS (Edit Requests, Leaves, Corrections) ──
    pending_ops = dashboard_data.get("pending_ops") or {}
    edit_items = (pending_ops.get("edit_requests") or {}).get("items") or []
    leave_items = (pending_ops.get("leave_requests") or {}).get("items") or []
    corr_items = (pending_ops.get("attendance_corrections") or {}).get("items") or []

    ws_ops = wb.create_sheet(title="Pending Approvals")
    ws_ops.views.sheetView[0].showGridLines = True

    ws_ops.merge_cells("A1:F1")
    ws_ops["A1"].value = f"{company_name} — Pending Approvals & Actionees ({latest_label})"
    ws_ops["A1"].fill = purple_header_fill
    ws_ops["A1"].font = Font(name=font_family, size=13, bold=True, color="FFFFFF")
    ws_ops["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws_ops.row_dimensions[1].height = 30

    ws_ops.merge_cells("A2:F2")
    ws_ops["A2"].value = (
        f"Edit Requests: {len(edit_items)}   |   "
        f"Leave Requests: {len(leave_items)}   |   "
        f"Attendance Corrections: {len(corr_items)}"
    )
    ws_ops["A2"].fill = purple_sub_fill
    ws_ops["A2"].font = Font(name=font_family, size=10, bold=True, color="4C1D95")
    ws_ops["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws_ops.row_dimensions[2].height = 22

    ops_headers = ["Category", "Employee", "Code", "Team", "Details", "Actionee / Approver"]
    for col_idx, h in enumerate(ops_headers, 1):
        c = ws_ops.cell(row=4, column=col_idx, value=h)
        c.fill = table_hdr_fill
        c.font = Font(name=font_family, size=10, bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = thin_border
    ws_ops.row_dimensions[4].height = 24

    combined_ops = []
    for it in edit_items:
        combined_ops.append((
            "Profile Edit Request",
            it.get("employee_name", ""),
            it.get("employee_code", ""),
            it.get("team", "—"),
            f"Fields: {it.get('fields', 'Profile Details')} (Submitted {it.get('submitted_at', '—')})",
            it.get("actionee", "Org Admin / HR"),
        ))
    for it in leave_items:
        combined_ops.append((
            "Leave Request",
            it.get("employee_name", ""),
            it.get("employee_code", ""),
            it.get("team", "—"),
            f"{it.get('leave_type', 'Leave')}: {it.get('start_date', '')} to {it.get('end_date', '')} ({it.get('duration_days', 1)}d)",
            it.get("actionee", "Org Admin / HR"),
        ))
    for it in corr_items:
        combined_ops.append((
            "Attendance Correction",
            it.get("employee_name", ""),
            it.get("employee_code", ""),
            it.get("team", "—"),
            f"{it.get('date', '')} ({it.get('clock_in', '—')} -> {it.get('clock_out', '—')})",
            it.get("actionee", "Org Admin / HR"),
        ))

    if combined_ops:
        for idx, row_vals in enumerate(combined_ops, 1):
            r_idx = 4 + idx
            r_fill = zebra_fill if idx % 2 == 0 else white_fill
            for col_idx, val in enumerate(row_vals, 1):
                c = ws_ops.cell(row=r_idx, column=col_idx, value=val)
                c.fill = r_fill
                c.border = thin_border
                c.alignment = Alignment(horizontal="center" if col_idx == 3 else "left", vertical="center")
                c.font = Font(
                    name=font_family,
                    size=10,
                    bold=(col_idx in (1, 2, 6)),
                    color="5B21B6" if col_idx == 6 else "1E293B",
                )
            ws_ops.row_dimensions[r_idx].height = 20
    else:
        ws_ops.merge_cells("A5:F5")
        c = ws_ops["A5"]
        c.value = "No pending edit requests, leave requests, or attendance corrections."
        c.fill = green_soft_fill
        c.font = Font(name=font_family, size=10, bold=True, color="047857")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = thin_border
        ws_ops.row_dimensions[5].height = 24

    ops_widths = {1: 22, 2: 22, 3: 14, 4: 18, 5: 42, 6: 22}
    for c_idx, width in ops_widths.items():
        ws_ops.column_dimensions[get_column_letter(c_idx)].width = width
    ws_ops.freeze_panes = "A5"

    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()
