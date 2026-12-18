import os
import sys
from pathlib import Path

import pytest

from agent_backend.platform_ports import (
    CapabilityState,
    PrivilegeState,
    PrivilegeStatus,
    ProcessExecutionState,
    ProcessLaunchSpec,
)
from agent_backend.providers import linux_process_supervisor as provider


class _PrivilegeInspector:
    def __init__(self, state=PrivilegeState.UNPRIVILEGED):
        self.state = state
        self.calls = 0

    def current_privilege(self):
        self.calls += 1
        return PrivilegeStatus(
            state=self.state,
            provider="linux-procfs",
            reason_code=(
                "NO_ACTIVE_PRIVILEGE_EVIDENCE"
                if self.state is PrivilegeState.UNPRIVILEGED
                else "PRIVILEGE_EVIDENCE_PRESENT"
            ),
        )


class _Cancellation:
    def is_set(self):
        return True


def _supervisor(tmp_path, *, privilege=None):
    executable = Path(sys.executable).resolve()
    workdir = tmp_path.resolve()
    return provider.LinuxProcessSupervisor(
        executables={"python": executable},
        working_directories={"temp": workdir},
        delegated_cgroup_root=tmp_path.resolve(),
        privilege_inspector=privilege or _PrivilegeInspector(),
    )


def test_linux_process_supervisor_is_unavailable_off_linux(monkeypatch, tmp_path):
    supervisor = _supervisor(tmp_path)
    monkeypatch.setattr(provider.sys, "platform", "win32")

    assert supervisor.capability_status.state is CapabilityState.UNAVAILABLE
    with pytest.raises(provider.LinuxProcessSupervisorError, match="unsupported"):
        supervisor.run(
            ProcessLaunchSpec(executable_id="python", working_directory_id="temp")
        )


def test_linux_process_supervisor_never_requests_elevation():
    assert provider.LinuxProcessSupervisor.can_request_elevation() is False


def test_linux_process_supervisor_requires_nonempty_fixed_registries(tmp_path):
    with pytest.raises(ValueError, match="must not be empty"):
        provider.LinuxProcessSupervisor(
            executables={},
            working_directories={"temp": tmp_path.resolve()},
            delegated_cgroup_root=tmp_path.resolve(),
        )


def test_linux_process_supervisor_rejects_relative_registry_paths(tmp_path):
    with pytest.raises(ValueError, match="absolute"):
        provider.LinuxProcessSupervisor(
            executables={"python": Path("python")},
            working_directories={"temp": tmp_path.resolve()},
            delegated_cgroup_root=tmp_path.resolve(),
        )


def test_linux_process_supervisor_fails_closed_when_privilege_is_not_unprivileged(
    monkeypatch, tmp_path
):
    inspector = _PrivilegeInspector(PrivilegeState.UNKNOWN)
    supervisor = _supervisor(tmp_path, privilege=inspector)
    monkeypatch.setattr(provider.sys, "platform", "linux")
    monkeypatch.setattr(supervisor, "_delegation_available", lambda: True)
    monkeypatch.setattr(
        provider.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("side-effect handler must not be called"),
    )

    with pytest.raises(provider.LinuxProcessSupervisorError, match="verified UNPRIVILEGED"):
        supervisor.run(
            ProcessLaunchSpec(executable_id="python", working_directory_id="temp")
        )

    assert inspector.calls == 1


def test_linux_process_supervisor_fails_closed_without_delegation(
    monkeypatch, tmp_path
):
    supervisor = _supervisor(tmp_path)
    monkeypatch.setattr(provider.sys, "platform", "linux")
    monkeypatch.setattr(supervisor, "_delegation_available", lambda: False)
    monkeypatch.setattr(
        provider.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("side-effect handler must not be called"),
    )

    with pytest.raises(provider.LinuxProcessSupervisorError, match="delegated cgroup v2"):
        supervisor.run(
            ProcessLaunchSpec(executable_id="python", working_directory_id="temp")
        )


def test_linux_process_supervisor_cancellation_before_launch_has_no_side_effect(
    monkeypatch, tmp_path
):
    supervisor = _supervisor(tmp_path)
    monkeypatch.setattr(provider.sys, "platform", "linux")
    monkeypatch.setattr(supervisor, "_delegation_available", lambda: True)
    monkeypatch.setattr(
        provider.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("cancelled request must not spawn"),
    )

    result = supervisor.run(
        ProcessLaunchSpec(executable_id="python", working_directory_id="temp"),
        cancellation=_Cancellation(),
    )

    assert result.state is ProcessExecutionState.CANCELLED
    assert result.exit_code is None


def test_linux_process_supervisor_revalidates_constructed_request(
    monkeypatch, tmp_path
):
    supervisor = _supervisor(tmp_path)
    monkeypatch.setattr(provider.sys, "platform", "linux")
    monkeypatch.setattr(supervisor, "_delegation_available", lambda: True)
    unsafe = ProcessLaunchSpec.model_construct(
        executable_id="python",
        arguments=(),
        environment={"PATH": "/attacker"},
        working_directory_id="temp",
        timeout_seconds=30,
        max_output_bytes=128,
    )
    monkeypatch.setattr(
        provider.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("invalid request must not spawn"),
    )

    with pytest.raises(ValueError, match="environment key"):
        supervisor.run(unsafe)


def test_linux_process_supervisor_redacts_common_credentials():
    value = (
        "Authorization: Bearer abc.def.ghi; "
        "password=hunter2 token:secret-value api_key =key-value"
    )

    redacted = provider._redact_output(value)

    assert "abc.def.ghi" not in redacted
    assert "hunter2" not in redacted
    assert "secret-value" not in redacted
    assert "key-value" not in redacted
    assert redacted.count("[REDACTED]") == 4


def test_linux_process_supervisor_cgroup_cleanup_requires_empty_evidence(tmp_path):
    cgroup = tmp_path / "task"
    cgroup.mkdir()
    (cgroup / "cgroup.kill").write_text("", encoding="ascii")
    (cgroup / "cgroup.events").write_text("populated 0\nfrozen 0\n", encoding="ascii")
    (cgroup / "cgroup.procs").write_text("", encoding="ascii")

    provider.LinuxProcessSupervisor._write_control(cgroup / "cgroup.kill", "1")

    assert (cgroup / "cgroup.kill").read_text(encoding="ascii") == "1"
    assert provider.LinuxProcessSupervisor._is_empty(cgroup)


def test_linux_process_supervisor_refuses_cleanup_when_processes_remain(tmp_path):
    cgroup = tmp_path / "task"
    cgroup.mkdir()
    (cgroup / "cgroup.kill").write_text("", encoding="ascii")
    (cgroup / "cgroup.events").write_text("populated 1\nfrozen 0\n", encoding="ascii")
    (cgroup / "cgroup.procs").write_text("1234\n", encoding="ascii")

    assert provider.LinuxProcessSupervisor._is_empty(cgroup) is False


def test_linux_process_supervisor_result_is_bounded_and_redacted():
    result = provider.LinuxProcessSupervisor._result(
        ProcessExecutionState.SUCCEEDED,
        0,
        b"token=secret-value",
        b"",
        False,
        0.0,
        32,
    )

    assert result.redaction_applied is True
    assert "secret-value" not in result.stdout
    assert len(result.stdout.encode("utf-8")) <= 32
