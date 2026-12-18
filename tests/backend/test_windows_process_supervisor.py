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
from agent_backend.windows_process_supervisor import (
    WindowsProcessSupervisor,
    WindowsProcessSupervisorError,
    _redact_output,
)


def test_windows_process_supervisor_reports_unavailable_off_windows(monkeypatch, tmp_path):
    supervisor = WindowsProcessSupervisor(
        executables={"python": tmp_path / "python.exe"},
        working_directories={"temp": tmp_path},
    )
    monkeypatch.setattr("agent_backend.windows_process_supervisor.os.name", "posix")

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

    from agent_backend.platform_ports import PrivilegeState, PrivilegeStatus

    # The hosted Windows runner may itself use an elevated service token.
    # Override only the privilege observation to exercise native process APIs;
    # privilege enforcement is covered independently by fail-closed tests.
    supervisor.privilege_status = lambda: PrivilegeStatus(
        state=PrivilegeState.UNPRIVILEGED,
        provider="windows-token",
        reason_code="TOKEN_NOT_ELEVATED",
        evidence=("TOKEN_ELEVATION",),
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
    result = WindowsProcessSupervisor._result(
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


class _FakeApiCall:
    def __init__(self, callback):
        self.callback = callback
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self.callback(*args)


def _fake_kernel32(monkeypatch, events):
    from types import SimpleNamespace

    from agent_backend import windows_process_supervisor as provider

    ctypes = provider.ctypes

    next_handle = iter((101, 102, 103, 104))

    def create_pipe(read_pointer, write_pointer, security_pointer, _size):
        security = ctypes.cast(
            security_pointer, ctypes.POINTER(provider._SecurityAttributes)
        ).contents
        assert bool(security.bInheritHandle)
        ctypes.cast(read_pointer, ctypes.POINTER(provider.wintypes.HANDLE)).contents.value = next(next_handle)
        ctypes.cast(write_pointer, ctypes.POINTER(provider.wintypes.HANDLE)).contents.value = next(next_handle)
        return 1

    def initialize_attributes(attribute_list, _count, _flags, size_pointer):
        ctypes.cast(size_pointer, ctypes.POINTER(ctypes.c_size_t)).contents.value = 128
        return 0 if attribute_list is None else 1

    command_lines = []

    def create_process(*args):
        events.append("create-suspended")
        command_lines.append(args[1].value)
        assert args[5] & provider._CREATE_SUSPENDED
        assert args[5] & provider._CREATE_UNICODE_ENVIRONMENT
        assert args[6] is not None
        info = ctypes.cast(args[-1], ctypes.POINTER(provider._ProcessInformation)).contents
        info.hProcess = 201
        info.hThread = 202
        return 1

    def read_file(_handle, _buffer, _size, count_pointer, _overlapped):
        ctypes.cast(count_pointer, ctypes.POINTER(provider.wintypes.DWORD)).contents.value = 0
        return 0

    def get_exit_code(_handle, exit_code_pointer):
        ctypes.cast(exit_code_pointer, ctypes.POINTER(provider.wintypes.DWORD)).contents.value = 0
        return 1

    api = SimpleNamespace(
        CreateFileW=_FakeApiCall(lambda *_args: 105),
        GetWindowsDirectoryW=_FakeApiCall(
            lambda buffer, _size: setattr(buffer, "value", r"C:\Windows") or len(r"C:\Windows")
        ),
        CreatePipe=_FakeApiCall(create_pipe),
        SetHandleInformation=_FakeApiCall(lambda *_args: 1),
        InitializeProcThreadAttributeList=_FakeApiCall(initialize_attributes),
        UpdateProcThreadAttribute=_FakeApiCall(lambda *_args: 1),
        DeleteProcThreadAttributeList=_FakeApiCall(lambda *_args: None),
        CreateProcessW=_FakeApiCall(create_process),
        CloseHandle=_FakeApiCall(lambda *_args: 1),
        ReadFile=_FakeApiCall(read_file),
        ResumeThread=_FakeApiCall(lambda *_args: events.append("resume") or 1),
        WaitForSingleObject=_FakeApiCall(lambda *_args: provider._WAIT_OBJECT_0),
        TerminateProcess=_FakeApiCall(lambda *_args: 1),
        GetExitCodeProcess=_FakeApiCall(get_exit_code),
    )
    monkeypatch.setattr(provider.ctypes, "WinDLL", lambda *_args, **_kwargs: api, raising=False)
    api.command_lines = command_lines
    monkeypatch.setattr(provider.ctypes, "get_last_error", lambda: 109, raising=False)
    return api


def test_windows_process_supervisor_enforces_suspended_assign_resume_order(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor as provider
    from agent_backend.platform_ports import PrivilegeState, PrivilegeStatus

    events = []
    _fake_kernel32(monkeypatch, events)
    monkeypatch.setattr(provider.os, "name", "nt")
    executable = tmp_path / "fixed-tool.exe"
    executable.write_bytes(b"synthetic executable placeholder")

    class FakeJob:
        is_open = True

        def assign_suspended_process(self, _handle):
            events.append("assign")

        def wait_for_empty(self, _timeout):
            events.append("wait-empty")

        def terminate(self, _code):
            events.append("terminate")

        def close(self):
            events.append("close-job")

    supervisor = WindowsProcessSupervisor(
        executables={"fixed": executable},
        working_directories={"temp": tmp_path},
        job_factory=FakeJob,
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

    result = supervisor.run(
        ProcessLaunchSpec(executable_id="fixed", working_directory_id="temp")
    )

    assert result.state is ProcessExecutionState.SUCCEEDED
    assert events.index("create-suspended") < events.index("assign") < events.index("resume")


def test_windows_process_supervisor_never_resumes_after_job_assignment_failure(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor as provider
    from agent_backend.platform_ports import PrivilegeState, PrivilegeStatus
    from agent_backend.process_containment import ProcessContainmentError

    events = []
    _fake_kernel32(monkeypatch, events)
    monkeypatch.setattr(provider.os, "name", "nt")
    executable = tmp_path / "fixed-tool.exe"
    executable.write_bytes(b"synthetic executable placeholder")

    class FailingJob:
        is_open = True

        def assign_suspended_process(self, _handle):
            events.append("assign")
            raise ProcessContainmentError("synthetic assignment failure")

        def wait_for_empty(self, _timeout):
            events.append("wait-empty")

        def terminate(self, _code):
            events.append("terminate-job")

        def close(self):
            events.append("close-job")

    supervisor = WindowsProcessSupervisor(
        executables={"fixed": executable},
        working_directories={"temp": tmp_path},
        job_factory=FailingJob,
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

    with pytest.raises(ProcessContainmentError, match="assignment failure"):
        supervisor.run(ProcessLaunchSpec(executable_id="fixed", working_directory_id="temp"))

    assert "create-suspended" in events
    assert "assign" in events
    assert "resume" not in events


def test_windows_process_supervisor_stays_degraded_until_native_acceptance_is_complete(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor

    monkeypatch.setattr(windows_process_supervisor.os, "name", "nt")
    supervisor = WindowsProcessSupervisor(
        executables={"python": tmp_path / "python.exe"},
        working_directories={"temp": tmp_path},
    )

    status = supervisor.capability_status

    assert status.state is CapabilityState.DEGRADED
    assert status.reason is not None
    assert status.reason.code == "NATIVE_ACCEPTANCE_PENDING"


def test_windows_process_supervisor_cancellation_terminates_contained_tree(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor as provider
    from agent_backend.platform_ports import PrivilegeState, PrivilegeStatus

    events = []
    api = _fake_kernel32(monkeypatch, events)
    monkeypatch.setattr(provider.os, "name", "nt")
    api.WaitForSingleObject = _FakeApiCall(lambda *_args: provider._WAIT_TIMEOUT)
    executable = tmp_path / "fixed-tool.exe"
    executable.write_bytes(b"synthetic executable placeholder")

    class FakeJob:
        is_open = True

        def assign_suspended_process(self, _handle):
            events.append("assign")

        def wait_for_empty(self, _timeout):
            events.append("wait-empty")

        def terminate(self, _code):
            events.append("terminate-tree")

        def close(self):
            events.append("close-job")

    class CancelAfterLaunch:
        calls = 0

        def is_set(self):
            self.calls += 1
            return self.calls >= 4

    supervisor = WindowsProcessSupervisor(
        executables={"fixed": executable},
        working_directories={"temp": tmp_path},
        job_factory=FakeJob,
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

    result = supervisor.run(
        ProcessLaunchSpec(
            executable_id="fixed",
            working_directory_id="temp",
            timeout_seconds=30,
        ),
        cancellation=CancelAfterLaunch(),
    )

    assert result.state is ProcessExecutionState.CANCELLED
    assert "terminate-tree" in events
    assert events.index("assign") < events.index("resume") < events.index("terminate-tree")


def test_windows_process_supervisor_timeout_terminates_contained_tree(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor as provider
    from agent_backend.platform_ports import PrivilegeState, PrivilegeStatus

    events = []
    _fake_kernel32(monkeypatch, events)
    monkeypatch.setattr(provider.os, "name", "nt")
    monotonic_calls = iter((0.0, 1.0, 1.0))
    monkeypatch.setattr(provider.time, "monotonic", lambda: next(monotonic_calls))
    executable = tmp_path / "fixed-tool.exe"
    executable.write_bytes(b"synthetic executable placeholder")

    class FakeJob:
        is_open = True

        def assign_suspended_process(self, _handle):
            events.append("assign")

        def wait_for_empty(self, _timeout):
            events.append("wait-empty")

        def terminate(self, _code):
            events.append("terminate-tree")

        def close(self):
            events.append("close-job")

    supervisor = WindowsProcessSupervisor(
        executables={"fixed": executable},
        working_directories={"temp": tmp_path},
        job_factory=FakeJob,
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

    result = supervisor.run(
        ProcessLaunchSpec(
            executable_id="fixed",
            working_directory_id="temp",
            timeout_seconds=0.000001,
        )
    )

    assert result.state is ProcessExecutionState.TIMED_OUT
    assert "terminate-tree" in events


def test_windows_process_supervisor_rejects_script_registry_entries(tmp_path):
    with pytest.raises(ValueError, match="must point to .exe"):
        WindowsProcessSupervisor(
            executables={"script": tmp_path / "unsafe.ps1"},
            working_directories={"temp": tmp_path},
        )


@pytest.mark.skipif(os.name != "nt", reason="native Windows Job Object APIs are required")
def test_windows_process_supervisor_terminates_descendant_after_root_exit(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor as provider
    from agent_backend.platform_ports import PrivilegeState, PrivilegeStatus

    fixture = tmp_path / "awf_c09_descendant_fixture.py"
    fixture.write_text(
        "import subprocess, sys, time\n"
        "if sys.argv[1] == 'root':\n"
        "    subprocess.Popen([sys.executable, '-m', 'awf_c09_descendant_fixture', 'sleep'], close_fds=True)\n"
        "    print('root-exit', flush=True)\n"
        "else:\n"
        "    time.sleep(60)\n",
        encoding="utf-8",
    )
    supervisor = WindowsProcessSupervisor(
        executables={"python": Path(sys.executable).resolve()},
        working_directories={"temp": tmp_path.resolve()},
    )
    supervisor.privilege_status = lambda: PrivilegeStatus(
        state=PrivilegeState.UNPRIVILEGED,
        provider="windows-token",
        reason_code="TOKEN_NOT_ELEVATED",
        evidence=("TOKEN_ELEVATION",),
    )
    monkeypatch.setattr(provider, "_TERMINATION_GRACE_MS", 500)

    result = supervisor.run(
        ProcessLaunchSpec(
            executable_id="python",
            arguments=("-m", "awf_c09_descendant_fixture", "root"),
            environment={"LANG": "C"},
            working_directory_id="temp",
            timeout_seconds=30,
            max_output_bytes=1024,
        )
    )

    assert result.state is ProcessExecutionState.FAILED
    assert result.exit_code is None
    assert "root-exit" in result.stdout


def test_windows_process_supervisor_does_not_resume_when_cancelled_after_assignment(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor as provider
    from agent_backend.platform_ports import PrivilegeState, PrivilegeStatus

    events = []
    _fake_kernel32(monkeypatch, events)
    monkeypatch.setattr(provider.os, "name", "nt")
    executable = tmp_path / "fixed-tool.exe"
    executable.write_bytes(b"synthetic executable placeholder")

    class FakeJob:
        is_open = True

        def assign_suspended_process(self, _handle):
            events.append("assign")

        def wait_for_empty(self, _timeout):
            events.append("wait-empty")

        def terminate(self, _code):
            events.append("terminate-tree")

        def close(self):
            events.append("close-job")

    class CancelAfterAssignment:
        calls = 0

        def is_set(self):
            self.calls += 1
            return self.calls >= 2

    supervisor = WindowsProcessSupervisor(
        executables={"fixed": executable},
        working_directories={"temp": tmp_path},
        job_factory=FakeJob,
    )
    supervisor.privilege_status = lambda: PrivilegeStatus(
        state=PrivilegeState.UNPRIVILEGED,
        provider="windows-token",
        reason_code="TOKEN_NOT_ELEVATED",
        evidence=("TOKEN_ELEVATION",),
    )

    result = supervisor.run(
        ProcessLaunchSpec(executable_id="fixed", working_directory_id="temp"),
        cancellation=CancelAfterAssignment(),
    )

    assert result.state is ProcessExecutionState.CANCELLED
    assert events.index("assign") < events.index("terminate-tree")
    assert "resume" not in events


def test_windows_process_supervisor_builds_fresh_environment_without_parent_path():
    from types import SimpleNamespace

    from agent_backend import windows_process_supervisor as provider

    def get_windows_directory(buffer, _size):
        buffer.value = r"C:\Windows"
        return len(buffer.value)

    environment = provider.WindowsProcessSupervisor._environment_block(
        {"LANG": "C"},
        SimpleNamespace(GetWindowsDirectoryW=get_windows_directory),
    )
    block = "".join(environment)

    assert "LANG=C" in block
    assert r"SystemRoot=C:\Windows" in block
    assert "PATH=" not in block
    assert block.endswith("\0\0")


def test_windows_process_supervisor_uses_windows_argv_quoting(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor as provider
    from agent_backend.platform_ports import PrivilegeState, PrivilegeStatus

    events = []
    api = _fake_kernel32(monkeypatch, events)
    monkeypatch.setattr(provider.os, "name", "nt")
    executable = tmp_path / "fixed-tool.exe"
    executable.write_bytes(b"synthetic executable placeholder")
    arguments = ("two words", 'embedded"quote', r"trailing\\")

    class FakeJob:
        is_open = True

        def assign_suspended_process(self, _handle):
            events.append("assign")

        def wait_for_empty(self, _timeout):
            events.append("wait-empty")

        def terminate(self, _code):
            events.append("terminate")

        def close(self):
            events.append("close-job")

    supervisor = WindowsProcessSupervisor(
        executables={"fixed": executable},
        working_directories={"temp": tmp_path},
        job_factory=FakeJob,
    )
    supervisor.privilege_status = lambda: PrivilegeStatus(
        state=PrivilegeState.UNPRIVILEGED,
        provider="windows-token",
        reason_code="TOKEN_NOT_ELEVATED",
        evidence=("TOKEN_ELEVATION",),
    )

    result = supervisor.run(
        ProcessLaunchSpec(
            executable_id="fixed",
            arguments=arguments,
            working_directory_id="temp",
        )
    )

    assert result.state is ProcessExecutionState.SUCCEEDED
    assert api.command_lines == [
        provider.subprocess.list2cmdline([str(executable), *arguments])
    ]


def test_windows_process_supervisor_rejects_nul_and_oversized_argv():
    with pytest.raises(ValueError, match="NUL-free"):
        ProcessLaunchSpec(
            executable_id="python",
            arguments=("bad\x00argument",),
        )
    with pytest.raises(ValueError, match="NUL-free"):
        ProcessLaunchSpec(
            executable_id="python",
            arguments=("x" * 4097,),
        )


def test_windows_process_supervisor_rejects_invalid_standard_input_handle(monkeypatch, tmp_path):
    from agent_backend import windows_process_supervisor as provider
    from agent_backend.platform_ports import PrivilegeState, PrivilegeStatus

    events = []
    api = _fake_kernel32(monkeypatch, events)
    api.CreateFileW = _FakeApiCall(lambda *_args: provider._INVALID_HANDLE_VALUE)
    monkeypatch.setattr(provider.os, "name", "nt")
    executable = tmp_path / "fixed-tool.exe"
    executable.write_bytes(b"synthetic executable placeholder")
    supervisor = WindowsProcessSupervisor(
        executables={"fixed": executable},
        working_directories={"temp": tmp_path},
    )
    supervisor.privilege_status = lambda: PrivilegeStatus(
        state=PrivilegeState.UNPRIVILEGED,
        provider="windows-token",
        reason_code="TOKEN_NOT_ELEVATED",
        evidence=("TOKEN_ELEVATION",),
    )

    with pytest.raises(WindowsProcessSupervisorError, match="stdin handle"):
        supervisor.run(ProcessLaunchSpec(executable_id="fixed", working_directory_id="temp"))

    assert "create-suspended" not in events


@pytest.mark.skipif(os.name != "nt", reason="native Windows token and process APIs are required")
def test_windows_process_supervisor_runs_with_real_unprivileged_token_when_available(tmp_path):
    supervisor = WindowsProcessSupervisor(
        executables={"python": Path(sys.executable).resolve()},
        working_directories={"temp": tmp_path.resolve()},
    )
    privilege = supervisor.privilege_status()
    if privilege.state is not PrivilegeState.UNPRIVILEGED:
        pytest.skip(
            "native runner token is not verified UNPRIVILEGED; "
            f"observed {privilege.state.value}"
        )

    result = supervisor.run(
        ProcessLaunchSpec(
            executable_id="python",
            arguments=("-m", "pip", "--version"),
            environment={"LANG": "C"},
            working_directory_id="temp",
            timeout_seconds=30,
            max_output_bytes=128,
        )
    )

    assert result.state is ProcessExecutionState.SUCCEEDED
    assert result.redaction_applied is True
