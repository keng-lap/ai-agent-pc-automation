from __future__ import annotations

import sys

import pytest

from agent_backend.platform_ports import PrivilegeState
from agent_backend.providers.linux_privilege_inspector import LinuxPrivilegeInspector


@pytest.fixture
def inspector(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    # Windows does not expose os.getresuid; provide the POSIX API used by
    # this Linux-only provider so its behavior can be tested cross-platform.
    monkeypatch.setattr(
        "agent_backend.providers.linux_privilege_inspector.os.getresuid",
        lambda: (1000, 1000, 1000),
        raising=False,
    )
    return LinuxPrivilegeInspector()


def _capability_status(**overrides):
    values = {
        "CapInh": "0000000000000000",
        "CapPrm": "0000000000000000",
        "CapEff": "0000000000000000",
        "CapBnd": "000001ffffffffff",
        "CapAmb": "0000000000000000",
    }
    values.update(overrides)
    return "\n".join(f"{key}:\t{value}" for key, value in values.items())


def test_non_root_with_empty_active_capability_sets_is_unprivileged(
    inspector, monkeypatch
):
    monkeypatch.setattr("agent_backend.providers.linux_privilege_inspector.os.getresuid", lambda: (1000, 1000, 1000))
    monkeypatch.setattr(inspector, "_read_capability_sets", lambda: {
        "CapInh": 0, "CapPrm": 0, "CapEff": 0,
        "CapBnd": 0x1FFFFFFFFFF, "CapAmb": 0,
    })

    status = inspector.current_privilege()

    assert status.state is PrivilegeState.UNPRIVILEGED
    assert status.reason_code == "NO_ACTIVE_PRIVILEGE_EVIDENCE"
    assert inspector.can_request_elevation() is False


@pytest.mark.parametrize("uids", [(0, 0, 0), (1000, 0, 1000), (1000, 1000, 0)])
def test_any_root_uid_is_privileged(inspector, monkeypatch, uids):
    monkeypatch.setattr("agent_backend.providers.linux_privilege_inspector.os.getresuid", lambda: uids)
    monkeypatch.setattr(inspector, "_read_capability_sets", lambda: {
        "CapInh": 0, "CapPrm": 0, "CapEff": 0, "CapBnd": 0, "CapAmb": 0,
    })

    assert inspector.current_privilege().state is PrivilegeState.PRIVILEGED


@pytest.mark.parametrize("field", ["CapInh", "CapPrm", "CapEff", "CapAmb"])
def test_any_active_capability_set_is_privileged(inspector, monkeypatch, field):
    monkeypatch.setattr("agent_backend.providers.linux_privilege_inspector.os.getresuid", lambda: (1000, 1000, 1000))
    values = {"CapInh": 0, "CapPrm": 0, "CapEff": 0, "CapBnd": 0, "CapAmb": 0}
    values[field] = 1 << 12
    monkeypatch.setattr(inspector, "_read_capability_sets", lambda: values)

    status = inspector.current_privilege()

    assert status.state is PrivilegeState.PRIVILEGED
    assert f"{field.upper()}_PRESENT" in status.evidence


def test_bounding_set_alone_does_not_mean_current_privilege(inspector, monkeypatch):
    monkeypatch.setattr("agent_backend.providers.linux_privilege_inspector.os.getresuid", lambda: (1000, 1000, 1000))
    monkeypatch.setattr(inspector, "_read_capability_sets", lambda: {
        "CapInh": 0, "CapPrm": 0, "CapEff": 0,
        "CapBnd": 0x1FFFFFFFFFF, "CapAmb": 0,
    })

    assert inspector.current_privilege().state is PrivilegeState.UNPRIVILEGED


def test_uid_inspection_failure_returns_unknown(inspector, monkeypatch):
    def fail():
        raise OSError("sensitive low-level detail")

    monkeypatch.setattr("agent_backend.providers.linux_privilege_inspector.os.getresuid", fail)

    status = inspector.current_privilege()

    assert status.state is PrivilegeState.UNKNOWN
    assert status.reason_code == "UID_INSPECTION_FAILED"
    assert "sensitive" not in str(status.model_dump())


def test_incomplete_or_malformed_capability_evidence_returns_unknown(inspector, monkeypatch):
    monkeypatch.setattr("agent_backend.providers.linux_privilege_inspector.os.getresuid", lambda: (1000, 1000, 1000))
    monkeypatch.setattr(inspector, "_read_capability_sets", lambda: (_ for _ in ()).throw(ValueError("bad")))

    assert inspector.current_privilege().state is PrivilegeState.UNKNOWN


def test_non_linux_host_reports_unsupported(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")

    status = LinuxPrivilegeInspector().current_privilege()

    assert status.state is PrivilegeState.UNSUPPORTED
    assert status.reason_code == "LINUX_ONLY"
