"""
Microsoft Intune Workstations Panel & 2-Column Workstation Overview Component.

Provides:
- build_workstation_column(ws_summary, ...): Right-hand column for the 2-column
  Executive Overview main page showing Intune snapshot freshness, KPIs, Patch Gauge,
  Windows Release/Build breakdown, and Update Ring distribution.
- build_intune_tab(ws_summary, server_patch_pct, ...): Dedicated MS Intune Workstations
  tab with dcc.Upload boxes for Intune Devices & Intune Patching CSV/XLSX,
  data/imports/ folder reload button, validation alerts, stale check-ins table,
  Hex Error triage, and NinjaOne Server vs. Intune Workstation coverage comparison.
"""

from __future__ import annotations

from typing import Any

import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import dash_table, dcc, html

from src.dashboard import charts, theme as T
from src.dashboard.components.kpi_cards import kpi_card


def _build_snapshot_banner(ws_summary: dict[str, Any]) -> dbc.Alert:
    """Prominent snapshot freshness & stale-file warning banner (never masquerades as live data)."""
    if not ws_summary or not ws_summary.get("has_data"):
        errs = ws_summary.get("errors") or [] if ws_summary else []
        if errs:
            return dbc.Alert(
                [html.Strong("⚠️ Intune Import Validation Error: "), html.Span(" | ".join(errs))],
                color="danger",
                className="mb-3 py-2",
                style={"fontSize": "0.84rem"},
            )
        return dbc.Alert(
            [
                html.Strong("📥 No Intune Workstation Snapshot Loaded: "),
                html.Span("Upload Intune Devices & Intune Patching CSV/XLSX in the MS Intune tab, or place them in data/imports/."),
            ],
            color="secondary",
            className="mb-3 py-2",
            style={"fontSize": "0.84rem"},
        )

    snap_label = ws_summary.get("snapshot_label", "Imported file")
    is_stale = bool(ws_summary.get("is_stale_file"))
    warn_days = ws_summary.get("stale_warning_days", 7)
    files_str = " & ".join(f for f in [ws_summary.get("devices_filename"), ws_summary.get("patching_filename")] if f)
    color = "warning" if is_stale else "info"
    prefix = f"⏳ STALE SNAPSHOT (>{warn_days}d): " if is_stale else "📸 Intune Snapshot: "

    return dbc.Alert(
        [
            html.Strong(prefix),
            html.Span(f"{snap_label}"),
            html.Span(f" — Files: {files_str}", style={"opacity": 0.85, "fontSize": "0.80rem"}) if files_str else None,
        ],
        color=color,
        className="mb-3 py-2",
        style={"fontSize": "0.84rem"},
    )


def _ring_bar_figure(ring_counts: dict[str, int], theme_mode: str = "light") -> go.Figure:
    p = T.get_theme_palette(theme_mode)
    if not ring_counts:
        return charts._empty_figure("No Intune Update Ring data", theme_mode=theme_mode)
    items = sorted(ring_counts.items(), key=lambda x: x[1], reverse=True)[:8]
    labels = [k for k, _ in reversed(items)]
    values = [v for _, v in reversed(items)]
    fig = go.Figure(
        go.Bar(
            y=labels,
            x=values,
            text=values,
            textposition="auto",
            orientation="h",
            marker=dict(color=T.ACCENT_BLUE),
        )
    )
    fig.update_layout(
        title="Workstations by Update Ring Policy",
        height=240,
        margin=dict(l=10, r=20, t=38, b=20),
        paper_bgcolor=p["bg_card"],
        plot_bgcolor=p["bg_card"],
        font=dict(color=p["text_primary"], size=11),
    )
    return fig


def _comparison_bar_figure(server_pct: float, ws_pct: float, theme_mode: str = "light") -> go.Figure:
    p = T.get_theme_palette(theme_mode)
    fig = go.Figure(
        go.Bar(
            x=["Servers (NinjaOne Live)", "Workstations (Intune Snapshot)"],
            y=[server_pct, ws_pct],
            text=[f"{server_pct:.1f}%", f"{ws_pct:.1f}%"],
            textposition="auto",
            marker=dict(color=[T.ACCENT_PURPLE, T.ACCENT_TEAL]),
        )
    )
    fig.update_layout(
        title="Patch Coverage: NinjaOne Servers vs. Intune Workstations",
        yaxis=dict(range=[0, 105], title="Coverage %"),
        height=250,
        margin=dict(l=20, r=20, t=42, b=25),
        paper_bgcolor=p["bg_card"],
        plot_bgcolor=p["bg_card"],
        font=dict(color=p["text_primary"], size=11),
    )
    return fig


def build_workstation_column(
    ws_summary: dict[str, Any],
    red_limit: float = 60.0,
    amber_limit: float = 90.0,
    green_target: float = 90.0,
    theme_mode: str = "light",
) -> dbc.Card:
    """Right-hand column for the 2-column Executive Overview main page (MS Intune Workstations)."""
    p = T.get_theme_palette(theme_mode)
    ws = ws_summary or {}
    total_ws = ws.get("total_workstations", 0)
    online_ws = ws.get("online_workstations", 0)
    stale_ws = ws.get("stale_checkins", 0)
    patch_pct = ws.get("patch_coverage_pct", 0.0)
    eol_ws = ws.get("eol_count", 0)

    ws_os_counts = (ws.get("os") or {}).get("windows_version_counts", {})
    ws_ring_counts = ws.get("ring_counts", {})

    gauge_fig = charts.patch_gauge(
        patch_pct,
        red_limit=red_limit,
        amber_limit=amber_limit,
        green_target=green_target,
        theme_mode=theme_mode,
    )
    gauge_fig.update_layout(title="Workstation Patch Coverage (Intune)")
    win_fig = charts.windows_os_donut(ws_os_counts, theme_mode=theme_mode)
    ring_fig = _ring_bar_figure(ws_ring_counts, theme_mode=theme_mode)

    return dbc.Card(
        [
            dbc.CardHeader(
                html.Span([
                    html.Span("💻 ", style={"marginRight": "6px"}),
                    html.Span("Workstations — MS Intune Snapshot", style={**T.FONT_SECTION_TITLE, "color": p["text_primary"]}),
                ]),
                style={"backgroundColor": p["bg_card"], "borderBottom": f"1px solid {p['border']}"},
            ),
            dbc.CardBody(
                [
                    _build_snapshot_banner(ws),
                    dbc.Row(
                        [
                            dbc.Col(kpi_card(str(total_ws), "Workstations", "💻", T.ACCENT_BLUE, f"{online_ws} active", theme_mode=theme_mode), xs=6, md=3),
                            dbc.Col(kpi_card(f"{patch_pct:.1f}%", "Patch Coverage", "🩹", T.RAG_GREEN if patch_pct >= green_target else T.RAG_AMBER if patch_pct > red_limit else T.RAG_RED, f"{ws.get('compliant_count', 0)} up to date", theme_mode=theme_mode), xs=6, md=3),
                            dbc.Col(kpi_card(str(stale_ws), "Stale Check-ins", "⏳", T.RAG_AMBER if stale_ws > 0 else T.RAG_GREEN, f">{ws.get('stale_warning_days', 14)}d", theme_mode=theme_mode), xs=6, md=3),
                            dbc.Col(kpi_card(str(eol_ws), "EOL Builds", "⚠️", T.RAG_RED if eol_ws > 0 else T.RAG_GREEN, f"OS Comp: {(ws.get('os') or {}).get('os_compliance_pct', 100.0):.1f}%", theme_mode=theme_mode), xs=6, md=3),
                        ],
                        className="g-2 mb-3",
                    ),
                    dcc.Graph(figure=gauge_fig, config={"displayModeBar": False}, style={"height": "230px"}),
                    dbc.Row(
                        [
                            dbc.Col(dcc.Graph(figure=win_fig, config={"displayModeBar": False}, style={"height": "240px"}), md=6),
                            dbc.Col(dcc.Graph(figure=ring_fig, config={"displayModeBar": False}, style={"height": "240px"}), md=6),
                        ],
                        className="g-2 mt-2",
                    ),
                ],
                style={"backgroundColor": p["bg_card"], "padding": "12px"},
            ),
        ],
        style={"backgroundColor": p["bg_card"], "border": f"1px solid {p['border']}", "borderRadius": "8px", "height": "100%"},
    )


def build_intune_tab(
    ws_summary: dict[str, Any],
    server_patch_pct: float = 0.0,
    theme_mode: str = "light",
) -> html.Div:
    """Full MS Intune Workstations tab with dcc.Upload boxes, folder reload, tables, and NinjaOne comparison."""
    p = T.get_theme_palette(theme_mode)
    ws = ws_summary or {}
    rows = ws.get("rows", [])
    stale_rows = [r for r in rows if r.get("is_stale_checkin")]
    error_rows = ws.get("error_rows", [])
    ws_pct = ws.get("patch_coverage_pct", 0.0)

    upload_style = {
        "width": "100%",
        "height": "66px",
        "lineHeight": "66px",
        "borderWidth": "1px",
        "borderStyle": "dashed",
        "borderRadius": "8px",
        "textAlign": "center",
        "cursor": "pointer",
        "borderColor": T.ACCENT_BLUE,
        "color": p["text_primary"],
        "fontSize": "0.84rem",
    }

    return html.Div(
        [
            _build_snapshot_banner(ws),

            # Upload & Folder Import Controls
            dbc.Card(
                [
                    dbc.CardHeader(
                        dbc.Row(
                            [
                                dbc.Col(html.Span("📤 Import MS Intune CSV / XLSX Exports (Workstations Only)", style={**T.FONT_SECTION_TITLE, "color": p["text_primary"]}), md=8),
                                dbc.Col(
                                    html.Div(
                                        [
                                            dbc.Button("🔄 Reload data/imports/", id="intune-reload-folder-btn", color="primary", size="sm", className="me-2"),
                                            dbc.Button("🗑️ Clear Import", id="intune-clear-btn", color="secondary", outline=True, size="sm"),
                                        ],
                                        style={"textAlign": "right"},
                                    ),
                                    md=4,
                                ),
                            ],
                            align="center",
                        ),
                        style={"backgroundColor": p["bg_card"], "borderBottom": f"1px solid {p['border']}"},
                    ),
                    dbc.CardBody(
                        [
                            dbc.Row(
                                [
                                    dbc.Col(
                                        [
                                            html.Div("1. Intune Devices (.csv / .xlsx)", style={"fontWeight": "600", "fontSize": "0.82rem", "marginBottom": "4px", "color": p["text_secondary"]}),
                                            dcc.Upload(
                                                id="upload-intune-devices",
                                                children=html.Div(["Drag & Drop or ", html.B("Select Intune Devices.csv / .xlsx")]),
                                                style=upload_style,
                                                multiple=False,
                                            ),
                                        ],
                                        md=6,
                                    ),
                                    dbc.Col(
                                        [
                                            html.Div("2. Intune Patching (.csv / .xlsx)", style={"fontWeight": "600", "fontSize": "0.82rem", "marginBottom": "4px", "color": p["text_secondary"]}),
                                            dcc.Upload(
                                                id="upload-intune-patching",
                                                children=html.Div(["Drag & Drop or ", html.B("Select Intune Patching.csv / .xlsx")]),
                                                style=upload_style,
                                                multiple=False,
                                            ),
                                        ],
                                        md=6,
                                    ),
                                ],
                                className="g-3",
                            ),
                            html.Div(id="intune-upload-feedback", className="mt-2"),
                        ],
                        style={"backgroundColor": p["bg_card"]},
                    ),
                ],
                className="mb-4",
                style={"backgroundColor": p["bg_card"], "border": f"1px solid {p['border']}"},
            ),

            # NinjaOne Servers vs Intune Workstations Comparison + Stale Check-ins
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(dcc.Graph(figure=_comparison_bar_figure(server_pct=server_patch_pct, ws_pct=ws_pct, theme_mode=theme_mode), config={"displayModeBar": False})),
                            style={"backgroundColor": p["bg_card"], "border": f"1px solid {p['border']}"},
                        ),
                        lg=6,
                        className="mb-3",
                    ),
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader(html.Span(f"⏳ Stale Check-ins & Hex Error Triage ({len(stale_rows) + len(error_rows)})", style={**T.FONT_SECTION_TITLE, "color": p["text_primary"]}), style={"backgroundColor": p["bg_card"]}),
                                dbc.CardBody(
                                    dash_table.DataTable(
                                        columns=[
                                            {"name": "Device", "id": "device_name"},
                                            {"name": "Country", "id": "country"},
                                            {"name": "Status", "id": "update_status"},
                                            {"name": "Hex Error", "id": "hex_error_code"},
                                            {"name": "Last Check-in", "id": "last_check_in"},
                                        ],
                                        data=(error_rows + stale_rows)[:25],
                                        page_size=6,
                                        style_table={"overflowX": "auto"},
                                        style_cell={"backgroundColor": p["bg_card"], "color": p["text_primary"], "fontSize": "0.78rem", "textAlign": "left", "padding": "6px"},
                                        style_header={"backgroundColor": p["bg_card_hover"], "color": p["text_primary"], "fontWeight": "600"},
                                    ) if (error_rows or stale_rows) else html.Div("✅ No stale check-ins or Hex Error codes found.", style={"color": T.RAG_GREEN, "fontSize": "0.86rem"}),
                                    style={"backgroundColor": p["bg_card"]},
                                ),
                            ],
                            style={"backgroundColor": p["bg_card"], "border": f"1px solid {p['border']}", "height": "100%"},
                        ),
                        lg=6,
                        className="mb-3",
                    ),
                ],
                className="g-3 mb-4",
            ),

            # Full Intune Workstations Ledger
            dbc.Card(
                [
                    dbc.CardHeader(html.Span(f"📋 Intune Workstations Compliance Ledger ({len(rows)} devices)", style={**T.FONT_SECTION_TITLE, "color": p["text_primary"]}), style={"backgroundColor": p["bg_card"]}),
                    dbc.CardBody(
                        dash_table.DataTable(
                            id="intune-workstations-table",
                            columns=[
                                {"name": "Device Name", "id": "device_name"},
                                {"name": "User UPN", "id": "primary_user_upn"},
                                {"name": "Country", "id": "country"},
                                {"name": "Region", "id": "region"},
                                {"name": "OS / Build", "id": "os_name"},
                                {"name": "Update Status", "id": "update_status"},
                                {"name": "Installed Release", "id": "installed_release"},
                                {"name": "Target Release", "id": "target_release"},
                                {"name": "Autopatch Group", "id": "autopatch_group"},
                                {"name": "Last Check-in", "id": "last_check_in"},
                            ],
                            data=rows,
                            filter_action="native",
                            sort_action="native",
                            page_size=15,
                            style_table={"overflowX": "auto"},
                            style_cell={"backgroundColor": p["bg_card"], "color": p["text_primary"], "fontSize": "0.78rem", "textAlign": "left", "padding": "6px"},
                            style_header={"backgroundColor": p["bg_card_hover"], "color": p["text_primary"], "fontWeight": "600"},
                        ),
                        style={"backgroundColor": p["bg_card"]},
                    ),
                ],
                style={"backgroundColor": p["bg_card"], "border": f"1px solid {p['border']}"},
            ),
        ]
    )
