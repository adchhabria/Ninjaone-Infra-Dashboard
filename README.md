# NinjaOne Infra Dashboard & Unified Patch Toolkit ⚡

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Dash](https://img.shields.io/badge/Dash-2.16+-00D8FF.svg)](https://dash.plotly.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Release](https://img.shields.io/badge/Release-v1.0.24-brightgreen.svg)](https://github.com/adchhabria/Ninjaone-Infra-Dashboard/releases)
[![Tests](https://img.shields.io/badge/tests-114%20passed-success.svg)](tests/)

An enterprise-grade infrastructure intelligence, patch compliance, and audit reporting toolkit for **NinjaOne RMM**. Built for MSPs, IT infrastructure teams, and compliance auditors to monitor multi-tenant fleet health, Windows & Linux patch coverage, OS End-of-Life (EOL) risk, and SLA backlogs in real time—delivered as a single standalone Windows executable or Python web app.

---

## 🖥️ Dashboard Preview

![NinjaOne Infra Dashboard Executive Overview](./docs/dashboard-preview.png)

---

## ❗ The Problem Statement

In many IT operations and MSP environments, compliance reporting around **NinjaOne RMM** is still a manual workflow:
* Engineers export raw device, patch, and OS inventories from NinjaOne into CSVs.
* Teams spend hours every patching cycle cleaning spreadsheets, cross-referencing End-of-Life (EOL) OS dates, calculating per-organization patch coverage in Excel, and formatting charts for leadership.
* By the time an Excel report is emailed, the data is already stale, multi-tenant slicing (by Organization, Country, OS Family, or Device Role) requires rebuilding pivot tables, and human formula errors risk inaccurate compliance sign-offs.

---

## ✅ The Solution

**NinjaOne Infra Dashboard & Unified Patch Toolkit** replaces manual spreadsheet assembly with an **automated, NinjaOne REST API–connected** reporting engine built with security and audit integrity by design:

* **Direct NinjaOne API Integration**: Authenticates via interactive **OAuth 2.0 PKCE** (browser login, no Client Secret needed) or **OAuth 2.0 Client Credentials** (M2M), pulling Organizations, Devices, Roles, Activities, OS Patches (including Linux approved OS patches), and 3rd-Party Software Patches in parallel.
* **Security-Hardened Local Execution**:
  * **Localhost-Only Binding (`127.0.0.1`)**: Listens strictly on loopback by default so unauthenticated network peers cannot access your compliance data.
  * **SSTI-Hardened OAuth Callback**: `/callback` and `/oauth/callback` pass parameters as auto-escaped Jinja2 template variables rather than formatting URL strings.
  * **No Silent Mock Fallback**: If a live NinjaOne query fails, the dashboard displays a prominent **Error** or **Stale Cached Live Data** banner instead of silently substituting sample data—ensuring demo numbers can never pass as real compliance data.
  * **Checksum-Verified Release Updates**: Unattended `git pull` on startup is disabled; optional in-app updates pull only from tagged GitHub Releases and verify SHA-256 checksums before staging.

---

## 📐 Architecture & The Approach

![NinjaOne Toolkit Architecture](./ninjaone-management-dashboard-toolkit.svg)

<p align="center">
  <b><a href="./ninjaone-architecture-showcase.html">🌐 Open Interactive Architecture Showcase (HTML)</a></b>
</p>

### How the Pipeline Works
1. **Parallel API Ingestion (`src/api/`)**: Fetches organizations, detailed devices, roles, 30-day activities, pending/failed/rejected OS & software patches, `/v2/queries/os-patches?status=APPROVED`, and `INSTALLED` patch counts concurrently with retry/backoff.
2. **TTL & Stale Cache Layer (`src/cache/`)**: Caches raw API payloads in memory and local disk for fast startup, tagging stale responses transparently when offline or refreshing in the background.
3. **Pydantic Normalization & Metrics Engine (`src/metrics/`)**: Validates NinjaOne `camelCase` payloads into typed `Device` and `Organization` models, classifies OS families (Windows, Linux, macOS), evaluates Approaching-EOL (Amber) vs. Expired-EOL (Red) lifecycles, and computes sub-millisecond multi-slicer aggregations across any combination of filters.
4. **Interactive UI & Multi-Format Audit Exports (`src/dashboard/`, `src/reporting/`)**: Renders 3 focused workspaces in Dash/Plotly (Light & Dark themes) and exports filter-aware **Interactive HTML**, **Vector PDF** (with non-blocking timeout fallback), and **6-Sheet Formatted Excel** workbooks.

---

## 📈 Business Impact

| Area | Before (Manual NinjaOne + Excel) | After (NinjaOne Infra Dashboard) |
| :--- | :--- | :--- |
| **Reporting Time** | Hours of manual CSV exports, VLOOKUPs, and chart formatting per cycle | **Seconds** — live API refresh and 1-click HTML/PDF/Excel exports |
| **Multi-Tenant Slicing** | Separate spreadsheets or manual pivot-table rebuilds per client/country | **Instant** multi-select filtering by Organization, Country, OS, Role & Patch Scope |
| **Audit Accuracy** | Risk of stale spreadsheets or formula drift | **Verified** live/stale provenance banners and automated unit-tested metrics |
| **EOL & Failure Triage** | Hidden in raw OS build numbers and buried activity logs | **Immediate** Amber (Approaching EOL) vs. Red (Expired) audit & failure triage |
| **Deployment Friction** | Requires Python/Excel macros on each engineer's machine | **Zero-install** single `Ninjaone-Infra-Dashboard.exe` (108 MB) |

---

## ⚡ Key Highlights

* **⏱️ Standalone Windows Executable**: Ships as `Ninjaone-Infra-Dashboard.exe` with bundled UCRT/VC++ runtimes—double-click to launch with zero Python setup.
* **🛑 Browser-Close Watchdog**: Automatically shuts down the local server and frees port `8050` when you close the browser tab.
* **🎯 Windows & Linux Patch Coverage**: Evaluates Windows Cumulative/Security updates (with optional selective KB targeting in Settings) alongside Linux approved OS patch counts (`0` = Compliant, `>= 1` = Non-Compliant).
* **🎛️ Single-Row Multi-Dimensional Filter Bar**: Filter dynamically by **Organization**, **Country / Location**, **OS Family**, **Device Role**, and **Patch Scope** (`Both`, `OS Only`, `Software Only`), plus clickable **World Map** region drill-down.
* **📊 3 Focused Workspaces**:
  * **Executive Overview**: 5 centered KPI cards (*Total Servers*, *Devices Online*, *Devices Offline*, *Patch Coverage*, *EOL Devices*), Interactive World Map, Windows/Linux OS & Patch Breakdown donuts, Multi-Cloud Server Hosting, Speedometer Gauge & Rolling 12-Month YTD Trend, OS EOL Lifecycle Audit, and Organization Compliance Scorecard.
  * **Patch Operations Details**: Top 10 Servers with Pending Updates, Top 10 Pending Updates, and Patch Deployment Failure Triage.
  * **Reports & Excel Export**: Theme-aware Interactive HTML, multi-page Vector PDF, and 6-sheet Excel workbooks matching your active filters.
* **🌗 Light & Dark Themes**: Persisted across dashboard tabs, Settings modal, and exported HTML/PDF reports.

---

## 💬 Reviews & Community Feedback

Built and hardened through real-world MSP & IT infrastructure compliance workflows. If you use this toolkit in your environment, we welcome your feedback, feature requests, and field reviews:
* **Share a Review or Use Case**: [GitHub Discussions](https://github.com/adchhabria/Ninjaone-Infra-Dashboard/discussions)
* **Report a Bug or Request an Enhancement**: [GitHub Issues](https://github.com/adchhabria/Ninjaone-Infra-Dashboard/issues)

---

## 🚀 Quick Start

### Option 1: Standalone Binary (Windows)
1. Download the latest `Ninjaone-Infra-Dashboard.exe` from [Releases](https://github.com/adchhabria/Ninjaone-Infra-Dashboard/releases).
2. Double-click to launch — your default browser opens automatically to `http://127.0.0.1:8050`.
3. Closing the browser tab cleanly shuts down the background process.

### Option 2: Run from Source
```bash
git clone https://github.com/adchhabria/Ninjaone-Infra-Dashboard.git
cd Ninjaone-Infra-Dashboard
python -m venv venv && .\venv\Scripts\activate
pip install -r requirements.txt

# Run in Interactive Demo Mode (No API keys required)
python -m src.dashboard.app --demo
```
Open **[http://127.0.0.1:8050](http://127.0.0.1:8050)** in your browser.

---

## ⚙️ NinjaOne Connection

Configure credentials via **⚙️ Settings** or **🔐 Sign In to NinjaOne** (OAuth 2.0 PKCE) in the header, or create a `.env` file (never commit `.env`):

```ini
NINJA_BASE_URL=https://app.ninjarmm.com  # or https://eu.ninjarmm.com, https://oc.ninjarmm.com
NINJA_CLIENT_ID=your_client_id
NINJA_CLIENT_SECRET=your_client_secret
```

*Required API Scopes: `monitoring`, `management` (`control` optional).*

---

## 📂 Project Structure

```
ninjaone-dashboard/
├── docs/
│   └── dashboard-preview.png          # Live dashboard preview screenshot
├── scripts/
│   ├── build_single_exe.py            # Standalone single .exe PyInstaller packager
│   ├── export_pdf.py                  # Vector PDF generation utility
│   ├── generate_sample_data.py        # Demo dataset generator
│   └── version_info.txt               # Windows PE version metadata
├── src/
│   ├── api/                           # NinjaOne REST client, PKCE auth, devices, patches, models
│   ├── cache/                         # Memory & disk TTL cache
│   ├── dashboard/                     # Dash app, callbacks, charts, themes, UI components
│   ├── metrics/                       # Aggregator, OS EOL, patch compliance, SLA, PDF & Excel export
│   ├── reporting/                     # Standalone interactive HTML report exporter
│   └── utils/                         # Enterprise SSL helper & SHA-256 verified updater
├── tests/                             # 114 automated pytest unit & integration tests
├── config.yaml                        # Default SLA, EOL, and compliance configuration
├── launcher.py                        # Windows desktop launcher with browser watchdog
├── Ninjaone-Infra-Dashboard.spec      # PyInstaller spec (bundles UCRT/VC++ runtime DLLs)
├── requirements.txt                   # Production & test dependencies
└── version.json                       # Version manifest
```

---

## 🛠️ Build & Test

```bash
# Run full automated test suite (114 tests)
python -m pytest tests

# Compile standalone Windows executable
python -m PyInstaller Ninjaone-Infra-Dashboard.spec --noconfirm
```

---

## 📄 License

Distributed under the [MIT License](LICENSE).
