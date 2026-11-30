"""excel_mis.py - MIS executive workbook (.xlsx) built with openpyxl."""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEAD_FILL = PatternFill("solid", fgColor="0F766E")
HEAD_FONT = Font(bold=True, color="FFFFFF")


def _write_df(ws, df, start_row=1):
    cols = list(df.columns)
    for j, c in enumerate(cols, 1):
        cell = ws.cell(row=start_row, column=j, value=str(c).replace("_", " ").title())
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, row in enumerate(df.itertuples(index=False), start_row + 1):
        for j, v in enumerate(row, 1):
            if hasattr(v, "item"):
                v = v.item()
            ws.cell(row=i, column=j, value=v)
    for j, c in enumerate(cols, 1):
        width = max(len(str(c)), *(len(str(x)) for x in df[c].head(200))) + 3 if len(df) else len(str(c)) + 3
        ws.column_dimensions[get_column_letter(j)].width = min(max(width, 11), 38)
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)
    return start_row + len(df)


def build_mis(k, seg, plat, monthly, at_risk, policy, summary):
    wb = Workbook()
    ws = wb.active
    ws.title = "Executive Summary"
    ws["A1"] = "Retail Discount Intelligence - MIS Executive File"
    ws["A1"].font = Font(bold=True, size=15, color="0F766E")
    ws["A2"] = f"Data as of {k['as_of']} - SIMULATED DATA"
    ws["A2"].font = Font(italic=True, color="6B7280")
    ws["A4"] = "Summary"
    ws["A4"].font = Font(bold=True, size=12)
    ws["A5"] = summary
    ws["A5"].alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells("A5:F9")
    kp = [("Customers", k["customers"]), ("Orders", k["orders"]), ("Revenue (Rs.)", round(k["revenue"])),
          ("Average order value (Rs.)", round(k["aov"])), ("Repeat customers %", round(k["repeat_rate_pct"], 1)),
          ("Orders with discount %", round(k["discount_order_pct"], 1)),
          ("Total discount given (Rs.)", round(k["discount_total"])),
          ("Customers with negative margin CLV %", round(k["negative_clv_pct"], 1)),
          ("Active repeat customers", k["active_repeat"]), ("At-risk customers", k["at_risk"]),
          ("At-risk % of active repeat", round(k["at_risk_pct"], 1))]
    ws["A11"], ws["B11"] = "KPI", "Value"
    for c in ("A11", "B11"):
        ws[c].fill, ws[c].font = HEAD_FILL, HEAD_FONT
    for i, (name, val) in enumerate(kp, 12):
        ws.cell(row=i, column=1, value=name)
        c = ws.cell(row=i, column=2, value=val)
        c.number_format = "#,##0.0" if isinstance(val, float) else "#,##0"
    ws.column_dimensions["A"].width = 40
    ws.column_dimensions["B"].width = 18
    for col in "CDEF":
        ws.column_dimensions[col].width = 16

    s = wb.create_sheet("Segments")
    last = _write_df(s, seg)
    ch = BarChart()
    ch.type, ch.title = "bar", "Customer share vs revenue share (%)"
    data = Reference(s, min_col=3, max_col=4, min_row=1, max_row=last)
    ch.add_data(data, titles_from_data=True)
    ch.set_categories(Reference(s, min_col=1, min_row=2, max_row=last))
    ch.height, ch.width = 8, 16
    s.add_chart(ch, f"A{last + 3}")

    _write_df(wb.create_sheet("Platforms"), plat)
    _write_df(wb.create_sheet("Monthly Revenue"), monthly)
    _write_df(wb.create_sheet("At-Risk Priority"), at_risk)
    if policy is not None:
        _write_df(wb.create_sheet("Discount Policies"), policy)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
# builds MIS executive Excel file (openpyxl)
