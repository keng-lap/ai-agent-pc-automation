import os
import sys
import threading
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
from agent_backend.providers.linux_privilege_inspector import LinuxPrivilegeInspector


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


@pytest.mark.parametrize(
    "state",
    [PrivilegeState.PRIVILEGED, PrivilegeState.UNKNOWN, PrivilegeState.UNSUPPORTED],
)
def test_linux_process_supervisor_fails_closed_when_privilege_is_not_unprivileged(
    monkeypatch, tmp_path, state
):
    inspector = _PrivilegeInspector(state)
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



@pytest.mark.skipif(sys.platform != "linux", reason="native Linux process APIs are required")
def test_native_linux_privilege_inspection_returns_concrete_state():
    status = LinuxPrivilegeInspector().current_privilege()

    assert status.state in {PrivilegeState.UNPRIVILEGED, PrivilegeState.PRIVILEGED}
    assert status.reason_code


@pytest.mark.skipif(sys.platform != "linux", reason="native Linux cgroup v2 is required")
def test_native_cgroup_v2_descendant_cleanup_or_explicit_unsupported(tmp_path):
    root = Path(os.environ.get("AWF_LINUX_CGROUP_ROOT") or "/sys/fs/cgroup")
    supervisor = provider.LinuxProcessSupervisor(
        executables={"python": Path(sys.executable).resolve()},
        working_directories={"temp": tmp_path.resolve()},
        delegated_cgroup_root=root,
    )
    status = supervisor.capability_status

    if status.state is CapabilityState.UNAVAILABLE:
        # Hosted runners without delegation must remain explicitly unsupported;
        # this is an accepted native outcome, never a reason to use process groups.
        assert status.reason is not None
        assert status.reason.code == "CGROUP_V2_DELEGATION_UNAVAILABLE"
        return

    assert status.state is CapabilityState.DEGRADED
    privilege = LinuxPrivilegeInspector().current_privilege()
    if privilege.state is not PrivilegeState.UNPRIVILEGED:
        with pytest.raises(provider.LinuxProcessSupervisorError, match="verified UNPRIVILEGED"):
            supervisor.run(
                ProcessLaunchSpec(executable_id="python", working_directory_id="temp")
            )
        return

    child_script = (
        "import subprocess,sys; "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        "print('descendant-started', flush=True)"
    )
    result = supervisor.run(
        ProcessLaunchSpec(
            executable_id="python",
            arguments=("-c", child_script),
            environment={"LANG": "C"},
            working_directory_id="temp",
            timeout_seconds=15,
            max_output_bytes=256,
        )
    )

    assert result.state is ProcessExecutionState.SUCCEEDED
    assert "descendant-started" in result.stdout
    assert result.redaction_applied is True


@pytest.mark.skipif(sys.platform != "linux", reason="native Linux cgroup v2 is required")
def test_native_cgroup_v2_timeout_and_cancellation_cleanup(tmp_path):
    root = Path(os.environ.get("AWF_LINUX_CGROUP_ROOT") or "/sys/fs/cgroup")
    supervisor = provider.LinuxProcessSupervisor(
        executables={"python": Path(sys.executable).resolve()},
        working_directories={"temp": tmp_path.resolve()},
        delegated_cgroup_root=root,
    )
    if supervisor.capability_status.state is CapabilityState.UNAVAILABLE:
        pytest.skip("runner does not expose writable delegated cgroup v2")
    if LinuxPrivilegeInspector().current_privilege().state is not PrivilegeState.UNPRIVILEGED:
        pytest.skip("native runner privilege state is not UNPRIVILEGED")

    child_script = (
        "import subprocess,sys,time; "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        "time.sleep(60)"
    )
    timed_out = supervisor.run(
        ProcessLaunchSpec(
            executable_id="python",
            arguments=("-c", child_script),
            environment={"LANG": "C"},
            working_directory_id="temp",
            timeout_seconds=0.5,
            max_output_bytes=128,
        )
    )
    assert timed_out.state is ProcessExecutionState.TIMED_OUT

    cancellation = threading.Event()
    timer = threading.Timer(0.5, cancellation.set)
    timer.start()
    try:
        cancelled = supervisor.run(
            ProcessLaunchSpec(
                executable_id="python",
                arguments=("-c", child_script),
                environment={"LANG": "C"},
                working_directory_id="temp",
                timeout_seconds=15,
                max_output_bytes=128,
            ),
            cancellation=cancellation,
        )
    finally:
        timer.cancel()
        timer.join(timeout=1)

    assert cancelled.state is ProcessExecutionState.CANCELLED



class _NeverExits:
    def poll(self):
        return None


class _AlreadyExited:
    def poll(self):
        return 0


class _Cancelled:
    def is_set(self):
        return True


def test_linux_process_supervisor_bootstrap_source_is_valid_python():
    compile(provider._BOOTSTRAP, "<awf-linux-process-bootstrap>", "exec")


def test_linux_process_supervisor_wait_state_reports_timeout():
    state = provider.LinuxProcessSupervisor._wait_for_process_exit(
        _NeverExits(),
        deadline=0.0,
    )

    assert state is ProcessExecutionState.TIMED_OUT


def test_linux_process_supervisor_wait_state_reports_cancellation():
    state = provider.LinuxProcessSupervisor._wait_for_process_exit(
        _NeverExits(),
        deadline=60.0,
        cancellation=_Cancelled(),
    )

    assert state is ProcessExecutionState.CANCELLED


def test_linux_process_supervisor_wait_state_reports_success():
    state = provider.LinuxProcessSupervisor._wait_for_process_exit(
        _AlreadyExited(),
        deadline=60.0,
    )

    assert state is ProcessExecutionState.SUCCEEDED


def test_linux_process_supervisor_kill_waits_for_cgroup_to_be_empty(monkeypatch, tmp_path):
    cgroup = tmp_path / "task"
    cgroup.mkdir()
    (cgroup / "cgroup.kill").write_text("", encoding="ascii")
    (cgroup / "cgroup.events").write_text("populated 1\\nfrozen 0\\n", encoding="ascii")
    (cgroup / "cgroup.procs").write_text("1234\\n", encoding="ascii")
    supervisor = _supervisor(tmp_path)

    def fake_write_control(path, value):
        assert path.name == "cgroup.kill"
        path.write_text(value, encoding="ascii")
        (cgroup / "cgroup.events").write_text(
            "populated 0\\nfrozen 0\\n", encoding="ascii"
        )
        (cgroup / "cgroup.procs").write_text("", encoding="ascii")

    monkeypatch.setattr(supervisor, "_write_control", fake_write_control)

    supervisor._kill_and_wait(cgroup)

    assert (cgroup / "cgroup.kill").read_text(encoding="ascii") == "1"
    assert supervisor._is_empty(cgroup)
