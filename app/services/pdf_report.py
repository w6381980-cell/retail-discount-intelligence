"""pdf_report.py - one-click executive dashboard as a PDF (reportlab + matplotlib)."""
from io import BytesIO

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

TEAL = colors.HexColor("#0f766e")
INK = colors.HexColor("#1f2937")


def _fig_to_image(fig, width_cm):
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=160, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    img = Image(buf)
    ratio = img.imageHeight / img.imageWidth
    img.drawWidth = width_cm * cm
    img.drawHeight = width_cm * cm * ratio
    return img


def _revenue_chart(monthly):
    fig, ax = plt.subplots(figsize=(7.2, 2.6))
    ax.plot(monthly["month"], monthly["revenue"] / 1e5, color="#0f766e", linewidth=2)
    ax.set_ylabel("Revenue (Rs. lakh)")
    ax.set_title("Monthly revenue, last 36 months", fontsize=10, loc="left")
    step = max(len(monthly) // 8, 1)
    ax.set_xticks(range(0, len(monthly), step))
    ax.set_xticklabels(monthly["month"].iloc[::step], rotation=45, ha="right", fontsize=7)
    ax.grid(alpha=0.25)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    return _fig_to_image(fig, 17)


def _segment_chart(seg):
    fig, ax = plt.subplots(figsize=(7.2, 2.6))
    y = range(len(seg))
    ax.barh([i + 0.2 for i in y], seg["customer_share_pct"], height=0.38, color="#9ca3af", label="% of customers")
    ax.barh([i - 0.2 for i in y], seg["revenue_share_pct"], height=0.38, color="#0f766e", label="% of revenue")
    ax.set_yticks(list(y))
    ax.set_yticklabels(seg["segment"], fontsize=8)
    ax.invert_yaxis()
    ax.set_title("Customer share vs revenue share by segment", fontsize=10, loc="left")
    ax.legend(fontsize=8, frameon=False)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    return _fig_to_image(fig, 17)


def _table(rows, col_widths=None, header=True):
    t = Table(rows, colWidths=col_widths, repeatRows=1 if header else 0)
    style = [("FONTSIZE", (0, 0), (-1, -1), 8), ("TEXTCOLOR", (0, 0), (-1, -1), INK),
             ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#d1d5db")),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), TEAL), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                  ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
    t.setStyle(TableStyle(style))
    return t


def build_pdf(k, seg, plat, monthly, summary):
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.5 * cm,
                            title="Retail Discount Intelligence - Executive Dashboard")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], textColor=TEAL, fontSize=18, alignment=0, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=TEAL, fontSize=12, spaceBefore=10, spaceAfter=4)
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9.5, leading=13, textColor=INK)
    small = ParagraphStyle("s", parent=ss["BodyText"], fontSize=7.5, textColor=colors.HexColor("#6b7280"))

    el = [Paragraph("Retail Discount Intelligence", h1),
          Paragraph(f"Executive dashboard - data as of {k['as_of']} - SIMULATED DATA", small),
          Spacer(1, 8), Paragraph("Summary", h2), Paragraph(summary, body), Spacer(1, 6)]

    kp = [["Customers", "Orders", "Revenue (Rs.)", "Avg order (Rs.)", "Repeat rate"],
          [f"{k['customers']:,}", f"{k['orders']:,}", f"{k['revenue']:,.0f}", f"{k['aov']:,.0f}",
           f"{k['repeat_rate_pct']:.0f}%"],
          ["Orders with discount", "Discount given (Rs.)", "Negative margin CLV", "Active repeat", "At-risk"],
          [f"{k['discount_order_pct']:.0f}%", f"{k['discount_total']:,.0f}", f"{k['negative_clv_pct']:.0f}% of customers",
           f"{k['active_repeat']:,}", f"{k['at_risk']:,} ({k['at_risk_pct']:.0f}%)"]]
    t = _table(kp, header=False)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6f2f1")),
                           ("BACKGROUND", (0, 2), (-1, 2), colors.HexColor("#e6f2f1")),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                           ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold")]))
    el += [t, Paragraph("Revenue trend", h2), _revenue_chart(monthly),
           Paragraph("Segments", h2), _segment_chart(seg), Spacer(1, 4)]

    rows = [["Segment", "Customers", "% cust.", "% revenue", "Avg order", "Avg DDS", "Margin CLV (Rs.)"]]
    for r in seg.itertuples():
        rows.append([r.segment, f"{r.customers:,}", f"{r.customer_share_pct:.1f}", f"{r.revenue_share_pct:.1f}",
                     f"{r.avg_aov:,.0f}", f"{r.avg_dds:.2f}", f"{r.avg_margin_clv:,.0f}"])
    el.append(_table(rows))

    el.append(Paragraph("Platforms", h2))
    rows = [["Platform", "Customers", "Orders", "Revenue (Rs.)", "Avg order", "Repeat rate %", "Discounted orders %"]]
    for r in plat.itertuples():
        rows.append([r.platform_name, f"{r.customers:,}", f"{r.orders:,}", f"{r.revenue:,.0f}", f"{r.aov:,.0f}",
                     f"{r.repeat_rate_pct:.1f}", f"{r.discount_order_pct:.1f}"])
    el.append(_table(rows))
    el += [Spacer(1, 10), Paragraph("Assumptions: simulated customers; gross margin per category and 2-year customer "
                                    "lifespan are assumed; churn = no order in the next 90 days.", small)]
    doc.build(el)
    return buf.getvalue()
# builds executive dashboard PDF (reportlab)
