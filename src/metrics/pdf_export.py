"""
Executive PDF Audit Report Generator for NinjaOne Infra Dashboard.

Generates a publication-grade, multi-page executive PDF compliance & operational audit document
containing the exact visual charts, world map, speedometer gauges, donut charts, bar charts,
and detailed audit data tables identical to the live browser dashboard.
"""

from __future__ import annotations

import io
import sys
import threading
from datetime import datetime, timezone
from typing import Any, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    HRFlowable,
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from src.dashboard import charts, theme as T
from src.metrics.aggregator import DashboardData


PRIMARY_COLOR = colors.HexColor("#0D1117")
SECONDARY_COLOR = colors.HexColor("#161B22")
ACCENT_BLUE = colors.HexColor("#2F81F7")
TEXT_COLOR = colors.HexColor("#24292F")
MUTED_TEXT = colors.HexColor("#57606A")
BORDER_COLOR = colors.HexColor("#D0D7DE")
RAG_GREEN = colors.HexColor("#2EA043")
RAG_AMBER = colors.HexColor("#D29922")
RAG_RED = colors.HexColor("#CF222E")
LIGHT_BG = colors.HexColor("#F6F8FA")


def get_numbered_canvas_class(theme_mode: str = "dark"):
    """Factory returning a two-pass canvas class styled according to theme_mode ('light' or 'dark')."""
    is_light = (theme_mode or "dark").lower() == "light"
    border_col = colors.HexColor("#CBD5E1") if is_light else colors.HexColor("#30363D")
    muted_col = colors.HexColor("#475569") if is_light else colors.HexColor("#8B949E")
    page_bg_col = colors.HexColor("#0D1117") if not is_light else None

    class ThemedMultiPageNumberedCanvas(canvas.Canvas):
        """Two-pass canvas to draw running headers, footers, and 'Page X of Y'."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []

        def _startPage(self):
            super()._startPage()
            if page_bg_col is not None:
                self.saveState()
                self.setFillColor(page_bg_col)
                self.rect(0, 0, self._pagesize[0], self._pagesize[1], fill=1, stroke=0)
                self.restoreState()

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            num_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self.draw_page_decorations(num_pages)
                super().showPage()
            super().save()

        def draw_page_decorations(self, page_count: int):
            self.saveState()
            self.setFont("Helvetica", 8)
            self.setFillColor(muted_col)

            # Header (pages > 1)
            if self._pageNumber > 1:
                self.drawString(40, 580, "NinjaOne IT Infrastructure & Compliance Executive Audit Report")
                self.drawRightString(750, 580, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
                self.setStrokeColor(border_col)
                self.setLineWidth(0.5)
                self.line(40, 574, 750, 574)

            # Footer (all pages)
            self.setStrokeColor(border_col)
            self.setLineWidth(0.5)
            self.line(40, 30, 750, 30)

            self.drawString(40, 20, "CONFIDENTIAL — For Internal Management & Compliance Audit Use Only")
            self.drawRightString(750, 20, f"Page {self._pageNumber} of {page_count}")
            self.restoreState()

    return ThemedMultiPageNumberedCanvas


MultiPageNumberedCanvas = get_numbered_canvas_class("dark")


def _safe_xml_text(val: Any, default: str = "N/A") -> str:
    """Escapes XML entities and guards against None for ReportLab Paragraph."""
    if val is None or val == "":
        return default
    s = str(val).strip()
    if not s:
        return default
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


_KALEIDO_DISABLED = False


def _fig_to_image_flowable(
    fig,
    width: int = 340,
    height: int = 180,
    scale: int = 1,
    timeout_seconds: float = 5.0,
) -> Optional[Image]:
    """Converts a Plotly figure to a ReportLab Image Flowable via Kaleido with a non-blocking timeout fallback."""
    global _KALEIDO_DISABLED
    if fig is None or _KALEIDO_DISABLED or getattr(sys, "frozen", False):
        return None

    result: dict[str, Any] = {"bytes": None, "error": None}

    def _render():
        try:
            result["bytes"] = fig.to_image(format="png", width=width, height=height, scale=scale, engine="kaleido")
        except Exception as exc:
            result["error"] = exc

    t = threading.Thread(target=_render, daemon=True)
    t.start()
    t.join(timeout=timeout_seconds)

    if t.is_alive():
        _KALEIDO_DISABLED = True
        print(f"[!] Chart render warning: Kaleido timed out after {timeout_seconds}s; disabling chart images for PDF export.")
        return None

    if result["error"] is not None:
        if isinstance(result["error"], (OSError, ImportError, ValueError)):
            _KALEIDO_DISABLED = True
        print(f"[!] Chart render warning: {result['error']}")
        return None

    if not result["bytes"]:
        return None

    buf = io.BytesIO(result["bytes"])
    return Image(buf, width=width, height=height)


def generate_pdf_report(
    data: DashboardData,
    dashboard_url: str | None = None,
    theme_mode: str = "dark",
) -> bytes:
    """
    Generates a high-fidelity multi-page PDF audit report with embedded Plotly charts,
    world maps, speedometer gauges, and comprehensive compliance data tables matching active theme.
    """
    theme_mode = (theme_mode or "dark").lower()
    is_light = theme_mode == "light"

    # Theme-adaptive color scheme
    if is_light:
        primary_color = colors.HexColor("#0F172A")
        secondary_color = colors.HexColor("#1E293B")
        accent_blue = colors.HexColor("#0969DA")
        text_color = colors.HexColor("#0F172A")
        muted_text = colors.HexColor("#475569")
        border_color = colors.HexColor("#CBD5E1")
        card_bg = colors.HexColor("#FFFFFF")
        light_bg = colors.HexColor("#F8FAFC")
        header_bg = colors.HexColor("#1E293B")
        header_text_color = colors.white
        kpi_bg = colors.HexColor("#F1F5F9")
        kpi_val_bg = colors.HexColor("#FFFFFF")
    else:
        primary_color = colors.HexColor("#E6EDF3")
        secondary_color = colors.HexColor("#161B22")
        accent_blue = colors.HexColor("#2F81F7")
        text_color = colors.HexColor("#E6EDF3")
        muted_text = colors.HexColor("#8B949E")
        border_color = colors.HexColor("#30363D")
        card_bg = colors.HexColor("#161B22")
        light_bg = colors.HexColor("#1C2128")
        header_bg = colors.HexColor("#21262D")
        header_text_color = colors.HexColor("#E6EDF3")
        kpi_bg = colors.HexColor("#21262D")
        kpi_val_bg = colors.HexColor("#161B22")

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        leftMargin=40,
        rightMargin=40,
        topMargin=40,
        bottomMargin=40,
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=18,
        leading=22,
        textColor=primary_color,
        spaceAfter=3,
    )

    subtitle_style = ParagraphStyle(
        "DocSubTitle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13,
        textColor=muted_text,
        spaceAfter=8,
    )

    h2_style = ParagraphStyle(
        "Heading2",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=16,
        textColor=primary_color,
        spaceBefore=8,
        spaceAfter=6,
    )

    body_style = ParagraphStyle(
        "Body",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=10,
        textColor=text_color,
    )

    body_bold = ParagraphStyle(
        "BodyBold",
        parent=body_style,
        fontName="Helvetica-Bold",
    )

    body_center = ParagraphStyle(
        "BodyCenter",
        parent=body_style,
        alignment=1,
    )

    header_cell_style = ParagraphStyle(
        "HeaderCell",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=header_text_color,
        alignment=0,
    )

    story = []

    # =======================================================================
    # PAGE 1: Executive KPI Summary & World Map
    # =======================================================================
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    story.append(Paragraph("NinjaOne IT Infrastructure & Compliance Audit Report", title_style))
    story.append(
        Paragraph(
            f"<b>Scope:</b> {data.active_filter_label} &nbsp;|&nbsp; "
            f"<b>Generated:</b> {ts} &nbsp;|&nbsp; "
            f"<b>Platform:</b> Live NinjaOne REST API Operational Engine",
            subtitle_style,
        )
    )
    story.append(HRFlowable(width="100%", thickness=1.5, color=accent_blue, spaceBefore=0, spaceAfter=10))

    # Executive KPI Table Strip
    story.append(Paragraph("1. Executive Overview & Fleet Key Performance Indicators", h2_style))

    offline_count = max(0, data.total_devices - data.online_devices)
    offline_pct = (offline_count / data.total_devices * 100) if data.total_devices > 0 else 0.0
    patch_pct = data.patches.get("patch_coverage_pct", 0.0)

    kpi_data = [
        [
            Paragraph("Total Servers", body_bold),
            Paragraph("Devices Online", body_bold),
            Paragraph("Devices Offline", body_bold),
            Paragraph("Patch Coverage", body_bold),
            Paragraph("EOL Devices", body_bold),
        ],
        [
            Paragraph(f"<font size=17><b>{data.total_servers:,}</b></font>", body_center),
            Paragraph(f"<font size=17 color='#1A7F37'><b>{data.online_devices:,}</b></font><br/><font size=8 color='#57606A'>({data.online_pct:.1f}%)</font>", body_center),
            Paragraph(f"<font size=17 color='#CF222E'><b>{offline_count:,}</b></font><br/><font size=8 color='#57606A'>({offline_pct:.1f}%)</font>", body_center),
            Paragraph(f"<font size=17><b>{patch_pct:.1f}%</b></font>", body_center),
            Paragraph(f"<font size=17 color='#CF222E'><b>{data.eol_risk_count:,}</b></font>", body_center),
        ],
    ]

    kpi_table = Table(kpi_data, colWidths=[140, 145, 145, 140, 140])
    kpi_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), kpi_bg),
            ("BACKGROUND", (0, 1), (-1, 1), kpi_val_bg),
            ("BOX", (0, 0), (-1, -1), 1, border_color),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ])
    )
    story.append(kpi_table)
    story.append(Spacer(1, 10))

    # World Map Graphic
    story.append(Paragraph("2. Geographic Infrastructure & Fleet Distribution Map", h2_style))
    map_fig = charts.world_map_chart(data.map_data, data.active_region, theme_mode=theme_mode)
    map_img = _fig_to_image_flowable(map_fig, width=710, height=270, scale=1)
    if map_img:
        story.append(map_img)

    story.append(PageBreak())

    # =======================================================================
    # PAGE 2: OS Landscape & Server Fleet Compliance
    # =======================================================================
    story.append(Paragraph("3. Operating System Landscape & Patch Category Breakdown", h2_style))

    win_donut_fig = charts.windows_os_donut(data.os.get("windows_version_counts", {}), theme_mode=theme_mode)
    linux_donut_fig = charts.linux_os_donut(data.os.get("linux_version_counts", {}), theme_mode=theme_mode)
    type_donut_fig = charts.patch_type_donut(data.sla.get("type_counts", {}), theme_mode=theme_mode)

    win_img = _fig_to_image_flowable(win_donut_fig, width=232, height=185, scale=1)
    linux_img = _fig_to_image_flowable(linux_donut_fig, width=232, height=185, scale=1)
    type_img = _fig_to_image_flowable(type_donut_fig, width=232, height=185, scale=1)

    if win_img and linux_img and type_img:
        os_charts_table = Table([[win_img, linux_img, type_img]], colWidths=[236, 236, 236])
        os_charts_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
        story.append(os_charts_table)
    elif win_img and linux_img:
        os_charts_table = Table([[win_img, linux_img]], colWidths=[355, 355])
        os_charts_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
        story.append(os_charts_table)
    elif win_img or linux_img:
        story.append(win_img or linux_img)

    story.append(Spacer(1, 8))

    story.append(Paragraph("4. Server Infrastructure: Multi-Cloud Hosting & Organization Distribution", h2_style))

    host_donut_fig = charts.hosting_donut(data.servers.get("hosting_counts", {}), theme_mode=theme_mode)
    stacked_bar_fig = charts.hosting_org_stacked_bar(data.servers.get("org_distribution", []), theme_mode=theme_mode)

    host_img = _fig_to_image_flowable(host_donut_fig, width=350, height=200, scale=1)
    stacked_img = _fig_to_image_flowable(stacked_bar_fig, width=350, height=200, scale=1)

    if host_img and stacked_img:
        server_charts_table = Table([[host_img, stacked_img]], colWidths=[355, 355])
        server_charts_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
        story.append(server_charts_table)
    elif host_img or stacked_img:
        story.append(host_img or stacked_img)

    story.append(PageBreak())

    # =======================================================================
    # PAGE 3: Patch Speedometer Gauge & EOL Lifecycle
    # =======================================================================
    story.append(Paragraph("5. Patch Compliance Speedometer Gauge & SLA Backlog", h2_style))

    gauge_fig = charts.patch_gauge(
        patch_pct,
        red_limit=getattr(data, "patch_red", 60.0),
        amber_limit=getattr(data, "patch_amber", 90.0),
        green_target=getattr(data, "patch_green", 90.0),
        theme_mode=theme_mode,
    )
    gauge_img = _fig_to_image_flowable(gauge_fig, width=350, height=200, scale=1)

    # SLA Table beside Gauge
    sla_counts = data.sla.get("sla_counts", {})
    sla_data = [
        [
            Paragraph("SLA Aging Bracket", header_cell_style),
            Paragraph("Patches", header_cell_style),
            Paragraph("Risk Rating", header_cell_style),
        ],
        [
            Paragraph("< 7 Days", body_style),
            Paragraph(str(sla_counts.get("< 7 Days (Within SLA)", 0)), body_bold),
            Paragraph("<font color='#2EA043'><b>Within SLA</b></font>", body_style),
        ],
        [
            Paragraph("8 - 30 Days", body_style),
            Paragraph(str(sla_counts.get("8 - 30 Days (Warning)", 0)), body_bold),
            Paragraph("<font color='#D29922'><b>Warning</b></font>", body_style),
        ],
        [
            Paragraph("31 - 90 Days", body_style),
            Paragraph(str(sla_counts.get("31 - 90 Days (High Risk)", 0)), body_bold),
            Paragraph("<font color='#FF9800'><b>High Risk</b></font>", body_style),
        ],
        [
            Paragraph("> 90 Days", body_style),
            Paragraph(str(sla_counts.get("> 90 Days (SLA Breach)", 0)), body_bold),
            Paragraph("<font color='#CF222E'><b>CRITICAL BREACH</b></font>", body_style),
        ],
    ]

    sla_mini_table = Table(sla_data, colWidths=[130, 80, 130])
    sla_mini_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), header_bg),
            ("BOX", (0, 0), (-1, -1), 1, border_color),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [card_bg, light_bg]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ])
    )

    if gauge_img:
        patch_row_table = Table([[gauge_img, sla_mini_table]], colWidths=[355, 355])
        patch_row_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
        story.append(patch_row_table)
    else:
        story.append(sla_mini_table)

    story.append(Spacer(1, 8))

    # EOL Charts
    story.append(Paragraph("6. End-of-Life (EOL) Analytics & At-Risk OS Versions", h2_style))

    eol_donut_fig = charts.eol_status_donut(data.os.get("eol_status_counts", {}), theme_mode=theme_mode)
    eol_bar_fig = charts.eol_by_os_bar(
        data.os.get("eol_by_os", {}),
        status_by_os=data.os.get("eol_status_by_os", {}),
        theme_mode=theme_mode,
    )

    eol_donut_img = _fig_to_image_flowable(eol_donut_fig, width=350, height=200, scale=1)
    eol_bar_img = _fig_to_image_flowable(eol_bar_fig, width=350, height=200, scale=1)

    if eol_donut_img and eol_bar_img:
        eol_charts_table = Table([[eol_donut_img, eol_bar_img]], colWidths=[355, 355])
        eol_charts_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
        story.append(eol_charts_table)
    elif eol_donut_img or eol_bar_img:
        story.append(eol_donut_img or eol_bar_img)

    story.append(PageBreak())

    # =======================================================================
    # PAGE 4: Detailed EOL Device Ledger
    # =======================================================================
    story.append(Paragraph("7. Detailed End-of-Life (EOL) Device Inventory & Risk Ledger", h2_style))
    eol_rows = data.os.get("eol_table_data", [])

    if eol_rows:
        eol_table_headers = [
            Paragraph("Device Name", header_cell_style),
            Paragraph("Organization", header_cell_style),
            Paragraph("Region", header_cell_style),
            Paragraph("OS Build", header_cell_style),
            Paragraph("EOL Date", header_cell_style),
            Paragraph("Overdue", header_cell_style),
            Paragraph("Risk Level", header_cell_style),
        ]
        eol_table_content = [eol_table_headers]

        for r in eol_rows[:28]:
            risk_color = "#CF222E" if r.get("risk_level") in ["CRITICAL", "HIGH"] else "#D29922"
            eol_table_content.append([
                Paragraph(_safe_xml_text(r.get("name")), body_bold),
                Paragraph(_safe_xml_text(r.get("org_name")), body_style),
                Paragraph(_safe_xml_text(r.get("region")), body_style),
                Paragraph(_safe_xml_text(r.get("os")), body_style),
                Paragraph(_safe_xml_text(r.get("eol_date")), body_style),
                Paragraph(f"{r.get('days_overdue', 0)}d", body_style),
                Paragraph(f"<font color='{risk_color}'><b>{_safe_xml_text(r.get('risk_level'), 'MEDIUM')}</b></font>", body_style),
            ])

        eol_doc_table = Table(eol_table_content, colWidths=[120, 130, 95, 140, 85, 65, 75])
        eol_doc_table.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), header_bg),
                ("BOX", (0, 0), (-1, -1), 1, border_color),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [card_bg, light_bg]),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ])
        )
        story.append(eol_doc_table)
    else:
        story.append(Paragraph("✅ <b>No devices currently operating past End-of-Life date.</b>", body_style))

    story.append(PageBreak())

    # =======================================================================
    # PAGE 5: Patch Operations Details & Failure Triage
    # =======================================================================
    story.append(Paragraph("8. Patch Operations Details: Prioritized Remediation & Failure Triage", h2_style))

    # Table 1: Top 10 Servers with Max Pending Patches
    story.append(Paragraph("<b>Top 10 Servers with Max Pending Patches (Remediation Priority)</b>", body_bold))
    top_servers = data.sla.get("top_servers_pending_patches", [])[:10]
    if top_servers:
        srv_headers = [
            Paragraph("Server Name", header_cell_style),
            Paragraph("Organization", header_cell_style),
            Paragraph("Location", header_cell_style),
            Paragraph("OS Name", header_cell_style),
            Paragraph("Device Role", header_cell_style),
            Paragraph("Approved Patches", header_cell_style),
        ]
        srv_content = [srv_headers]
        for s in top_servers:
            srv_content.append([
                Paragraph(_safe_xml_text(s.get("name")), body_bold),
                Paragraph(_safe_xml_text(s.get("org_name")), body_style),
                Paragraph(_safe_xml_text(s.get("location")), body_style),
                Paragraph(_safe_xml_text(s.get("os_name")), body_style),
                Paragraph(_safe_xml_text(s.get("device_role"), "Server"), body_style),
                Paragraph(f"<font color='#CF222E'><b>{s.get('approved_patch_count', 0)}</b></font>", body_bold),
            ])
        srv_table = Table(srv_content, colWidths=[130, 130, 110, 140, 110, 85])
        srv_table.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), header_bg),
                ("BOX", (0, 0), (-1, -1), 1, border_color),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [card_bg, light_bg]),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ])
        )
        story.append(srv_table)
    else:
        story.append(Paragraph("✅ No servers with pending approved patches.", body_style))

    story.append(Spacer(1, 8))

    # Table 2: Top 10 Patches Pending on Max Servers
    story.append(Paragraph("<b>Top 10 Patches Pending on Max Servers (Fleet Blast Radius)</b>", body_bold))
    top_patches = data.sla.get("top_patches_pending_servers", [])[:10]
    if top_patches:
        patch_headers = [
            Paragraph("Patch Name", header_cell_style),
            Paragraph("Severity", header_cell_style),
            Paragraph("Category", header_cell_style),
            Paragraph("Pending Devices", header_cell_style),
            Paragraph("Release Date", header_cell_style),
        ]
        patch_content = [patch_headers]
        for p_item in top_patches:
            sev = _safe_xml_text(p_item.get("severity"), "IMPORTANT")
            s_col = "#CF222E" if "CRIT" in sev.upper() else "#D29922"
            patch_content.append([
                Paragraph(_safe_xml_text(p_item.get("patch_name")), body_bold),
                Paragraph(f"<font color='{s_col}'><b>{sev}</b></font>", body_style),
                Paragraph(_safe_xml_text(p_item.get("patch_category"), "OS Security Updates"), body_style),
                Paragraph(f"<b>{p_item.get('pending_device_count', 0)}</b>", body_style),
                Paragraph(_safe_xml_text(p_item.get("release_date")), body_style),
            ])
        pt_table = Table(patch_content, colWidths=[240, 100, 145, 110, 110])
        pt_table.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), header_bg),
                ("BOX", (0, 0), (-1, -1), 1, border_color),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [card_bg, light_bg]),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ])
        )
        story.append(pt_table)
    else:
        story.append(Paragraph("✅ No fleet-wide pending patches.", body_style))

    story.append(Spacer(1, 8))

    # Table 3: Patch Failures Triage
    story.append(Paragraph("<b>Patch Deployment Failure Triage</b>", body_bold))
    failed_rows = data.sla.get("failed_patches", [])[:15]
    if failed_rows:
        fail_headers = [
            Paragraph("Device Name", header_cell_style),
            Paragraph("Organization", header_cell_style),
            Paragraph("Failed Patch / KB", header_cell_style),
            Paragraph("Error Code", header_cell_style),
            Paragraph("Failed Date", header_cell_style),
            Paragraph("Attempts", header_cell_style),
        ]
        fail_content = [fail_headers]
        for f in failed_rows:
            fail_content.append([
                Paragraph(_safe_xml_text(f.get("device_name")), body_bold),
                Paragraph(_safe_xml_text(f.get("org_name")), body_style),
                Paragraph(_safe_xml_text(f.get("patch_name")), body_style),
                Paragraph(f"<font color='#CF222E'><b>{_safe_xml_text(f.get('error_code'), '0x80240020')}</b></font>", body_style),
                Paragraph(_safe_xml_text(f.get("failed_date")), body_style),
                Paragraph(str(f.get("attempts", 1)), body_style),
            ])
        fail_table = Table(fail_content, colWidths=[130, 130, 200, 95, 90, 60])
        fail_table.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), header_bg),
                ("BOX", (0, 0), (-1, -1), 1, border_color),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [card_bg, light_bg]),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ])
        )
        story.append(fail_table)
    else:
        story.append(Paragraph("✅ Zero patch deployment failures recorded.", body_style))

    story.append(PageBreak())

    # =======================================================================
    # PAGE 6: Organization Compliance Ledger
    # =======================================================================
    story.append(Paragraph("9. Organization Compliance & Fleet Health Ledger", h2_style))
    org_rows = data.org_table

    if org_rows:
        org_headers = [
            Paragraph("Organization Name", header_cell_style),
            Paragraph("Region", header_cell_style),
            Paragraph("Devices", header_cell_style),
            Paragraph("Online %", header_cell_style),
            Paragraph("Patch %", header_cell_style),
            Paragraph("OS %", header_cell_style),
            Paragraph("EOL Devs", header_cell_style),
            Paragraph("Status", header_cell_style),
        ]
        org_content = [org_headers]

        for org in org_rows[:35]:
            rag = org.get("rag", "RED")
            r_col = "#2EA043" if rag == "GREEN" else "#D29922" if rag == "AMBER" else "#CF222E"
            org_content.append([
                Paragraph(_safe_xml_text(org.get("org_name")), body_bold),
                Paragraph(_safe_xml_text(org.get("region")), body_style),
                Paragraph(str(org.get("device_count", 0)), body_style),
                Paragraph(f"{org.get('online_pct', 0.0):.1f}%", body_style),
                Paragraph(f"{org.get('patch_pct', 0.0):.1f}%", body_style),
                Paragraph(f"{org.get('os_pct', 0.0):.1f}%", body_style),
                Paragraph(str(org.get("eol_count", 0)), body_style),
                Paragraph(f"<font color='{r_col}'><b>{rag}</b></font>", body_style),
            ])

        org_doc_table = Table(org_content, colWidths=[160, 110, 60, 65, 65, 65, 75, 70])
        org_doc_table.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), header_bg),
                ("BOX", (0, 0), (-1, -1), 1, border_color),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [card_bg, light_bg]),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ])
        )
        story.append(org_doc_table)

    # Build PDF with themed canvas
    doc.build(story, canvasmaker=get_numbered_canvas_class(theme_mode))
    return buffer.getvalue()
