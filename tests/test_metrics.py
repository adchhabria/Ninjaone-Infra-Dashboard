"""Tests for updated metrics computation modules."""

import pytest
from datetime import datetime, timezone

from src.api.models import Device, OSInfo, Organization
from src.metrics.os_compliance import compute_os_metrics, _is_eol, _get_eol_info, _classify_os_family
from src.metrics.server_hosting import compute_server_metrics, _is_server
from src.metrics.patch_compliance import compute_patch_metrics
from src.metrics.aggregator import resolve_geo, compute_dashboard_slice


def make_device(
    device_id: int = 1,
    org_id: int = 1,
    os_name: str = "Windows 11 23H2",
    release_id: str | None = "23H2",
    node_class: str = "WINDOWS_WORKSTATION",
    offline: bool = False,
    region: str = "USA / North America",
    country: str = "USA",
    location_name: str = "New York HQ",
    hosting_type: str | None = None,
    custom_fields: dict | None = None,
) -> Device:
    return Device(
        id=device_id,
        organizationId=org_id,
        nodeClass=node_class,
        offline=offline,
        displayName=f"PC-{device_id}",
        region=region,
        country=country,
        location_name=location_name,
        hosting_type=hosting_type,
        os=OSInfo(name=os_name, releaseId=release_id),
        custom_fields=custom_fields or {},
    )


class TestOSCompliance:
    def test_eol_detection_windows_8(self):
        info = _get_eol_info("Windows 8.1 Pro")
        assert info["is_eol"] is True
        assert info["status"] == "Expired (EOL)"
        assert info["days_overdue"] > 0
        assert info["risk_level"] in ["CRITICAL", "HIGH"]

    def test_non_eol_windows_11(self):
        info = _get_eol_info("Windows 11 23H2")
        assert info["is_eol"] is False
        assert info["status"] == "Supported"

    def test_approaching_eol(self):
        info = _get_eol_info("Windows Server 2016")
        assert info["is_eol"] is False

    def test_compute_os_metrics_empty(self):
        result = compute_os_metrics([])
        assert result["os_compliance_pct"] == 100.0
        assert result["total_devices"] == 0

    def test_compute_os_metrics_with_eol(self):
        devices = [
            make_device(1, os_name="Windows 11 23H2"),
            make_device(2, os_name="Windows 8.1 Pro"),     # EOL
            make_device(3, os_name="Ubuntu 22.04 LTS"),
        ]
        result = compute_os_metrics(devices)
        assert result["eol_count"] == 1
        assert len(result["eol_table_data"]) == 1
        assert result["eol_status_counts"]["Expired (EOL)"] == 1
        assert result["eol_status_counts"]["Supported"] == 2
        assert len(result["windows_version_counts"]) > 0
        assert len(result["linux_version_counts"]) > 0


class TestServerHosting:
    def test_server_hosting_multi_cloud(self):
        devices = [
            make_device(1, node_class="WINDOWS_SERVER", hosting_type="AWS"),
            make_device(2, node_class="WINDOWS_SERVER", hosting_type="Azure"),
            make_device(3, node_class="LINUX_SERVER", hosting_type="GCP"),
            make_device(4, node_class="LINUX_SERVER", hosting_type="Virtual Machines (VMs)"),
            make_device(5, node_class="WINDOWS_SERVER", hosting_type="Physical Hardware"),
        ]
        result = compute_server_metrics(devices)
        assert result["server_count"] == 5
        assert result["hosting_counts"]["AWS"] == 1
        assert result["hosting_counts"]["Azure"] == 1
        assert result["hosting_counts"]["GCP"] == 1
        assert result["hosting_counts"]["Virtual Machines (VMs)"] == 1
        assert result["hosting_counts"]["Physical Hardware"] == 1


class TestDashboardSliceFiltering:
    def test_filter_by_location(self):
        org1 = Organization(id=1, name="US Org", region="USA / North America", country="USA")
        dev1 = make_device(1, org_id=1, location_name="New York HQ")
        dev2 = make_device(2, org_id=1, location_name="London Office")

        slice_data = compute_dashboard_slice(
            devices=[dev1, dev2],
            organizations=[org1],
            activities=[],
            active_location="London Office",
        )
        assert slice_data.total_devices == 1

    def test_filter_by_os_family(self):
        org1 = Organization(id=1, name="US Org", region="USA / North America", country="USA")
        dev1 = make_device(1, org_id=1, os_name="Windows 11 23H2")
        dev2 = make_device(2, org_id=1, os_name="Ubuntu 22.04 LTS")

        slice_data = compute_dashboard_slice(
            devices=[dev1, dev2],
            organizations=[org1],
            activities=[],
            active_os_family="Linux",
        )
        assert slice_data.total_devices == 1


class TestServerComplianceAndCustomEOL:
    def test_server_patch_and_software_compliance(self):
        from src.metrics.patch_compliance import compute_patch_metrics

        s1 = Device(
            id=101,
            organizationId=1,
            nodeClass="WINDOWS_SERVER",
            displayName="SRV-PROD-01",
            approved_patch_count=0,
            approved_software_count=2,
            os=OSInfo(name="Windows Server 2022 Standard"),
        )
        s2 = Device(
            id=102,
            organizationId=1,
            nodeClass="WINDOWS_SERVER",
            displayName="SRV-PROD-02",
            approved_patch_count=3,
            approved_software_count=0,
            os=OSInfo(name="Windows Server 2022 Standard"),
        )

        # A. OS patches only
        res_os = compute_patch_metrics([s1, s2], org_name_map={1: "Acme Corp"}, patch_type="os")
        assert res_os["compliant_count"] == 1
        assert res_os["non_compliant_count"] == 1
        assert res_os["patch_coverage_pct"] == 50.0

        table_os = res_os["server_compliance_table"]
        srv1_os = next(r for r in table_os if r["device_id"] == 101)
        assert srv1_os["approved_patch_count"] == 0
        assert srv1_os["approved_software_count"] == 2
        assert srv1_os["effective_patch_count"] == 0
        assert srv1_os["status"] == "Compliant"
        assert srv1_os["is_compliant"] is True

        srv2_os = next(r for r in table_os if r["device_id"] == 102)
        assert srv2_os["approved_patch_count"] == 3
        assert srv2_os["effective_patch_count"] == 3
        assert srv2_os["status"] == "Non-Compliant"
        assert srv2_os["is_compliant"] is False

        # B. Software patches only
        res_sw = compute_patch_metrics([s1, s2], org_name_map={1: "Acme Corp"}, patch_type="software")
        assert res_sw["compliant_count"] == 1
        assert res_sw["non_compliant_count"] == 1
        table_sw = res_sw["server_compliance_table"]
        srv1_sw = next(r for r in table_sw if r["device_id"] == 101)
        assert srv1_sw["effective_patch_count"] == 2
        assert srv1_sw["status"] == "Non-Compliant"
        srv2_sw = next(r for r in table_sw if r["device_id"] == 102)
        assert srv2_sw["effective_patch_count"] == 0
        assert srv2_sw["status"] == "Compliant"

        # C. Both (OS + Software)
        res_both = compute_patch_metrics([s1, s2], org_name_map={1: "Acme Corp"}, patch_type="both")
        assert res_both["compliant_count"] == 0
        assert res_both["non_compliant_count"] == 2
        assert res_both["patch_coverage_pct"] == 0.0

    def test_server_compliance_os_cumulative_and_security_updates(self):
        """
        Verify that a server with uninstalled approved updates is ONLY Non-Compliant
        if the update is an OS Cumulative Update or OS Security Update.
        Updates for .NET, MS Office, SQL Server, and drivers do NOT mark the server Non-Compliant.
        """
        # Server A: Has 3 pending updates, but ALL are .NET or Drivers -> Must be COMPLIANT!
        server_a = Device(
            id=201,
            organizationId=1,
            nodeClass="WINDOWS_SERVER",
            displayName="SRV-DOTNET-01",
            approved_patch_count=3,
            os_security_patch_count=0,
            os_security_patch_names=[
                "2024-10 Cumulative Update for .NET Framework 3.5 and 4.8.1 (KB5044091)",
                "Security Update for SQL Server 2019 (KB5014353)",
                "Intel Network Adapter Driver Update",
            ],
            os=OSInfo(name="Windows Server 2022 Datacenter"),
        )

        # Server B: Has 1 pending update, which is an OS Cumulative Update -> Must be NON-COMPLIANT!
        server_b = Device(
            id=202,
            organizationId=1,
            nodeClass="WINDOWS_SERVER",
            displayName="SRV-WIN-02",
            approved_patch_count=1,
            os_security_patch_count=1,
            os_security_patch_names=[
                "2024-10 Cumulative Update for Windows Server 2022 for x64-based Systems (KB5044281)",
            ],
            os=OSInfo(name="Windows Server 2022 Datacenter"),
        )

        # Server C: Has 0 pending updates -> Must be COMPLIANT!
        server_c = Device(
            id=203,
            organizationId=1,
            nodeClass="WINDOWS_SERVER",
            displayName="SRV-CLEAN-03",
            approved_patch_count=0,
            os_security_patch_count=0,
            os_security_patch_names=[],
            os=OSInfo(name="Windows Server 2022 Datacenter"),
        )

        res = compute_patch_metrics([server_a, server_b, server_c], org_name_map={1: "Acme Corp"}, patch_type="os")
        assert res["total_devices"] == 3
        assert res["compliant_count"] == 2  # Servers A and C are Compliant
        assert res["non_compliant_count"] == 1  # Server B is Non-Compliant
        assert res["patch_coverage_pct"] == 66.7

        tbl = res["server_compliance_table"]
        row_a = next(r for r in tbl if r["device_id"] == 201)
        assert row_a["status"] == "Compliant"
        assert row_a["is_compliant"] is True
        assert row_a["os_security_patch_count"] == 0

        row_b = next(r for r in tbl if r["device_id"] == 202)
        assert row_b["status"] == "Non-Compliant"
        assert row_b["is_compliant"] is False
        assert row_b["os_security_patch_count"] == 1
        assert "KB5044281" in row_b["pending_security_patches_str"]

        row_c = next(r for r in tbl if r["device_id"] == 203)
        assert row_c["status"] == "Compliant"
        assert row_c["is_compliant"] is True

    def test_custom_eol_date_mm_dd_yyyy_calculation(self):
        from src.metrics.os_compliance import _get_eol_info, compute_os_metrics

        # Setting Windows Server 2022 to a past date in MM/DD/YYYY format
        custom = {"Windows Server 2022": "01/15/2023"}
        info = _get_eol_info("Windows Server 2022 Datacenter", custom_eol_dates=custom)
        assert info["is_eol"] is True
        assert info["status"] == "Expired (EOL)"
        assert info["days_overdue"] > 0

        # Setting Windows Server 2022 to a future date in MM/DD/YYYY format
        custom_future = {"Windows Server 2022": "10/14/2035"}
        info_future = _get_eol_info("Windows Server 2022 Datacenter", custom_eol_dates=custom_future)
        assert info_future["is_eol"] is False
        assert info_future["status"] == "Supported"

    def test_live_fleet_compliance_calculation_with_1029_non_compliant_of_1704(self):
        # User scenario: 1029 non-compliant out of 1704 devices
        devices = []
        for i in range(1, 676):
            devices.append(Device(
                id=i,
                organizationId=1,
                nodeClass="WINDOWS_SERVER",
                displayName=f"SRV-{i}",
                approved_patch_count=0,
            ))
        for i in range(676, 1705):
            devices.append(Device(
                id=i,
                organizationId=1,
                nodeClass="WINDOWS_SERVER",
                displayName=f"SRV-{i}",
                approved_patch_count=1 + (i % 5),
            ))

        assert len(devices) == 1704
        res = compute_patch_metrics(devices)
        assert res["total_devices"] == 1704
        assert res["compliant_count"] == 675
        assert res["non_compliant_count"] == 1029
        assert res["patch_coverage_pct"] == 39.6
        assert res["patch_coverage_pct"] < 50.0

    def test_ttl_cache_disk_persistence(self, tmp_path, monkeypatch):
        from src.cache.ttl_cache import TTLCache, _get_disk_cache_path

        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        cache = TTLCache(default_ttl=60)
        cache.set("raw_api_payload", ("test_orgs", "test_devices", "test_activities"))

        # Verify disk cache file exists
        p = _get_disk_cache_path("raw_api_payload")
        assert p is not None
        assert p.exists()

        # New cache instance reading from disk
        new_cache = TTLCache(default_ttl=60)
        loaded = new_cache.get("raw_api_payload")
        assert loaded == ("test_orgs", "test_devices", "test_activities")

        # Stale retrieval works
        stale = new_cache.get_stale("raw_api_payload")
        assert stale == ("test_orgs", "test_devices", "test_activities")

        # Clear cleans up disk
        new_cache.clear()
        assert not p.exists()

    def test_selected_patch_titles_direct_override_and_zero_threshold_compliance(self):
        from src.metrics.patch_compliance import compute_patch_metrics

        # Server 1 has uninstalled custom software patch that would normally be excluded (Office patch)
        s1 = Device(
            id=301,
            organizationId=1,
            nodeClass="WINDOWS_SERVER",
            displayName="SRV-OFFICE-01",
            approved_patch_count=1,
            os_security_patch_count=0,
            os_security_patch_names=["Security Update for Microsoft Office 2016 (KB5002457)"],
        )
        # Server 2 has no pending patches
        s2 = Device(
            id=302,
            organizationId=1,
            nodeClass="WINDOWS_SERVER",
            displayName="SRV-CLEAN-02",
            approved_patch_count=0,
            os_security_patch_count=0,
            os_security_patch_names=[],
        )

        # Without selecting the title, Office patch is excluded -> both servers are Compliant
        res_default = compute_patch_metrics([s1, s2], org_name_map={1: "Acme Corp"}, patch_type="os")
        assert res_default["compliant_count"] == 2
        assert res_default["non_compliant_count"] == 0

        # With title selected in selected_patch_titles, s1 is directly flagged as Non-Compliant
        res_override = compute_patch_metrics(
            [s1, s2],
            org_name_map={1: "Acme Corp"},
            patch_type="os",
            selected_patch_titles=["Security Update for Microsoft Office 2016 (KB5002457)"],
        )
        assert res_override["compliant_count"] == 1
        assert res_override["non_compliant_count"] == 1
        s1_row = next(r for r in res_override["server_compliance_table"] if r["device_id"] == 301)
        assert s1_row["is_compliant"] is False
        assert s1_row["status"] == "Non-Compliant"

    def test_dynamic_recalculation_with_all_uninstalled_patch_names(self):
        from src.metrics.patch_compliance import compute_patch_metrics

        # Server with generic uninstalled patches in all_uninstalled_patch_names
        dev = Device(
            id=401,
            organizationId=1,
            nodeClass="WINDOWS_SERVER",
            displayName="SRV-DYNAMIC-01",
            all_uninstalled_patch_names=[
                "Special Feature Pack 2024",
                "2024-10 Cumulative Update for Windows Server 2022",
            ],
        )

        # Default keywords: includes "Cumulative Update", so 1 match -> Non-compliant
        res1 = compute_patch_metrics([dev], patch_type="os")
        assert res1["non_compliant_count"] == 1
        assert res1["compliant_count"] == 0

        # Change keywords to only look for "Special Feature": now matched as well
        res2 = compute_patch_metrics([dev], patch_type="os", included_keywords=["Special Feature"])
        assert res2["non_compliant_count"] == 1

        # Change keywords to look for non-existent keyword "NonExistentPatch": now compliant!
        res3 = compute_patch_metrics([dev], patch_type="os", included_keywords=["NonExistentPatch"])
        assert res3["compliant_count"] == 1
        assert res3["non_compliant_count"] == 0

    def test_compute_dashboard_slice_region_fuzzy_matching(self):
        from src.metrics.aggregator import compute_dashboard_slice
        from src.api.models import Organization

        orgs = [Organization(id=1, name="EMEA Corp")]
        devs = [
            Device(id=501, organizationId=1, nodeClass="WINDOWS_SERVER", region="EMEA / Europe", location_name="Frankfurt DC", ipAddress="10.1.1.1"),
            Device(id=502, organizationId=1, nodeClass="WINDOWS_SERVER", region="USA / North America", location_name="New York Office", ipAddress="10.2.2.2"),
        ]

        # Slicing by "Europe" should match "EMEA / Europe"
        slice_res = compute_dashboard_slice(
            devices=devs,
            organizations=orgs,
            activities=[],
            active_region="Europe",
        )
        assert slice_res.active_region == "Europe"
        assert slice_res.total_servers == 1
        assert slice_res.devices_raw[0].id == 501

    def test_device_role_live_mapping_and_slicing(self):
        from src.metrics.aggregator import compute_dashboard_slice
        from src.api.models import Organization, Device

        orgs = [Organization(id=1, name="Global Corp")]
        devs = [
            Device(id=601, organizationId=1, nodeClass="WINDOWS_SERVER", displayName="DC-PROD-01"),
            Device(id=602, organizationId=1, nodeClass="LINUX_SERVER", displayName="APP-LINUX-02"),
            Device(id=603, organizationId=1, nodeClass="WINDOWS_WORKSTATION", displayName="WS-FINANCE-03"),
            Device(id=604, organizationId=1, nodeClass="WINDOWS_SERVER", displayName="SRV-04", custom_fields={"role": "SQL Database Server"}),
        ]

        # Verify default role resolution
        assert devs[0].device_role == "Windows Server"
        assert devs[1].device_role == "Linux Server"
        assert devs[2].device_role == "Windows Workstation"
        assert devs[3].device_role == "SQL Database Server"

        # Compute slice with role filter
        slice_res = compute_dashboard_slice(
            devices=devs,
            organizations=orgs,
            activities=[],
            active_roles=["Windows Server"],
        )
        assert slice_res.total_devices == 1
        assert slice_res.devices_filtered[0].id == 601
        assert "Windows Server" in slice_res.role_options
        assert "Linux Server" in slice_res.role_options
        assert "Windows Workstation" in slice_res.role_options
        assert "SQL Database Server" in slice_res.role_options

    def test_linux_os_family_filtering_and_server_classification(self):
        """Verify all Linux servers (including Rocky/Alma/SLES/missing os.name) are matched under Linux OS Family."""
        from src.api.models import OSInfo
        from src.metrics.os_compliance import _classify_os_family

        assert _classify_os_family("Rocky 9.3") == "Linux"
        assert _classify_os_family("Alma 9.4") == "Linux"
        assert _classify_os_family("SLES 15 SP5") == "Linux"
        assert _classify_os_family(None, node_class="LINUX_SERVER") == "Linux"
        assert _classify_os_family(None, device_role="Linux Server") == "Linux"

        orgs = [Organization(id=1, name="Linux Corp")]
        devs = [
            Device(id=701, organizationId=1, nodeClass="LINUX_SERVER", displayName="LIN-UBUNTU", os=OSInfo(name="Ubuntu 22.04.4 LTS")),
            Device(id=702, organizationId=1, nodeClass="LINUX_SERVER", displayName="LIN-ROCKY", os=OSInfo(name="Rocky 9.3")),
            Device(id=703, organizationId=1, nodeClass="LINUX_SERVER", displayName="LIN-NO-OS"),
            Device(id=704, organizationId=1, nodeClass="UNKNOWN", displayName="LIN-ROLE", device_role="Linux Server", os=OSInfo(name="Alma 9")),
            Device(id=705, organizationId=1, nodeClass="WINDOWS_SERVER", displayName="WIN-01", os=OSInfo(name="Windows Server 2022")),
        ]

        assert all(d.is_server for d in devs[:4])

        slice_res = compute_dashboard_slice(
            devices=devs,
            organizations=orgs,
            activities=[],
            active_os_family="Linux",
        )
        assert slice_res.total_devices == 4
        assert slice_res.total_servers == 4
        assert {d.id for d in slice_res.devices_filtered} == {701, 702, 703, 704}

    def test_linux_patch_compliance_and_installed_patches(self):
        """Verify Linux package updates are not dropped by Windows keywords and installed_patches is summed."""
        from src.api.models import OSInfo

        d_lin_pending = Device(
            id=801,
            organizationId=1,
            nodeClass="LINUX_SERVER",
            displayName="LIN-APP-01",
            os=OSInfo(name="Ubuntu 22.04 LTS"),
            all_uninstalled_patch_names=["openssl", "linux-image-generic"],
            installed_patch_count=42,
        )
        d_lin_clean = Device(
            id=802,
            organizationId=1,
            nodeClass="LINUX_SERVER",
            displayName="LIN-APP-02",
            os=OSInfo(name="Ubuntu 22.04 LTS"),
            all_uninstalled_patch_names=[],
            installed_patch_count=58,
        )

        res = compute_patch_metrics([d_lin_pending, d_lin_clean], org_name_map={1: "Linux Corp"})
        assert res["compliant_count"] == 1
        assert res["non_compliant_count"] == 1
        assert res["patch_coverage_pct"] == 50.0
        assert res["installed_patches"] == 100

    def test_get_installed_patch_counts(self):
        """Verify get_installed_patch_counts aggregates OS and Software installed patches per device."""
        from unittest.mock import MagicMock
        from src.api.patches import get_installed_patch_counts

        client = MagicMock()
        client.get_paginated.side_effect = [
            [
                {"deviceId": 901, "status": "INSTALLED", "name": "openssl"},
                {"deviceId": 901, "status": "INSTALLED", "name": "curl"},
                {"deviceId": 902, "status": "INSTALLED", "name": "kernel"},
            ],
            [
                {"deviceId": 901, "status": "INSTALLED", "name": "nginx"},
            ],
        ]
        counts = get_installed_patch_counts(client)
        assert counts[901] == 3
        assert counts[902] == 1

    def test_ninjaone_camelcase_aliases_preserved(self):
        """Verify NinjaOne /v2/devices-detailed camelCase fields map cleanly to Device model."""
        raw = {
            "id": 950,
            "parentDeviceId": 10,
            "organizationId": 1,
            "nodeClass": "WINDOWS_SERVER",
            "displayName": "SRV-ALIAS",
            "os": {"name": "Windows Server 2022", "releaseId": "21H2", "buildNumber": "20348"},
            "systemInfo": {"uptimeSeconds": 172800, "virtualMachine": True, "chassisType": "Virtual"},
            "customFields": {"environment": "prod"},
        }
        dev = Device.model_validate(raw)
        assert dev.parent_device_id == 10
        assert dev.os.release_id == "21H2"
        assert dev.os.build_number == "20348"
        assert dev.system_info.uptime_seconds == 172800
        assert dev.system_info.virtual_machine is True
        assert dev.system_info.chassis_type == "Virtual"
        assert dev.custom_fields["environment"] == "prod"

    def test_map_data_aggregates_eol_across_all_orgs(self):
        """Verify map_data eol_count includes EOL devices from earlier orgs, not just the last org."""
        from src.api.models import OSInfo

        orgs = [
            Organization(id=1, name="US Org", country="USA", region="USA / North America"),
            Organization(id=2, name="UK Org", country="GBR", region="Europe / UK"),
        ]
        devs = [
            Device(id=1, organizationId=1, nodeClass="WINDOWS_SERVER", displayName="US-EOL", os=OSInfo(name="Windows Server 2012 R2")),
            Device(id=2, organizationId=2, nodeClass="WINDOWS_SERVER", displayName="UK-OK", os=OSInfo(name="Windows Server 2022")),
        ]
        res = compute_dashboard_slice(devices=devs, organizations=orgs, activities=[])
        us_row = next(r for r in res.map_data if r["country_code"] == "USA")
        assert us_row["eol_count"] == 1

    def test_live_patch_sla_does_not_fabricate_pending_for_compliant_devices(self):
        """Verify compute_patch_sla_metrics does not invent synthetic pending patches in live mode."""
        from src.metrics.patch_sla import compute_patch_sla_metrics

        d_clean = Device(id=5, organizationId=1, nodeClass="WINDOWS_SERVER", displayName="SRV-CLEAN", approved_patch_count=0)
        d_dirty = Device(id=6, organizationId=1, nodeClass="WINDOWS_SERVER", displayName="SRV-DIRTY", approved_patch_count=1)
        raw_os = [{"deviceId": 6, "status": "APPROVED", "name": "KB5044281", "severity": "CRITICAL"}]

        sla = compute_patch_sla_metrics([d_clean, d_dirty], [], org_name_map={1: "Acme"}, raw_os_patches=raw_os)
        assert sla["total_pending_patches"] == 1
        assert all(r["device_id"] == 6 for r in sla["patch_detail_rows"])

    def test_aggregator_cache_key_respects_ytd_trend_and_custom_eol_dates(self):
        """Verify changing ytd_trend or custom_eol_dates invalidates slice cache instead of returning stale data."""
        from unittest.mock import MagicMock
        from src.api.models import OSInfo
        from src.metrics.aggregator import MetricsAggregator

        agg = MetricsAggregator(MagicMock(), cache_ttl=300)
        orgs = [Organization(id=1, name="Acme")]
        devs = [Device(id=1, organizationId=1, nodeClass="WINDOWS_SERVER", displayName="SRV-1", os=OSInfo(name="Windows Server 2022"))]
        agg._cache.set("raw_api_payload", (orgs, devs, [], [], []))

        res1 = agg.get_dashboard_data(ytd_trend={"Oct-26": 91.0}, custom_eol_dates={"Windows Server 2022": "10/14/2035"})
        assert res1.ytd_trend["Oct-26"] == 91.0
        assert res1.eol_risk_count == 0

        res2 = agg.get_dashboard_data(ytd_trend={"Oct-26": 77.5}, custom_eol_dates={"Windows Server 2022": "01/01/2020"})
        assert res2.ytd_trend["Oct-26"] == 77.5
        assert res2.eol_risk_count == 1

    def test_data_provider_no_silent_mock_fallback_on_live_error(self):
        """Verify DataCoordinator returns explicit error state (never mock data) if live query fails."""
        from unittest.mock import MagicMock
        from src.metrics.data_provider import DataCoordinator

        coord = DataCoordinator.__new__(DataCoordinator)
        coord._is_live = True
        coord._last_error = None
        coord._aggregator = MagicMock()
        coord._aggregator.get_dashboard_data.side_effect = RuntimeError("NinjaOne 503 Timeout")

        res = coord.get_dashboard_data()
        assert res.data_status == "error"
        assert "NinjaOne 503 Timeout" in (res.data_error or "")
        assert res.total_devices == 0

    def test_linux_patch_coverage_uses_approved_os_patch_count(self):
        """Verify Linux compliance is decided by approved OS patch count (0=Compliant, >=1=Non-Compliant)."""
        from src.api.models import OSInfo

        d_lin_approved = Device(
            id=960,
            organizationId=1,
            nodeClass="LINUX_SERVER",
            displayName="LIN-APPROVED",
            os=OSInfo(name="Ubuntu 22.04 LTS"),
            approved_patch_count=3,
            approved_os_patch_names=["openssl", "curl", "sudo"],
        )
        d_lin_pending_only = Device(
            id=961,
            organizationId=1,
            nodeClass="LINUX_SERVER",
            displayName="LIN-ZERO-APPROVED",
            os=OSInfo(name="Ubuntu 22.04 LTS"),
            approved_patch_count=0,
            approved_os_patch_names=[],
        )

        res = compute_patch_metrics([d_lin_approved, d_lin_pending_only], org_name_map={1: "Linux Corp"}, patch_type="os")
        assert res["compliant_count"] == 1
        assert res["non_compliant_count"] == 1
        assert res["patch_coverage_pct"] == 50.0



