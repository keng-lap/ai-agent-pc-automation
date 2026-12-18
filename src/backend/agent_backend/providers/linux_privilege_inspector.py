"""Read-only Linux UID and capability inspection.

This provider is deliberately independent from process execution and never
requests elevation. Incomplete or malformed host evidence returns UNKNOWN.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from ..platform_ports import PrivilegeState, PrivilegeStatus

_PROVIDER = "linux-procfs"
_CAPABILITY_FIELDS = ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")
_HEX_CAPABILITIES = re.compile(r"^[0-9a-fA-F]{1,64}$")


class LinuxPrivilegeInspector:
    """Inspect real/effective/saved UIDs and Linux process capability sets."""

    def current_privilege(self) -> PrivilegeStatus:
        if sys.platform != "linux":
            return PrivilegeStatus(
                state=PrivilegeState.UNSUPPORTED,
                provider=_PROVIDER,
                reason_code="LINUX_ONLY",
            )

        try:
            uids = os.getresuid()
            if (
                not isinstance(uids, tuple)
                or len(uids) != 3
                or any(type(uid) is not int or uid < 0 for uid in uids)
            ):
                raise ValueError("UID evidence is malformed")
        except (AttributeError, OSError, TypeError, ValueError):
            return self._unknown("UID_INSPECTION_FAILED")

        try:
            capabilities = self._read_capability_sets()
        except (OSError, UnicodeError, ValueError):
            return self._unknown("CAPABILITY_INSPECTION_FAILED")

        evidence: list[str] = []
        if any(uid == 0 for uid in uids):
            evidence.append("ROOT_UID_PRESENT")

        for field in ("CapInh", "CapPrm", "CapEff", "CapAmb"):
            if capabilities[field] != 0:
                evidence.append(f"{field.upper()}_PRESENT")

        if evidence:
            return PrivilegeStatus(
                state=PrivilegeState.PRIVILEGED,
                provider=_PROVIDER,
                reason_code="PRIVILEGE_EVIDENCE_PRESENT",
                evidence=tuple(evidence),
            )

        return PrivilegeStatus(
            state=PrivilegeState.UNPRIVILEGED,
            provider=_PROVIDER,
            reason_code="NO_ACTIVE_PRIVILEGE_EVIDENCE",
            evidence=("NON_ROOT_UIDS", "ACTIVE_CAPABILITY_SETS_EMPTY"),
        )

    def can_request_elevation(self) -> bool:
        """The agent never requests or initiates elevation on Linux."""
        return False

    @staticmethod
    def _unknown(reason_code: str) -> PrivilegeStatus:
        return PrivilegeStatus(
            state=PrivilegeState.UNKNOWN,
            provider=_PROVIDER,
            reason_code=reason_code,
        )

    @staticmethod
    def _read_capability_sets() -> dict[str, int]:
        """Read the kernel-provided capability masks without shelling out."""
        content = Path("/proc/self/status").read_text(encoding="ascii")
        parsed: dict[str, int] = {}
        for line in content.splitlines():
            key, separator, value = line.partition(":")
            if key not in _CAPABILITY_FIELDS:
                continue
            value = value.strip()
            if not separator or not _HEX_CAPABILITIES.fullmatch(value):
                raise ValueError("Linux capability evidence is malformed")
            parsed[key] = int(value, 16)

        if set(parsed) != set(_CAPABILITY_FIELDS):
            raise ValueError("Linux capability evidence is incomplete")
        return parsed
