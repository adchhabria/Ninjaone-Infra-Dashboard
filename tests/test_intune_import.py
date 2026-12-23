"""Unit tests for MS Intune CSV/XLSX import, validation, country/region mapping, isolation, and UI."""

from datetime import datetime, timedelta, timezone
import pytest

from src.api.models import Device, Organization, OSInfo
from src.imports.intune_loader import build_intune_snapshot, intune_store, parse_intune_date
from src.metrics.aggregator import compute_dashboard_slice


SAMPLE_DEVICES_CSV = b"""Device name,OS version,Primary user UPN,Model,Manufacturer,Serial number,Last check-in,windows version,Build Version,Country,Region
WGL-HB123890,26300,user_k@corp.com,Latitude 5440,Dell Inc.,SN-US-01,46363.37101,Windows11,26H2,US-WGL,NAM
AVDCAUpSDEV-005,26200,user_f@corp.com,Virtual Machine,Microsoft Corporation,SN-CA-01,46363.37598,Windows11,25H2,Canada,NAM-CA
BEL-1LLJHASDJ,19045,user_d@corp.com,Latitude 5440,Dell Inc.,SN-BE-01,46363.2583,Windows10,1809,Belgium,EME
BEL-1LLJHASDJ,19045,user_d@corp.com,Latitude 5440,Dell Inc.,SN-BE-01,46360.1000,Windows10,1809,Belgium,EME
"""

SAMPLE_PATCHING_CSV = b"""Device name,Update status,Installed release,Target release,Target release available,Applied policy,Autopatch group,Update ring policy,Build number,Readiness,Alerts,Target compliance,Intune last check-in time,Client state,Serial number,Hex Error Code,Extended security
WGL-HB123890,Up to date,2026.11 B Security,2026.11 B Security,"11/10/2026, 12:30:00 PM",GlobalHotpatch,US Devices,Ring2,10.0.26300.9911,Ready,0,"11/18/2026, 12:00 AM","12/07/2026, 08:30 PM",Installed,,,Not applicable
BEL-1LLJHASDJ,Not up to date,2026.10 B Security,2026.11 B Security,"11/10/2026, 12:30:00 PM",Ring2,Belgium Devices,Ring2,10.0.19045.7807,Ready,1,"11/18/2026, 12:00 AM","12/07/2026, 01:36 PM",Not applicable,,0x80240020,Not enrolled
HKL-132489-089234,Not up to date,2026.09 OOB Security,2026.11 B Security,"11/10/2026, 12:30:00 PM",GlobalHotpatch,HongKong Devices,Ring2,10.0.26200.9448,Not ready,0,"11/18/2026, 12:00 AM","10/15/2026, 11:20 PM",Unknown,,,Not applicable
AVDUKUpDevD-001,Up to date,2026.11 B Security,2026.11 B Security,"11/10/2026, 12:30:00 PM",GlobalHotpatch,Full Virtual Desktops,Ring2,10.0.26200.9911,Ready,0,"11/18/2026, 12:00 AM","12/08/2026, 08:30 PM",Installed,,,Not applicable
"""


class TestIntuneImport:
    def test_parse_excel_serial_and_string_dates(self):
        dt_serial = parse_intune_date("46363.35657")
        assert dt_serial is not None
        assert dt_serial.year == 2026
        assert dt_serial.month == 12

        dt_str = parse_intune_date("12/07/2026, 08:30 PM")
        assert dt_str is not None
        assert dt_str.year == 2026 and dt_str.month == 12 and dt_str.day == 7

    def test_missing_required_column_returns_clear_error(self):
        bad_csv = b"Device name,OS version\nPC-01,26300\n"
        snap = build_intune_snapshot(devices_bytes=bad_csv, devices_filename="bad.csv")
        assert not snap.has_data
        assert any("missing column: Serial number" in e for e in snap.errors)

    def test_build_intune_snapshot_country_region_dedup_and_join(self):
        old_mtime = datetime.now(timezone.utc) - timedelta(days=10)
        snap = build_intune_snapshot(
            devices_bytes=SAMPLE_DEVICES_CSV,
            devices_filename="Intune Devices.csv",
            devices_mtime=old_mtime,
            patching_bytes=SAMPLE_PATCHING_CSV,
            patching_filename="Intune Patching.csv",
            patching_mtime=old_mtime,
        )
        assert not snap.errors
        # 3 unique devices from Devices CSV + 2 patching-only devices (HKL-..., AVDUK...) = 5
        assert len(snap.devices) == 5
        assert snap.is_stale_file is True
        assert snap.file_age_days >= 10
        assert "Imported file, exported on" in snap.snapshot_label

        by_name = {d.display_name: d for d in snap.devices}
        # US-WGL -> United States / NAM
        assert by_name["WGL-HB123890"].country == "United States"
        assert by_name["WGL-HB123890"].region == "NAM"
        assert by_name["WGL-HB123890"].approved_patch_count == 0

        # NAM-CA -> Canada / NAM
        assert by_name["AVDCAUpSDEV-005"].country == "Canada"
        assert by_name["AVDCAUpSDEV-005"].region == "NAM"

        # Belgium Devices + Device name fallback join (Serial number blank in patching CSV)
        assert by_name["BEL-1LLJHASDJ"].country == "Belgium"
        assert by_name["BEL-1LLJHASDJ"].region == "EME"
        assert by_name["BEL-1LLJHASDJ"].approved_patch_count == 1
        assert by_name["BEL-1LLJHASDJ"].intune_meta["hex_error_code"] == "0x80240020"

        # HongKong Devices (patching-only) -> Hong Kong / APJ
        assert by_name["HKL-132489-089234"].country == "Hong Kong"
        assert by_name["HKL-132489-089234"].region == "APJ"

        # Full Virtual Desktops + AVDUK prefix -> United Kingdom / EME
        assert by_name["AVDUKUpDevD-001"].country == "United Kingdom"
        assert by_name["AVDUKUpDevD-001"].region == "EME"

    def test_intune_isolation_and_unified_country_category_filtering(self):
        """Intune workstations never mix into NinjaOne devices_filtered, while Country/Region/Category filter both."""
        intune_store.clear()
        snap = build_intune_snapshot(
            devices_bytes=SAMPLE_DEVICES_CSV,
            devices_filename="Intune Devices.csv",
            patching_bytes=SAMPLE_PATCHING_CSV,
            patching_filename="Intune Patching.csv",
        )
        intune_store._snapshot = snap

        orgs = [Organization(id=1, name="Global Corp", country="BEL", region="Europe / UK")]
        ninja_servers = [
            Device(id=1, organizationId=1, nodeClass="WINDOWS_SERVER", displayName="SRV-BE-01", country="BEL", region="Europe / UK", os=OSInfo(name="Windows Server 2022")),
            Device(id=2, organizationId=1, nodeClass="WINDOWS_SERVER", displayName="SRV-US-01", country="USA", region="USA / North America", os=OSInfo(name="Windows Server 2022")),
        ]

        # Filter by Country = Belgium -> 1 NinjaOne Server + 1 Intune Workstation
        res_be = compute_dashboard_slice(devices=ninja_servers, organizations=orgs, activities=[], active_location="Belgium")
        assert len(res_be.devices_filtered) == 1
        assert res_be.devices_filtered[0].source == "ninjaone"
        assert res_be.workstation_summary["total_workstations"] == 1
        assert res_be.workstation_summary["rows"][0]["device_name"] == "BEL-1LLJHASDJ"

        # Filter by Device Category = Servers -> Workstations count becomes 0
        res_srv = compute_dashboard_slice(devices=ninja_servers, organizations=orgs, activities=[], active_device_category="Servers")
        assert res_srv.total_servers == 2
        assert res_srv.workstation_summary["total_workstations"] == 0

        intune_store.clear()

    def test_layout_2col_and_intune_tab_render(self):
        from scripts.generate_sample_data import get_mock_dashboard_data
        from src.dashboard.layout import build_tab_content

        data = get_mock_dashboard_data()
        exec_tab = build_tab_content(data, active_tab="tab-executive")
        assert "Workstations — MS Intune Snapshot" in str(exec_tab)
        assert "Servers — NinjaOne Live / API" in str(exec_tab)

        intune_tab = build_tab_content(data, active_tab="tab-intune")
        assert "upload-intune-devices" in str(intune_tab)
        assert "upload-intune-patching" in str(intune_tab)
