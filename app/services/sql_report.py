"""sql_report.py - report built from the database views (sql/04_views.sql, or sql/postgres/02_views.sql).

In DATA_SOURCE=sql mode each sheet is a live `SELECT * FROM <view>`.
In DATA_SOURCE=csv test mode the same sheets are built from the CSV-based analytics.
"""
from datetime import datetime
from io import BytesIO

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font

import analytics
from services.excel_mis import _write_df

VIEWS = ["vw_segment_summary", "vw_platform_repeat", "vw_monthly_revenue", "vw_at_risk"]


def fetch_frames():
    if analytics.DATA_SOURCE == "csv":
        d = analytics.load_base()
        return {
            "vw_segment_summary": analytics.segment_summary(d),
            "vw_platform_repeat": analytics.platform_table(d),
            "vw_monthly_revenue": analytics.monthly_revenue(d),
            "vw_at_risk": analytics.at_risk_list(d, 500),
        }, "CSV test mode (not a database)"
    from sqlalchemy import text
    from db import get_engine
    frames = {}
    with get_engine().connect() as conn:
        for v in VIEWS:
            pg = conn.dialect.name == "postgresql"
            frames[v] = pd.read_sql(text(f"SELECT * FROM {v if pg else 'dbo.' + v}"), conn)
        if conn.dialect.name == "postgresql":
            server = "PostgreSQL / " + str(conn.execute(text("SELECT current_database()")).scalar())
        else:
            server = conn.execute(text("SELECT @@SERVERNAME + ' / ' + DB_NAME()")).scalar()
    return frames, server


def build_sql_report():
    frames, server = fetch_frames()
    wb = Workbook()
    ws = wb.active
    ws.title = "About"
    ws["A1"] = "Database report"
    ws["A1"].font = Font(bold=True, size=14, color="0F766E")
    ws["A3"], ws["B3"] = "Source", server
    ws["A4"], ws["B4"] = "Generated", datetime.now().strftime("%Y-%m-%d %H:%M")
    ws["A5"], ws["B5"] = "Views", ", ".join(frames)
    ws["A6"], ws["B6"] = "Data", "SIMULATED"
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 70
    for name, df in frames.items():
        _write_df(wb.create_sheet(name[:31]), df)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
