"""
Microsoft Intune CSV / Excel Import Loader, Validator, and Isolated Store.

Completely isolated from NinjaOne API credentials, caches, and device IDs:
- Reads Intune Devices (.csv/.xlsx) & Intune Patching (.csv/.xlsx) from
  either browser dcc.Upload payloads (in-memory) or git-ignored data/imports/.
- Translates vendor-specific columns via config.yaml (`imports:` section).
- Validates required columns, deduplicates rows, parses Excel serial dates
  and string timestamps, and resolves Country & Region (NAM/EME/APJ/LAM)
  using Country, Region, Autopatch group, and Device name prefix rules.
- Emits standard Device objects (source="intune", negative IDs) so the
  existing metrics engine, filters, charts, and exports work seamlessly.
"""

from __future__ import annotations

import base64
import fnmatch
import io
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import yaml

from src.api.models import Device, OSInfo, Organization, SystemInfo


_EXCEL_EPOCH = datetime(1899, 12, 30, tzinfo=timezone.utc)
INTUNE_ORG_ID = 999001
INTUNE_ORG_NAME = "MS Intune Workstations"


def _load_imports_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load the `imports:` block from config.yaml with safe defaults."""
    candidates = []
    if config_path:
        candidates.append(Path(config_path))
    candidates.append(Path(os.getcwd()) / "config.yaml")
    candidates.append(Path(__file__).resolve().parents[2] / "config.yaml")

    for p in candidates:
        if p.exists():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    cfg = yaml.safe_load(f) or {}
                if isinstance(cfg, dict) and "imports" in cfg:
                    return cfg["imports"] or {}
            except Exception:
                pass
    return {}


def parse_intune_date(val: Any) -> Optional[datetime]:
    """Parse Excel serial date numbers (e.g. 46363.35657) or string timestamps into UTC datetime."""
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in ("nan", "nat", "none", "null", "not applicable"):
        return None

    # 1. Excel serial date number (e.g. 46363.35657)
    try:
        num = float(s)
        if 20000.0 <= num <= 90000.0:
            return _EXCEL_EPOCH + timedelta(days=num)
    except (ValueError, TypeError):
        pass

    # 2. Explicit string formats (including Intune's "12/07/2026, 08:30 PM")
    for fmt in (
        "%m/%d/%Y, %I:%M %p",
        "%m/%d/%Y, %I:%M:%S %p",
        "%m/%d/%Y %I:%M %p",
        "%m/%d/%Y %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%d",
        "%d/%m/%Y %H:%M",
    ):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass

    # 3. Pandas fallback
    try:
        dt = pd.to_datetime(s, utc=True, errors="coerce")
        if pd.notna(dt):
            return dt.to_pydatetime()
    except Exception:
        pass
    return None


def _read_tabular_bytes(raw_bytes: bytes, filename: str) -> pd.DataFrame:
    """Read CSV or Excel bytes into a string-typed DataFrame."""
    lower = (filename or "").lower()
    buf = io.BytesIO(raw_bytes)
    if lower.endswith((".xlsx", ".xls")):
        return pd.read_excel(buf, dtype=str, keep_default_na=False, engine="openpyxl")
    return pd.read_csv(buf, dtype=str, keep_default_na=False)


def _decode_dash_upload(contents: str) -> bytes:
    """Decode Dash dcc.Upload base64 data URI."""
    if "," in contents:
        _, b64 = contents.split(",", 1)
    else:
        b64 = contents
    return base64.b64decode(b64)


def _resolve_columns(
    df: pd.DataFrame,
    col_spec: dict[str, list[str]],
    required_keys: list[str],
) -> tuple[pd.DataFrame, list[str]]:
    """
    Map raw DataFrame columns to canonical keys using config.yaml aliases.
    Returns (mapped_df, validation_errors).
    """
    raw_lookup = {str(c).strip().lower(): c for c in df.columns}
    mapped = pd.DataFrame(index=df.index)
    errors: list[str] = []

    for canonical, aliases in col_spec.items():
        alias_list = aliases if isinstance(aliases, list) else [aliases]
        matched_raw = None
        for alias in alias_list:
            key = str(alias).strip().lower()
            if key in raw_lookup:
                matched_raw = raw_lookup[key]
                break
        if matched_raw is not None:
            mapped[canonical] = df[matched_raw].astype(str).str.strip()
        else:
            mapped[canonical] = ""
            if canonical in required_keys:
                expected_label = alias_list[0] if alias_list else canonical
                errors.append(f"missing column: {expected_label}")

    return mapped, errors


def _normalize_country_and_region(
    raw_country: str,
    raw_region: str,
    autopatch_group: str,
    device_name: str,
    cfg: dict[str, Any],
) -> tuple[str, str]:
    """
    Resolve canonical Country and Region (NAM, EME, APJ, LAM) using:
    1. Explicit Country & Region from Intune Devices
    2. Autopatch group (e.g. "Belgium Devices", "HongKong Devices")
    3. Device name prefix (e.g. "AVDUS...", "AVDUK...", "AVDCA...")
    """
    c_aliases = {str(k).strip().upper(): str(v).strip() for k, v in (cfg.get("country_aliases") or {}).items()}
    r_aliases = {str(k).strip().upper(): str(v).strip() for k, v in (cfg.get("region_aliases") or {}).items()}
    c_to_r = {str(k).strip(): str(v).strip() for k, v in (cfg.get("country_to_region") or {}).items()}
    ap_map = {str(k).strip().lower(): str(v).strip() for k, v in (cfg.get("autopatch_group_country_map") or {}).items()}
    prefix_map = {str(k).strip().upper(): str(v).strip() for k, v in (cfg.get("device_prefix_country_map") or {}).items()}

    country = ""
    c_clean = (raw_country or "").strip()
    if c_clean:
        country = c_aliases.get(c_clean.upper(), c_clean)

    # Fallback 1: Autopatch group (e.g. "Australia Devices" -> "Australia", "HongKong Devices" -> "Hong Kong")
    if not country and autopatch_group:
        ap_clean = autopatch_group.strip()
        if ap_clean.lower() in ap_map:
            country = ap_map[ap_clean.lower()]
        elif ap_clean.lower().endswith(" devices"):
            candidate = ap_clean[:-8].strip()
            country = c_aliases.get(candidate.upper(), candidate)

    # Fallback 2: Device name prefix (e.g. AVDUS, AVDUK, CCC-USD)
    if not country and device_name:
        dn_upper = device_name.strip().upper()
        for prefix, mapped_country in prefix_map.items():
            if dn_upper.startswith(prefix):
                country = mapped_country
                break

    region = ""
    r_clean = (raw_region or "").strip()
    if r_clean:
        region = r_aliases.get(r_clean.upper(), r_clean.upper())

    if not region and country:
        region = c_to_r.get(country, "")

    return (country or "Unknown"), (region or "NAM")


def _format_windows_os_name(win_ver: str, build_ver: str, os_ver: str) -> str:
    """Normalize 'Windows10' + '1809' into 'Windows 10 1809' for OS EOL matching."""
    wv = (win_ver or "").strip()
    bv = (build_ver or "").strip()
    ov = (os_ver or "").strip()
    wv_low = wv.lower().replace(" ", "")
    if wv_low == "windows10":
        base = "Windows 10"
    elif wv_low == "windows11":
        base = "Windows 11"
    elif wv:
        base = wv
    elif ov.startswith("22") or ov.startswith("26"):
        base = "Windows 11"
    elif ov.startswith("17") or ov.startswith("18") or ov.startswith("19"):
        base = "Windows 10"
    else:
        base = "Windows"
    return f"{base} {bv}".strip() if bv else base


@dataclass
class IntuneImportSnapshot:
    """Holds validated Intune workstation devices, freshness metadata, and validation messages."""

    devices: list[Device] = field(default_factory=list)
    organizations: list[Organization] = field(default_factory=lambda: [Organization(id=INTUNE_ORG_ID, name=INTUNE_ORG_NAME)])
    rows: list[dict[str, Any]] = field(default_factory=list)
    devices_filename: Optional[str] = None
    patching_filename: Optional[str] = None
    exported_at: Optional[datetime] = None
    file_age_days: int = 0
    is_stale_file: bool = False
    stale_warning_days: int = 7
    stale_checkin_days: int = 14
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    source_mode: str = "none"  # "none" | "upload" | "folder"

    @property
    def has_data(self) -> bool:
        return len(self.devices) > 0

    @property
    def snapshot_label(self) -> str:
        if not self.has_data:
            return "No Intune snapshot loaded"
        dt_str = self.exported_at.strftime("%Y-%m-%d") if self.exported_at else "unknown date"
        age_str = f"{self.file_age_days}d old" if self.exported_at else "age unknown"
        return f"Imported file, exported on {dt_str} ({age_str})"


def build_intune_snapshot(
    devices_bytes: Optional[bytes] = None,
    devices_filename: Optional[str] = None,
    devices_mtime: Optional[datetime] = None,
    patching_bytes: Optional[bytes] = None,
    patching_filename: Optional[str] = None,
    patching_mtime: Optional[datetime] = None,
    source_mode: str = "upload",
    config_path: str | Path | None = None,
) -> IntuneImportSnapshot:
    """
    Parse, validate, deduplicate, join, and normalize Intune Devices + Intune Patching files
    into an IntuneImportSnapshot of standard Device(source='intune') records.
    """
    cfg = _load_imports_config(config_path)
    stale_warn_days = int(cfg.get("stale_warning_days", 7))
    stale_checkin_days = int(cfg.get("stale_checkin_days", 14))
    now = datetime.now(timezone.utc)

    errors: list[str] = []
    warnings: list[str] = []

    dev_df = pd.DataFrame()
    patch_df = pd.DataFrame()

    if devices_bytes is not None and devices_filename:
        try:
            raw_dev = _read_tabular_bytes(devices_bytes, devices_filename)
            dev_cfg = cfg.get("intune_devices") or {}
            dev_df, dev_errs = _resolve_columns(
                raw_dev,
                dev_cfg.get("columns") or {},
                dev_cfg.get("required") or ["device_name", "serial_number"],
            )
            if dev_errs:
                errors.extend([f"{devices_filename}: {e}" for e in dev_errs])
        except Exception as e:
            errors.append(f"Failed to read {devices_filename}: {e}")

    if patching_bytes is not None and patching_filename:
        try:
            raw_patch = _read_tabular_bytes(patching_bytes, patching_filename)
            patch_cfg = cfg.get("intune_patching") or {}
            patch_df, patch_errs = _resolve_columns(
                raw_patch,
                patch_cfg.get("columns") or {},
                patch_cfg.get("required") or ["device_name", "update_status"],
            )
            if patch_errs:
                errors.extend([f"{patching_filename}: {e}" for e in patch_errs])
        except Exception as e:
            errors.append(f"Failed to read {patching_filename}: {e}")

    if errors:
        return IntuneImportSnapshot(
            devices_filename=devices_filename,
            patching_filename=patching_filename,
            stale_warning_days=stale_warn_days,
            stale_checkin_days=stale_checkin_days,
            errors=errors,
            warnings=warnings,
            source_mode=source_mode,
        )

    # Deduplicate Devices (prefer latest Last check-in)
    if not dev_df.empty:
        dev_df["_parsed_checkin"] = dev_df["last_check_in"].apply(parse_intune_date)
        dev_df["_dedup_key"] = dev_df.apply(
            lambda r: (r["serial_number"] or r["device_name"]).strip().lower(), axis=1
        )
        dev_df = dev_df[dev_df["_dedup_key"] != ""]
        dev_df = dev_df.sort_values(by="_parsed_checkin", ascending=False, na_position="last")
        before_cnt = len(dev_df)
        dev_df = dev_df.drop_duplicates(subset=["_dedup_key"], keep="first").reset_index(drop=True)
        if len(dev_df) < before_cnt:
            warnings.append(f"Dropped {before_cnt - len(dev_df)} duplicate rows from {devices_filename}.")

    # Deduplicate Patching (prefer latest Intune last check-in time)
    if not patch_df.empty:
        patch_df["_parsed_checkin"] = patch_df["intune_last_check_in_time"].apply(parse_intune_date)
        patch_df["_dedup_key"] = patch_df.apply(
            lambda r: (r["serial_number"] or r["device_name"]).strip().lower(), axis=1
        )
        patch_df = patch_df[patch_df["_dedup_key"] != ""]
        patch_df = patch_df.sort_values(by="_parsed_checkin", ascending=False, na_position="last")
        before_p = len(patch_df)
        patch_df = patch_df.drop_duplicates(subset=["_dedup_key"], keep="first").reset_index(drop=True)
        if len(patch_df) < before_p:
            warnings.append(f"Dropped {before_p - len(patch_df)} duplicate rows from {patching_filename}.")

    # Index patching rows by serial_number and normalized device_name
    patch_by_serial: dict[str, dict[str, Any]] = {}
    patch_by_name: dict[str, dict[str, Any]] = {}
    for _, pr in patch_df.iterrows():
        rec = pr.to_dict()
        sn = str(rec.get("serial_number") or "").strip().lower()
        dn = str(rec.get("device_name") or "").strip().lower()
        if sn:
            patch_by_serial[sn] = rec
        if dn:
            patch_by_name[dn] = rec

    matched_patch_names: set[str] = set()
    combined_records: list[dict[str, Any]] = []

    for _, dr in dev_df.iterrows():
        drec = dr.to_dict()
        sn = str(drec.get("serial_number") or "").strip().lower()
        dn = str(drec.get("device_name") or "").strip().lower()
        prec = (patch_by_serial.get(sn) if sn else None) or patch_by_name.get(dn) or {}
        if prec:
            p_dn = str(prec.get("device_name") or "").strip().lower()
            if p_dn:
                matched_patch_names.add(p_dn)
        combined_records.append({**prec, **drec, "_patch": prec})

    # Include patching-only rows not present in Intune Devices
    for _, pr in patch_df.iterrows():
        prec = pr.to_dict()
        dn = str(prec.get("device_name") or "").strip().lower()
        if dn and dn not in matched_patch_names:
            combined_records.append({**prec, "_patch": prec})

    # Build normalized Device objects
    devices: list[Device] = []
    display_rows: list[dict[str, Any]] = []

    for idx, rec in enumerate(combined_records):
        prec = rec.get("_patch") or {}
        dev_name = str(rec.get("device_name") or f"Intune-WS-{idx + 1}").strip()
        serial = str(rec.get("serial_number") or prec.get("serial_number") or "").strip()
        upn = str(rec.get("primary_user_upn") or "").strip()
        autopatch_group = str(prec.get("autopatch_group") or rec.get("autopatch_group") or "").strip()

        country, region = _normalize_country_and_region(
            raw_country=str(rec.get("country") or ""),
            raw_region=str(rec.get("region") or ""),
            autopatch_group=autopatch_group,
            device_name=dev_name,
            cfg=cfg,
        )

        last_dt = parse_intune_date(rec.get("last_check_in")) or parse_intune_date(prec.get("intune_last_check_in_time"))
        days_since_checkin = (now - last_dt).days if last_dt else None
        is_stale_checkin = days_since_checkin is not None and days_since_checkin > stale_checkin_days

        os_name = _format_windows_os_name(
            str(rec.get("windows_version") or ""),
            str(rec.get("build_version") or ""),
            str(rec.get("os_version") or ""),
        )

        update_status = str(prec.get("update_status") or "").strip()
        update_low = update_status.lower()
        readiness = str(prec.get("readiness") or "").strip()
        hex_err = str(prec.get("hex_error_code") or "").strip()
        alerts_raw = str(prec.get("alerts") or "0").strip()
        try:
            alerts_cnt = int(float(alerts_raw)) if alerts_raw else 0
        except (ValueError, TypeError):
            alerts_cnt = 1 if alerts_raw else 0

        is_not_up_to_date = (
            "not up to date" in update_low
            or "pending" in update_low
            or "fail" in update_low
            or bool(hex_err)
        )
        pending_cnt = 1 if is_not_up_to_date else 0

        installed_rel = str(prec.get("installed_release") or "").strip()
        target_rel = str(prec.get("target_release") or "").strip()
        uninstalled_names = []
        if is_not_up_to_date:
            label = f"Windows Update ({target_rel or 'Target Release'})"
            if hex_err:
                label = f"{label} [{hex_err}]"
            uninstalled_names.append(label)

        intune_meta = {
            "primary_user_upn": upn,
            "serial_number": serial,
            "model": str(rec.get("model") or "").strip(),
            "manufacturer": str(rec.get("manufacturer") or "").strip(),
            "windows_version": str(rec.get("windows_version") or "").strip(),
            "build_version": str(rec.get("build_version") or prec.get("build_number") or "").strip(),
            "update_status": update_status or "Unknown",
            "installed_release": installed_rel,
            "target_release": target_rel,
            "applied_policy": str(prec.get("applied_policy") or "").strip(),
            "autopatch_group": autopatch_group,
            "update_ring_policy": str(prec.get("update_ring_policy") or "").strip(),
            "readiness": readiness,
            "alerts": alerts_cnt,
            "client_state": str(prec.get("client_state") or "").strip(),
            "hex_error_code": hex_err,
            "extended_security": str(prec.get("extended_security") or "").strip(),
            "last_check_in_str": last_dt.strftime("%Y-%m-%d %H:%M UTC") if last_dt else "Unknown",
            "days_since_checkin": days_since_checkin,
            "is_stale_checkin": is_stale_checkin,
        }

        dev = Device(
            id=-(100000 + idx),
            organizationId=INTUNE_ORG_ID,
            nodeClass="WINDOWS_WORKSTATION",
            offline=is_stale_checkin,
            displayName=dev_name,
            systemName=dev_name,
            lastContact=last_dt,
            os=OSInfo(
                name=os_name,
                manufacturer=str(rec.get("manufacturer") or "") or None,
                version=str(rec.get("os_version") or "") or None,
                buildNumber=str(prec.get("build_number") or rec.get("build_version") or "") or None,
                releaseId=str(rec.get("build_version") or "") or None,
            ),
            systemInfo=SystemInfo(
                name=dev_name,
                manufacturer=str(rec.get("manufacturer") or "") or None,
                model=str(rec.get("model") or "") or None,
                biosSerialNumber=serial or None,
            ),
            region=region,
            country=country,
            location_name=country,
            approved_patch_count=pending_cnt,
            os_security_patch_count=pending_cnt,
            os_security_patch_names=uninstalled_names,
            all_uninstalled_patch_names=uninstalled_names,
            installed_patch_count=1 if (update_low == "up to date") else 0,
            device_role="Workstation",
            source="intune",
            intune_meta=intune_meta,
        )
        devices.append(dev)

        display_rows.append({
            "device_name": dev_name,
            "primary_user_upn": upn,
            "serial_number": serial,
            "country": country,
            "region": region,
            "os_name": os_name,
            "update_status": update_status or "Not Reported",
            "installed_release": installed_rel or "N/A",
            "target_release": target_rel or "N/A",
            "autopatch_group": autopatch_group or "N/A",
            "update_ring_policy": intune_meta["update_ring_policy"] or "N/A",
            "readiness": readiness or "N/A",
            "alerts": alerts_cnt,
            "hex_error_code": hex_err,
            "last_check_in": intune_meta["last_check_in_str"],
            "is_stale_checkin": is_stale_checkin,
        })

    # Determine export/snapshot timestamp (prefer latest file mtime, else now)
    mtimes = [m for m in (devices_mtime, patching_mtime) if m is not None]
    exported_at = max(mtimes) if mtimes else now
    file_age_days = max(0, (now - exported_at).days)
    is_stale_file = file_age_days > stale_warn_days

    return IntuneImportSnapshot(
        devices=devices,
        rows=display_rows,
        devices_filename=devices_filename,
        patching_filename=patching_filename,
        exported_at=exported_at,
        file_age_days=file_age_days,
        is_stale_file=is_stale_file,
        stale_warning_days=stale_warn_days,
        stale_checkin_days=stale_checkin_days,
        errors=errors,
        warnings=warnings,
        source_mode=source_mode,
    )


class IntuneImportStore:
    """Thread-safe in-memory store for MS Intune CSV/XLSX imports, isolated from NinjaOne."""

    def __init__(self):
        self._lock = threading.Lock()
        self._devices_bytes: Optional[bytes] = None
        self._devices_filename: Optional[str] = None
        self._devices_mtime: Optional[datetime] = None
        self._patching_bytes: Optional[bytes] = None
        self._patching_filename: Optional[str] = None
        self._patching_mtime: Optional[datetime] = None
        self._snapshot = IntuneImportSnapshot()
        self.load_from_folder()

    def get_snapshot(self) -> IntuneImportSnapshot:
        with self._lock:
            return self._snapshot

    def set_uploaded_file(self, kind: str, contents: str, filename: str) -> IntuneImportSnapshot:
        """Store an uploaded CSV/XLSX file in memory and rebuild the Intune snapshot."""
        raw = _decode_dash_upload(contents)
        now = datetime.now(timezone.utc)
        with self._lock:
            if kind == "devices":
                self._devices_bytes = raw
                self._devices_filename = filename
                self._devices_mtime = now
            else:
                self._patching_bytes = raw
                self._patching_filename = filename
                self._patching_mtime = now

            self._snapshot = build_intune_snapshot(
                devices_bytes=self._devices_bytes,
                devices_filename=self._devices_filename,
                devices_mtime=self._devices_mtime,
                patching_bytes=self._patching_bytes,
                patching_filename=self._patching_filename,
                patching_mtime=self._patching_mtime,
                source_mode="upload",
            )
            return self._snapshot

    def load_from_folder(self, folder_path: str | Path | None = None) -> IntuneImportSnapshot:
        """Scan data/imports/ for matching Intune Devices and Intune Patching CSV/XLSX files."""
        cfg = _load_imports_config()
        folder = Path(folder_path or cfg.get("folder") or "data/imports")
        if not folder.exists() or not folder.is_dir():
            return self._snapshot

        dev_patterns = cfg.get("devices_file_patterns") or ["*device*.csv", "*device*.xlsx"]
        patch_patterns = cfg.get("patching_file_patterns") or ["*patch*.csv", "*patch*.xlsx"]

        def _find_latest(patterns: list[str]) -> Optional[Path]:
            matches = []
            for p in folder.iterdir():
                if not p.is_file():
                    continue
                if any(fnmatch.fnmatch(p.name.lower(), pat.lower()) for pat in patterns):
                    matches.append(p)
            if not matches:
                return None
            return max(matches, key=lambda x: x.stat().st_mtime)

        dev_file = _find_latest(dev_patterns)
        patch_file = _find_latest(patch_patterns)
        if not dev_file and not patch_file:
            return self._snapshot

        with self._lock:
            if dev_file:
                self._devices_bytes = dev_file.read_bytes()
                self._devices_filename = dev_file.name
                self._devices_mtime = datetime.fromtimestamp(dev_file.stat().st_mtime, tz=timezone.utc)
            if patch_file:
                self._patching_bytes = patch_file.read_bytes()
                self._patching_filename = patch_file.name
                self._patching_mtime = datetime.fromtimestamp(patch_file.stat().st_mtime, tz=timezone.utc)

            self._snapshot = build_intune_snapshot(
                devices_bytes=self._devices_bytes,
                devices_filename=self._devices_filename,
                devices_mtime=self._devices_mtime,
                patching_bytes=self._patching_bytes,
                patching_filename=self._patching_filename,
                patching_mtime=self._patching_mtime,
                source_mode="folder",
            )
            return self._snapshot

    def clear(self) -> IntuneImportSnapshot:
        with self._lock:
            self._devices_bytes = None
            self._devices_filename = None
            self._devices_mtime = None
            self._patching_bytes = None
            self._patching_filename = None
            self._patching_mtime = None
            self._snapshot = IntuneImportSnapshot()
            return self._snapshot


intune_store = IntuneImportStore()
