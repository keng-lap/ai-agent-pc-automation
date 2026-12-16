import os
import sys
from pathlib import Path

import pytest

from agent_backend.platform_ports import (
    CapabilityState,
    ProcessExecutionState,
    ProcessLaunchSpec,
    PrivilegeState,
    PrivilegeStatus,
)
from agent_backend.windows_process_supervisor import (
    WindowsProcessSupervisor,
    WindowsProcessSupervisorError,
    _redact_output,
)


def test_windows_process_supervisor_reports_unavailable_off_windows(monkeypatch, tmp_path):
    monkeypatch.setattr("agent_backend.windows_process_supervisor.os.name", "posix")
    supervisor = WindowsProcessSupervisor(
        executables={"python": tmp_path / "python.exe"},
        working_directories={"temp": tmp_path},
    )

    assert supervisor.capability_status.state is CapabilityState.UNAVAILABLE
    with pytest.raises(WindowsProcessSupervisorError, match="unsupported"):
        supervisor.run(ProcessLaunchSpec(executable_id="python", working_directory_id="temp"))


def test_windows_process_supervisor_rejects_relative_registry_paths(tmp_path):
    with pytest.raises(ValueError, match="absolute"):
        WindowsProcessSupervisor(
            executables={"python": Path("python.exe")},
            working_directories={"temp": tmp_path},
        )


def test_windows_process_supervisor_requires_nonempty_fixed_registries(tmp_path):
    with pytest.raises(ValueError, match="must not be empty"):
        WindowsProcessSupervisor(
            executables={},
            working_directories={"temp": tmp_path},
        )


def test_windows_process_supervisor_redacts_common_credential_forms():
    output = (
        "Authorization: Bearer abc.def.ghi; "
        "password=hunter2 token:secret-value api_key =key-value"
    )

    redacted = _redact_output(output)

    assert "abc.def.ghi" not in redacted
    assert "hunter2" not in redacted
    assert "secret-value" not in redacted
    assert "key-value" not in redacted
    assert redacted.count("[REDACTED]") == 4


def test_windows_process_supervisor_never_requests_elevation():
    assert WindowsProcessSupervisor.can_request_elevation() is False


@pytest.mark.skipif(os.name != "nt", reason="native Windows process APIs are required")
def test_windows_process_supervisor_runs_fixed_synthetic_child_and_bounds_output(tmp_path):
    executable = Path(sys.executable).resolve()
    supervisor = WindowsProcessSupervisor(
        executables={"python": executable},
        working_directories={"temp": tmp_path.resolve()},
    )
    request = ProcessLaunchSpec(
        executable_id="python",
        arguments=("-m", "pip", "--version"),
        environment={"LANG": "C"},
        working_directory_id="temp",
        timeout_seconds=30,
        max_output_bytes=64,
    )

    result = supervisor.run(request)

    assert result.state is ProcessExecutionState.SUCCEEDED
    assert result.exit_code == 0
    assert result.redaction_applied is True
    assert len(result.stdout.encode("utf-8")) <= 64
    assert result.output_truncated is True


def test_windows_process_supervisor_fails_closed_on_unknown_backend_privilege(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor

    monkeypatch.setattr(windows_process_supervisor.os, "name", "nt")
    supervisor = WindowsProcessSupervisor(
        executables={"python": tmp_path / "python.exe"},
        working_directories={"temp": tmp_path},
    )
    monkeypatch.setattr(
        supervisor,
        "privilege_status",
        lambda: PrivilegeStatus(
            state=PrivilegeState.UNKNOWN,
            provider="windows-token",
            reason_code="TOKEN_INSPECTION_FAILED",
        ),
    )

    with pytest.raises(WindowsProcessSupervisorError, match="verified UNPRIVILEGED"):
        supervisor.run(ProcessLaunchSpec(executable_id="python", working_directory_id="temp"))


def test_windows_process_supervisor_rejects_unknown_executable_registry_id(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor

    monkeypatch.setattr(windows_process_supervisor.os, "name", "nt")
    supervisor = WindowsProcessSupervisor(
        executables={"python": tmp_path / "python.exe"},
        working_directories={"temp": tmp_path},
    )
    monkeypatch.setattr(
        supervisor,
        "privilege_status",
        lambda: PrivilegeStatus(
            state=PrivilegeState.UNPRIVILEGED,
            provider="windows-token",
            reason_code="TOKEN_NOT_ELEVATED",
            evidence=("TOKEN_ELEVATION",),
        ),
    )

    with pytest.raises(WindowsProcessSupervisorError, match="unknown executable"):
        supervisor.run(ProcessLaunchSpec(executable_id="other", working_directory_id="temp"))


def test_windows_process_supervisor_revalidates_constructed_request_before_native_calls(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor

    monkeypatch.setattr(windows_process_supervisor.os, "name", "nt")
    supervisor = WindowsProcessSupervisor(
        executables={"python": tmp_path / "python.exe"},
        working_directories={"temp": tmp_path},
    )
    monkeypatch.setattr(
        supervisor,
        "privilege_status",
        lambda: PrivilegeStatus(
            state=PrivilegeState.UNPRIVILEGED,
            provider="windows-token",
            reason_code="TOKEN_NOT_ELEVATED",
            evidence=("TOKEN_ELEVATION",),
        ),
    )
    unsafe_request = ProcessLaunchSpec.model_construct(
        executable_id="python",
        arguments=(),
        environment={"PATH": "C:\\\\attacker"},
        working_directory_id="temp",
        timeout_seconds=30,
        max_output_bytes=128,
    )

    with pytest.raises(ValueError, match="environment key"):
        supervisor.run(unsafe_request)


def test_windows_process_supervisor_output_cap_applies_after_redaction():
    from agent_backend.windows_process_supervisor import _result

    result = _result(
        ProcessExecutionState.SUCCEEDED,
        0,
        b"token=x",
        b"",
        False,
        0.0,
        8,
    )

    assert len(result.stdout.encode("utf-8")) <= 8
    assert result.output_truncated is True
    assert result.redaction_applied is True
