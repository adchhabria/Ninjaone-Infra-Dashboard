"""
Pydantic v2 data models for the NinjaOne API.

These models map 1-to-1 with NinjaOne API response shapes,
providing validated, typed access to all API data used by the dashboard.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class DeviceClass(str, Enum):
    WINDOWS_WORKSTATION = "WINDOWS_WORKSTATION"
    WINDOWS_SERVER = "WINDOWS_SERVER"
    MAC = "MAC"
    LINUX_WORKSTATION = "LINUX_WORKSTATION"
    LINUX_SERVER = "LINUX_SERVER"
    ANDROID = "ANDROID"
    APPLE_IOS = "APPLE_IOS"
    VMWARE_VM_HOST = "VMWARE_VM_HOST"
    VMWARE_VM_GUEST = "VMWARE_VM_GUEST"
    HYPER_V_VMM_HOST = "HYPER_V_VMM_HOST"
    HYPER_V_VMM_GUEST = "HYPER_V_VMM_GUEST"
    CLOUD_MONITOR_TARGET = "CLOUD_MONITOR_TARGET"
    NMS_SWITCH = "NMS_SWITCH"
    NMS_ROUTER = "NMS_ROUTER"
    NMS_FIREWALL = "NMS_FIREWALL"
    UNKNOWN = "UNKNOWN"


class NodeApproval(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


# ---------------------------------------------------------------------------
# Organization Models
# ---------------------------------------------------------------------------

class Organization(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: int
    name: str
    description: Optional[str] = None
    plan_name: Optional[str] = None
    location_count: Optional[int] = 0
    locations: Optional[list[dict[str, Any]]] = Field(default_factory=list)
    node_count: Optional[int] = 0
    created: Optional[datetime] = None
    country: Optional[str] = "USA"
    country_code: Optional[str] = "USA"
    region: Optional[str] = "USA / North America"
    city: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class OrganizationSummary(BaseModel):
    """Lightweight org object returned by /v2/organizations."""
    model_config = ConfigDict(populate_by_name=True)

    id: int
    name: str
    description: Optional[str] = None


# ---------------------------------------------------------------------------
# Device / Node Models
# ---------------------------------------------------------------------------

class OSInfo(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    manufacturer: Optional[str] = None
    name: Optional[str] = None        # e.g. "Windows 10 Pro"
    architecture: Optional[str] = None
    service_pack: Optional[str] = Field(default=None, alias="servicePack")
    version: Optional[str] = None     # e.g. "10.0.19043"
    build_number: Optional[str] = Field(default=None, alias="buildNumber")
    release_id: Optional[str] = Field(default=None, alias="releaseId")  # e.g. "21H2"


class SystemInfo(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: Optional[str] = None
    manufacturer: Optional[str] = None
    model: Optional[str] = None
    domain: Optional[str] = None
    chassis_type: Optional[str] = Field(default=None, alias="chassisType")
    virtual_machine: Optional[bool] = Field(default=False, alias="virtualMachine")
    bios_serial_number: Optional[str] = Field(default=None, alias="biosSerialNumber")
    dns_name: Optional[str] = Field(default=None, alias="dnsName")
    uptime_seconds: Optional[int] = Field(default=None, alias="uptimeSeconds")


class ProcessorInfo(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: Optional[str] = None
    num_cpus: Optional[int] = None
    clock_speed: Optional[float] = None    # MHz
    max_clock_speed: Optional[float] = None


class MemoryInfo(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    capacity: Optional[int] = None    # bytes
    num_slots: Optional[int] = None


class Device(BaseModel):
    """Core device object returned by GET /v2/devices."""
    model_config = ConfigDict(populate_by_name=True)

    id: int
    parent_device_id: Optional[int] = Field(default=None, alias="parentDeviceId")
    organization_id: int = Field(alias="organizationId")
    location_id: Optional[int] = Field(default=None, alias="locationId")
    node_class: Optional[str] = Field(default=None, alias="nodeClass")
    node_role_id: Optional[int] = Field(default=None, alias="nodeRoleId")
    approval_status: Optional[NodeApproval] = Field(default=None, alias="approvalStatus")
    offline: Optional[bool] = False
    display_name: Optional[str] = Field(default=None, alias="displayName")
    system_name: Optional[str] = Field(default=None, alias="systemName")
    dns_name: Optional[str] = Field(default=None, alias="dnsName")
    ip_address: Optional[str] = Field(default=None, alias="ipAddress")
    public_ip: Optional[str] = Field(default=None, alias="publicIp")
    last_contact: Optional[datetime] = Field(default=None, alias="lastContact")
    last_update: Optional[datetime] = Field(default=None, alias="lastUpdate")
    last_seen: Optional[datetime] = Field(default=None, alias="lastSeen")
    created: Optional[datetime] = None
    os: Optional[OSInfo] = None
    system_info: Optional[SystemInfo] = Field(default=None, alias="systemInfo")
    processor_info: Optional[ProcessorInfo] = Field(default=None, alias="processorInfo")
    memory: Optional[MemoryInfo] = None
    tags: Optional[list[str]] = Field(default_factory=list)
    custom_fields: Optional[dict[str, Any]] = Field(default_factory=dict, alias="customFields")
    references: Optional[dict[str, Any]] = Field(default_factory=dict)

    # Inferred regional & infrastructure metadata
    region: Optional[str] = None
    country: Optional[str] = None
    location_name: Optional[str] = None
    hosting_type: Optional[str] = None
    approved_patch_count: Optional[int] = None
    approved_software_count: Optional[int] = None
    installed_patch_count: Optional[int] = None
    os_security_patch_count: Optional[int] = None
    os_security_patch_names: list[str] = Field(default_factory=list)
    approved_os_patch_names: list[str] = Field(default_factory=list)
    all_uninstalled_patch_names: list[str] = Field(default_factory=list)
    device_role: Optional[str] = None
    source: str = "ninjaone"
    intune_meta: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def preprocess_device_dict(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Map 'system' to 'systemInfo' if present
            if "system" in data and "systemInfo" not in data and "system_info" not in data:
                data["systemInfo"] = data["system"]
            cf = data.get("customFields") or data.get("custom_fields") or {}

            # Extract or infer device role from NinjaOne metadata
            role_val = (
                data.get("device_role")
                or data.get("deviceRole")
                or data.get("roleName")
                or data.get("nodeRoleName")
                or cf.get("deviceRole")
                or cf.get("role")
                or cf.get("Device Role")
                or cf.get("Server Role")
            )
            if not role_val:
                nc = str(data.get("nodeClass") or data.get("node_class") or "").upper()
                os_name = str(data.get("os", {}).get("name", "") if isinstance(data.get("os"), dict) else "").upper()
                if "WINDOWS_SERVER" in nc:
                    role_val = "Windows Server"
                elif "LINUX_SERVER" in nc:
                    role_val = "Linux Server"
                elif "WINDOWS_WORKSTATION" in nc:
                    role_val = "Windows Workstation"
                elif "LINUX_WORKSTATION" in nc:
                    role_val = "Linux Workstation"
                elif "MAC" in nc:
                    role_val = "Mac Workstation"
                elif "VMWARE_VM_HOST" in nc:
                    role_val = "VMware Host"
                elif "VMWARE_VM_GUEST" in nc:
                    role_val = "VMware Guest"
                elif "HYPER_V_VMM_HOST" in nc:
                    role_val = "Hyper-V Host"
                elif "HYPER_V_VMM_GUEST" in nc:
                    role_val = "Hyper-V Guest"
                elif "SERVER" in nc or "SERVER" in os_name:
                    role_val = "Windows Server" if "WIN" in os_name or "WIN" in nc else "Linux Server" if "LINUX" in os_name or "LINUX" in nc else "Server"
                elif "WORKSTATION" in nc:
                    role_val = "Workstation"
                else:
                    role_val = "General Server"
            data["device_role"] = role_val

            # Extract approved/pending patch count if present
            for k in [
                "approvedPatchCount",
                "approved_patch_count",
                "Approved Patch Count",
                "approvedPatches",
                "approved_patches",
                "approvedPatchesPending",
                "approved_patches_pending",
                "totalPatchesPending",
                "total_patches_pending",
                "criticalPatchesPending",
                "pendingPatches",
            ]:
                if k in cf and cf[k] is not None:
                    try:
                        v = int(cf[k])
                        if v > 0:
                            data["approved_patch_count"] = v
                            break
                    except (ValueError, TypeError):
                        pass

            # Extract approved software count if present
            for k in [
                "approvedSoftwareCount",
                "approved_software_count",
                "Approved Software Count",
                "approvedSoftware",
                "approved_software",
                "softwarePatchesPending",
                "totalSoftwarePending",
                "softwarePending",
                "software_pending",
                "pendingSoftware",
                "softwareUpdates",
            ]:
                if k in cf and cf[k] is not None:
                    try:
                        v = int(cf[k])
                        if v >= 0:
                            data["approved_software_count"] = v
                            break
                    except (ValueError, TypeError):
                        pass
        return data

    @field_validator("approval_status", mode="before")
    @classmethod
    def coerce_approval(cls, v):
        if isinstance(v, str):
            try:
                return NodeApproval(v.upper())
            except ValueError:
                return NodeApproval.PENDING
        return v

    @property
    def is_server(self) -> bool:
        """True if the device is classified as a server node."""
        server_classes = {
            DeviceClass.WINDOWS_SERVER,
            DeviceClass.LINUX_SERVER,
            DeviceClass.VMWARE_VM_HOST,
            DeviceClass.HYPER_V_VMM_HOST,
        }
        nc_upper = str(self.node_class).strip().upper() if self.node_class else ""
        try:
            if nc_upper:
                dc = DeviceClass(nc_upper)
                if dc != DeviceClass.UNKNOWN:
                    return dc in server_classes
        except (ValueError, TypeError):
            pass

        # Fallback when node_class is missing or UNKNOWN: detect "Server" in OS name or device_role
        if self.os and self.os.name and "server" in self.os.name.lower():
            return True
        if self.device_role and "server" in self.device_role.lower() and "workstation" not in self.device_role.lower():
            return True
        return False

    @property
    def os_display(self) -> str:
        """Human-friendly OS name."""
        if self.os:
            parts = [p for p in [self.os.name, self.os.release_id] if p]
            return " ".join(parts) if parts else "Unknown"
        return "Unknown"

    @property
    def is_online(self) -> bool:
        return not self.offline

    @property
    def has_uninstalled_os_security_patch(self) -> bool:
        """True if the device has 1 or more approved uninstalled OS Cumulative/Security updates."""
        return bool(self.os_security_patch_count and self.os_security_patch_count > 0)


# ---------------------------------------------------------------------------
# Activity / Patch Models
# ---------------------------------------------------------------------------

class Activity(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: Optional[int] = None
    activity_time: Optional[datetime] = Field(default=None, alias="activityTime")
    device_id: Optional[int] = Field(default=None, alias="deviceId")
    device_name: Optional[str] = Field(default=None, alias="deviceName")
    organization_id: Optional[int] = Field(default=None, alias="organizationId")
    type: Optional[str] = None
    status: Optional[str] = None
    status_code: Optional[str] = Field(default=None, alias="statusCode")
    subject: Optional[str] = None
    data: Optional[dict[str, Any]] = None
