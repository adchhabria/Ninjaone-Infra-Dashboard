"""
NinjaOne Dashboard — Application Entry Point.

Usage:
    # Default (automatically connects to live NinjaOne if credentials configured, or runs in Demo Mode):
    python src/dashboard/app.py

    # Explicit Demo mode:
    python src/dashboard/app.py --demo

    # Custom port:
    python src/dashboard/app.py --port 8050
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import threading
import time

from datetime import datetime
import dash
import dash_bootstrap_components as dbc
from flask import render_template_string, request, Response
from rich.console import Console

# Ensure project root is on sys.path when running directly or frozen
if getattr(sys, "frozen", False):
    _root_dir = sys._MEIPASS
else:
    _root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _root_dir not in sys.path:
    sys.path.insert(0, _root_dir)

from src.dashboard import theme as T
from src.dashboard.callbacks import register_callbacks
from src.dashboard.layout import build_layout, CUSTOM_CSS
from src.metrics.data_provider import coordinator
from src.reporting.html_export import generate_html_report

console = Console()


# ---------------------------------------------------------------------------
# Background Browser Watchdog & Auto-Shutdown Monitor
# ---------------------------------------------------------------------------

class BrowserWatchdog:
    """
    Monitors active dashboard browser sessions via heartbeat pings.
    If enabled (ENABLE_BROWSER_WATCHDOG=1), automatically terminates
    the background desktop process after extended inactivity (30 minutes without heartbeats).
    Does NOT terminate on temporary pagehide or browser tab-snooze events.
    """
    def __init__(self, timeout_sec: float = 1800.0, startup_grace_sec: float = 600.0):
        self.timeout_sec = timeout_sec
        self.startup_grace_sec = startup_grace_sec
        self.start_time = time.time()
        self.last_heartbeat = 0.0
        self.has_connected = False
        self.unload_requested_at = 0.0
        self._lock = threading.Lock()
        self._started = False

    def ping(self):
        with self._lock:
            self.last_heartbeat = time.time()
            self.has_connected = True
            self.unload_requested_at = 0.0

    def mark_unload(self):
        with self._lock:
            self.unload_requested_at = time.time()

    def start_if_enabled(self):
        if self._started:
            return
        if os.getenv("ENABLE_BROWSER_WATCHDOG") != "1":
            return
        self._started = True
        t = threading.Thread(target=self._monitor_loop, daemon=True, name="BrowserWatchdog")
        t.start()

    def _monitor_loop(self):
        while True:
            time.sleep(5.0)
            now = time.time()
            with self._lock:
                # 1. Tab explicit close signal: only exit if no fresh heartbeat arrives for 60 seconds
                # (Prevents instant death when Chrome/Edge snoozes background tabs or reloads)
                if self.unload_requested_at > 0 and (now - self.unload_requested_at > 60.0):
                    if self.last_heartbeat < self.unload_requested_at:
                        console.log("[yellow]Dashboard browser closed (no activity for 60s). Ending process...[/yellow]")
                        os._exit(0)

                # 2. Heartbeat timeout (no pings received for 30 minutes)
                if self.has_connected:
                    if (now - self.last_heartbeat) > self.timeout_sec:
                        console.log("[yellow]Dashboard browser disconnected (heartbeat timed out after 30 min). Ending process...[/yellow]")
                        os._exit(0)
                else:
                    # Initial grace period waiting for user's browser to launch (10 min)
                    if (now - self.start_time) > self.startup_grace_sec:
                        console.log("[yellow]No browser connected within startup window. Ending background process...[/yellow]")
                        os._exit(0)


watchdog = BrowserWatchdog()


# ---------------------------------------------------------------------------
# App Factory
# ---------------------------------------------------------------------------

def create_app(get_data_fn=None) -> dash.Dash:
    """
    Create and configure the Dash application.
    """
    if get_data_fn is None:
        get_data_fn = coordinator.get_dashboard_data

    app = dash.Dash(
        __name__,
        external_stylesheets=[
            dbc.themes.DARKLY,
            "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap",
        ],
        title="Ninjaone Infra Dashboard",
        suppress_callback_exceptions=True,
        meta_tags=[
            {"name": "viewport", "content": "width=device-width, initial-scale=1"},
        ],
    )

    app.index_string = f"""<!DOCTYPE html>
<html>
    <head>
        {{%metas%}}
        <title>{{%title%}}</title>
        {{%favicon%}}
        {{%css%}}
        <style>
{CUSTOM_CSS}
        </style>
    </head>
    <body>
        {{%app_entry%}}
        <footer>
            {{%config%}}
            {{%scripts%}}
            {{%renderer%}}
        </footer>
        <script>
            // Client-side Heartbeat & Auto-Shutdown beacon
            (function() {{
                function pingHeartbeat() {{
                    try {{
                        fetch('/api/heartbeat', {{ method: 'POST', keepalive: true }}).catch(function(){{}});
                    }} catch(e) {{}}
                }}
                // Ping immediately on load, then every 3 seconds
                pingHeartbeat();
                setInterval(pingHeartbeat, 3000);

                // Ping immediately when user switches back to tab or focuses window
                document.addEventListener('visibilitychange', function() {{
                    if (document.visibilityState === 'visible') {{
                        pingHeartbeat();
                    }}
                }});
                window.addEventListener('focus', pingHeartbeat);

                // Notify server immediately on close or navigate away
                function notifyClose() {{
                    try {{
                        if (navigator.sendBeacon) {{
                            navigator.sendBeacon('/api/heartbeat-close', '');
                        }} else {{
                            fetch('/api/heartbeat-close', {{ method: 'POST', keepalive: true }}).catch(function(){{}});
                        }}
                    }} catch(e) {{}}
                }}
                window.addEventListener('beforeunload', notifyClose);
            }})();
        </script>
    </body>
</html>"""

    # -----------------------------------------------------------------------
    # Browser Heartbeat & Auto-Shutdown Endpoints
    # -----------------------------------------------------------------------
    @app.server.route("/api/heartbeat", methods=["GET", "POST"])
    def api_heartbeat():
        watchdog.ping()
        return ("OK", 200)

    @app.server.route("/api/heartbeat-close", methods=["GET", "POST"])
    def api_heartbeat_close():
        watchdog.mark_unload()
        return ("OK", 200)

    # Start watchdog monitoring if enabled
    watchdog.start_if_enabled()

    # -----------------------------------------------------------------------
    # OAuth 2.0 PKCE Callback Endpoint (Supports /oauth/callback and /callback)
    # -----------------------------------------------------------------------
    @app.server.route("/oauth/callback")
    @app.server.route("/callback")
    def oauth_callback():
        code = request.args.get("code")
        state = request.args.get("state")
        error = request.args.get("error")
        error_description = request.args.get("error_description", "")

        if error:
            html_content = """
            <!DOCTYPE html>
            <html>
            <head>
                <title>NinjaOne Login Failed</title>
                <style>
                    body { font-family: 'Segoe UI', sans-serif; background: #0D1117; color: #E6EDF3; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
                    .card { background: #161B22; border: 1px solid #F44336; border-radius: 10px; padding: 30px; text-align: center; max-width: 480px; box-shadow: 0 8px 24px rgba(0,0,0,0.5); }
                    h2 { color: #F44336; margin-top: 0; }
                    p { font-size: 0.9rem; color: #8B949E; line-height: 1.5; }
                    a { color: #2F81F7; text-decoration: none; font-weight: bold; }
                </style>
            </head>
            <body>
                <div class="card">
                    <h2>❌ Authorization Cancelled or Failed</h2>
                    <p><b>{{ error }}</b>: {{ error_description }}</p>
                    <p style="margin-top: 20px;"><a href="/">⬅ Return to Dashboard</a></p>
                </div>
            </body>
            </html>
            """
            return render_template_string(html_content, error=error, error_description=error_description), 400

        if not code or not state:
            return "Missing authorization code or state parameter", 400

        success, msg = coordinator.complete_pkce_login(code, state)
        if success:
            html_content = """
            <!DOCTYPE html>
            <html>
            <head>
                <title>NinjaOne Authenticated</title>
                <meta http-equiv="refresh" content="2; url=/" />
                <style>
                    body { font-family: 'Segoe UI', sans-serif; background: #0D1117; color: #E6EDF3; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
                    .card { background: #161B22; border: 1px solid #00C853; border-radius: 12px; padding: 36px; text-align: center; max-width: 480px; box-shadow: 0 8px 24px rgba(0,0,0,0.5); }
                    h2 { color: #00C853; margin-top: 0; }
                    .spinner { border: 4px solid rgba(255,255,255,0.1); width: 36px; height: 36px; border-radius: 50%; border-left-color: #2F81F7; animation: spin 1s linear infinite; margin: 20px auto; }
                    @keyframes spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }
                    p { font-size: 0.9rem; color: #8B949E; }
                    a { color: #2F81F7; text-decoration: none; font-weight: bold; }
                </style>
            </head>
            <body>
                <div class="card">
                    <h2>✅ Sign-In Successful!</h2>
                    <p>Authenticated with NinjaOne via OAuth 2.0 PKCE.</p>
                    <div class="spinner"></div>
                    <p style="font-size: 0.85rem; color: #8B949E;">Redirecting to your live dashboard in 2 seconds...</p>
                    <p style="margin-top: 15px;"><a href="/">Click here if not redirected automatically</a></p>
                </div>
            </body>
            </html>
            """
            return render_template_string(html_content)
        else:
            html_content = """
            <!DOCTYPE html>
            <html>
            <head>
                <title>NinjaOne Authentication Error</title>
                <style>
                    body { font-family: 'Segoe UI', sans-serif; background: #0D1117; color: #E6EDF3; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
                    .card { background: #161B22; border: 1px solid #F44336; border-radius: 10px; padding: 30px; text-align: center; max-width: 480px; box-shadow: 0 8px 24px rgba(0,0,0,0.5); }
                    h2 { color: #F44336; margin-top: 0; }
                    p { font-size: 0.9rem; color: #8B949E; line-height: 1.5; }
                    a { color: #2F81F7; text-decoration: none; font-weight: bold; }
                </style>
            </head>
            <body>
                <div class="card">
                    <h2>❌ Authentication Error</h2>
                    <p>{{ msg }}</p>
                    <p style="margin-top: 20px;"><a href="/">⬅ Return to Dashboard</a></p>
                </div>
            </body>
            </html>
            """
            return render_template_string(html_content, msg=msg), 400

    # -----------------------------------------------------------------------
    # -----------------------------------------------------------------------
    # Direct Report Download Endpoints (Supports filter query parameters)
    # -----------------------------------------------------------------------
    def _get_filtered_data_from_request():
        org_id = request.args.get("org_id")
        if org_id not in [None, "", "all", "None"]:
            try:
                org_id = int(org_id)
            except ValueError:
                org_id = None
        else:
            org_id = None

        region = request.args.get("region")
        if region in [None, "", "all", "Global / All", "None"]:
            region = None

        location = request.args.get("location")
        if location in [None, "", "all", "All Locations", "None"]:
            location = None

        os_family = request.args.get("os_family")
        if os_family in [None, "", "all", "All OS Families", "None"]:
            os_family = None

        patch_type = request.args.get("patch_type", "both")
        if patch_type not in ["both", "os", "software"]:
            patch_type = "both"

        try:
            p_red = float(request.args.get("patch_red", 60.0))
        except (ValueError, TypeError):
            p_red = 60.0

        try:
            p_amber = float(request.args.get("patch_amber", 90.0))
        except (ValueError, TypeError):
            p_amber = 90.0

        try:
            p_green = float(request.args.get("patch_green", 90.0))
        except (ValueError, TypeError):
            p_green = 90.0

        return get_data_fn(
            active_org_id=org_id,
            active_region=region,
            active_location=location,
            active_os_family=os_family,
            active_patch_type=patch_type,
            patch_red=p_red,
            patch_amber=p_amber,
            patch_green=p_green,
        )

    @app.server.route("/download/pdf")
    def download_pdf_endpoint():
        try:
            from src.metrics.pdf_export import generate_pdf_report
            data = _get_filtered_data_from_request()
            theme_mode = request.args.get("theme", "dark")
            pdf_bytes = generate_pdf_report(data, theme_mode=theme_mode)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            scope = re.sub(r'[^a-zA-Z0-9]+', '_', data.active_filter_label or 'Global_Overview').strip('_') or 'Global_Overview'
            return Response(
                pdf_bytes,
                mimetype="application/pdf",
                headers={"Content-Disposition": f"attachment; filename=NinjaOne_Executive_Compliance_Audit_{scope}_{ts}.pdf"},
            )
        except Exception as e:
            console.log(f"[red]Error in /download/pdf: {e}[/red]")
            return Response(f"Error generating PDF: {e}", status=500, mimetype="text/plain")

    @app.server.route("/download/excel")
    def download_excel_endpoint():
        try:
            from src.metrics.excel_export import generate_excel_workbook
            data = _get_filtered_data_from_request()
            excel_bytes = generate_excel_workbook(data)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            scope = re.sub(r'[^a-zA-Z0-9]+', '_', data.active_filter_label or 'Global_Overview').strip('_') or 'Global_Overview'
            return Response(
                excel_bytes,
                mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": f"attachment; filename=NinjaOne_Compliance_Audit_{scope}_{ts}.xlsx"},
            )
        except Exception as e:
            console.log(f"[red]Error in /download/excel: {e}[/red]")
            return Response(f"Error generating Excel: {e}", status=500, mimetype="text/plain")

    @app.server.route("/download/html")
    def download_html_endpoint():
        try:
            data = _get_filtered_data_from_request()
            theme_mode = request.args.get("theme", "dark")
            html_text = generate_html_report(
                data,
                patch_red=data.patch_red,
                patch_amber=data.patch_amber,
                patch_green=data.patch_green,
                theme_mode=theme_mode,
            )
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            scope = re.sub(r'[^a-zA-Z0-9]+', '_', data.active_filter_label or 'Global_Overview').strip('_') or 'Global_Overview'
            return Response(
                html_text,
                mimetype="text/html",
                headers={"Content-Disposition": f"attachment; filename=NinjaOne_Executive_Report_{scope}_{ts}.html"},
            )
        except Exception as e:
            console.log(f"[red]Error in /download/html: {e}[/red]")
            return Response(f"Error generating HTML: {e}", status=500, mimetype="text/plain")

    @app.server.route("/view")
    @app.server.route("/share")
    def view_html_endpoint():
        try:
            data = _get_filtered_data_from_request()
            theme_mode = request.args.get("theme", "light")
            html_text = generate_html_report(
                data,
                patch_red=data.patch_red,
                patch_amber=data.patch_amber,
                patch_green=data.patch_green,
                theme_mode=theme_mode,
            )
            return Response(html_text, mimetype="text/html")
        except Exception as e:
            console.log(f"[red]Error in /view: {e}[/red]")
            return Response(f"Error viewing dashboard: {e}", status=500, mimetype="text/plain")

    def serve_layout():
        data = get_data_fn(
            active_org_id=None,
            active_region="Global / All",
            active_location="All Locations",
            active_os_family="All OS Families",
            active_patch_type="both",
        )
        return build_layout(data, theme_mode="light")

    app.layout = serve_layout
    register_callbacks(app, get_data_fn)
    return app


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="NinjaOne IT Compliance Dashboard")
    parser.add_argument("--demo", action="store_true", help="Force demo mode with sample dataset")
    parser.add_argument("--port", type=int, default=int(os.getenv("DASH_PORT", 8050)))
    parser.add_argument("--host", type=str, default=os.getenv("DASH_HOST", "127.0.0.1"))
    parser.add_argument("--debug", action="store_true",
                        default=os.getenv("DASH_DEBUG", "false").lower() == "true")
    args = parser.parse_args()

    console.print("\n[bold cyan]NinjaOne IT Compliance & Infrastructure Dashboard[/bold cyan]")
    console.print("=" * 60)

    if args.demo:
        os.environ["DEMO_MODE"] = "true"
        console.print("[yellow]>> Demo Mode Active -- Full interactive mock infrastructure dataset[/yellow]")
    else:
        if coordinator.is_live:
            method_str = "PKCE Browser Login" if coordinator.auth_method == "pkce" else "Client Credentials"
            console.print(f"[green]>> Live Mode Active ({method_str}) -- Connected to NinjaOne ({coordinator.base_url})[/green]")
        else:
            console.print("[yellow]>> Starting in Demo Mode (Connect anytime via Sign In button)[/yellow]")

    app = create_app(coordinator.get_dashboard_data)

    console.print(f"\n[bold green]Dashboard live at:[/bold green] http://{args.host}:{args.port}")
    console.print("[dim]Press Ctrl+C to exit.[/dim]\n")

    app.run(debug=args.debug, port=args.port, host=args.host)


if __name__ == "__main__":
    main()
