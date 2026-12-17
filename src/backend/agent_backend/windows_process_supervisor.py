"""Windows-native fixed-process supervisor with Job Object containment.

Executable and working-directory registries are injected by trusted backend
composition code. Requests contain registry IDs only; they never select paths.
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path
from collections.abc import Callable, Mapping

from .platform_ports import (
    CancellationSignal,
    CapabilityReason,
    CapabilityState,
    CapabilityStatus,
    PrivilegeState,
    PrivilegeStatus,
    ProcessExecutionResult,
    ProcessExecutionState,
    ProcessLaunchSpec,
)
from .process_containment import ProcessContainmentError, WindowsJobObject
from .runtime_privilege import WindowsPrivilegeInspector

_CREATE_SUSPENDED = 0x00000004
_CREATE_NO_WINDOW = 0x08000000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_STARTF_USESTDHANDLES = 0x00000100
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
_HANDLE_FLAG_INHERIT = 0x00000001
_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_OPEN_EXISTING = 3
_FILE_ATTRIBUTE_NORMAL = 0x00000080
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_WAIT_OBJECT_0 = 0x00000000
_WAIT_TIMEOUT = 0x00000102
_WAIT_FAILED = 0xFFFFFFFF
_READ_CHUNK = 4096
_MAX_WINDOWS_COMMAND_LINE = 32_767
_TERMINATION_GRACE_MS = 10_000
_REDACTION_PATTERNS = (
    re.compile(r"(?i)\b(authorization\s*:\s*bearer)\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)\b(password|passwd|token|api[_-]?key|client[_-]?secret)\s*([=:]\s*)[^\s,;]+"),
)


class WindowsProcessSupervisorError(RuntimeError):
    """A fixed Windows process could not be launched or safely contained."""


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.POINTER(ctypes.c_ubyte)),
        ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _SecurityAttributes(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


class _StartupInfoEx(ctypes.Structure):
    _fields_ = [("StartupInfo", _StartupInfo), ("lpAttributeList", ctypes.c_void_p)]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
    ]


def _redact_output(value: str) -> str:
    """Remove common credential forms before output leaves this provider."""
    for pattern in _REDACTION_PATTERNS:
        value = pattern.sub(lambda match: f"{match.group(1)}{match.group(2) if match.lastindex and match.lastindex > 1 else ' '}[REDACTED]", value)
    return value


def _validate_registry(registry: Mapping[str, Path], label: str) -> dict[str, Path]:
    normalized: dict[str, Path] = {}
    for key, raw_path in registry.items():
        if not re.fullmatch(r"[a-z][a-z0-9_.-]{1,63}", key):
            raise ValueError(f"{label} registry keys must be fixed lowercase identifiers")
        if not isinstance(raw_path, Path):
            raise TypeError(f"{label} registry values must be pathlib.Path instances")
        path = raw_path
        if not path.is_absolute():
            raise ValueError(f"{label} registry paths must be absolute")
        if label == "executable" and path.suffix.lower() != ".exe":
            raise ValueError("executable registry entries must point to .exe files")
        normalized[key] = path
    if not normalized:
        raise ValueError(f"{label} registry must not be empty")
    return normalized


class WindowsProcessSupervisor:
    """Bounded CreateProcessW runner; no shell and no inherited environment."""

    def __init__(
        self,
        *,
        executables: Mapping[str, Path],
        working_directories: Mapping[str, Path],
        job_factory: Callable[[], WindowsJobObject] = WindowsJobObject,
    ) -> None:
        self._executables = _validate_registry(executables, "executable")
        self._working_directories = _validate_registry(working_directories, "working-directory")
        self._job_factory = job_factory

    @property
    def capability_status(self) -> CapabilityStatus:
        if os.name != "nt":
            return CapabilityStatus(
                state=CapabilityState.UNAVAILABLE,
                provider="windows-process",
                reason=CapabilityReason(code="WINDOWS_ONLY", message="Windows process APIs are unavailable on this host."),
            )
        return CapabilityStatus(
            state=CapabilityState.DEGRADED,
            reason=CapabilityReason(
                code="NATIVE_ACCEPTANCE_PENDING",
                message="Windows provider remains gated until native acceptance tests pass.",
            ),
            provider="windows-process",
            provider_version="1.0",
        )

    @staticmethod
    def privilege_status() -> PrivilegeStatus:
        """Return explicit token evidence; never requests elevation."""
        return WindowsPrivilegeInspector().current_privilege()

    @staticmethod
    def can_request_elevation() -> bool:
        return False

    def _resolve(self, request: ProcessLaunchSpec) -> tuple[Path, Path]:
        executable = self._executables.get(request.executable_id)
        if executable is None:
            raise WindowsProcessSupervisorError("unknown executable registry ID")
        if request.working_directory_id is None:
            raise WindowsProcessSupervisorError("a registered working directory is required")
        working_directory = self._working_directories.get(request.working_directory_id)
        if working_directory is None:
            raise WindowsProcessSupervisorError("unknown working-directory registry ID")
        try:
            if executable.is_symlink() or not executable.is_file():
                raise WindowsProcessSupervisorError("registered executable is unavailable or unsafe")
            if working_directory.is_symlink() or not working_directory.is_dir():
                raise WindowsProcessSupervisorError("registered working directory is unavailable or unsafe")
        except OSError:
            raise WindowsProcessSupervisorError("registered process path could not be verified") from None
        return executable, working_directory

    def run(
        self,
        request: ProcessLaunchSpec,
        *,
        cancellation: CancellationSignal | None = None,
    ) -> ProcessExecutionResult:
        started = time.monotonic()
        if os.name != "nt":
            raise WindowsProcessSupervisorError("Windows process supervision is unsupported on this host")
        if not isinstance(request, ProcessLaunchSpec):
            raise TypeError("a validated ProcessLaunchSpec is required")
        # Revalidate even model_construct()-created or otherwise bypassed model
        # instances at this native side-effect boundary.
        request = ProcessLaunchSpec.model_validate(request.model_dump())
        privilege = self.privilege_status()
        if privilege.state is not PrivilegeState.UNPRIVILEGED:
            raise WindowsProcessSupervisorError(
                "process launch requires verified UNPRIVILEGED backend state"
            )
        executable, working_directory = self._resolve(request)
        if cancellation is not None and cancellation.is_set():
            return self._result(ProcessExecutionState.CANCELLED, None, b"", b"", False, started, request.max_output_bytes)

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._configure_api(kernel32)
        stdin_handle = None
        stdout_read = stdout_write = stderr_read = stderr_write = None
        attribute_storage = None
        attributes_initialized = False
        process_info = _ProcessInformation()
        job = None
        process_created = False
        resumed = False
        output = {"stdout": bytearray(), "stderr": bytearray()}
        truncated = {"stdout": False, "stderr": False}
        reader_errors: list[int] = []
        readers: list[threading.Thread] = []
        try:
            stdin_security = _SecurityAttributes(
                ctypes.sizeof(_SecurityAttributes), None, True
            )
            stdin_handle = kernel32.CreateFileW(
                "NUL", _GENERIC_READ, _FILE_SHARE_READ | _FILE_SHARE_WRITE,
                ctypes.byref(stdin_security), _OPEN_EXISTING, _FILE_ATTRIBUTE_NORMAL, None,
            )
            if not stdin_handle or stdin_handle == _INVALID_HANDLE_VALUE:
                stdin_handle = None
                raise WindowsProcessSupervisorError("non-interactive stdin handle could not be created")
            stdout_read, stdout_write = self._create_pipe(kernel32)
            stderr_read, stderr_write = self._create_pipe(kernel32)
            attribute_size = ctypes.c_size_t()
            kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(attribute_size))
            attribute_storage = ctypes.create_string_buffer(attribute_size.value)
            if not kernel32.InitializeProcThreadAttributeList(attribute_storage, 1, 0, ctypes.byref(attribute_size)):
                raise WindowsProcessSupervisorError("process handle inheritance list could not be initialized")
            attributes_initialized = True
            inherited_handles = (wintypes.HANDLE * 3)(stdin_handle, stdout_write, stderr_write)
            if not kernel32.UpdateProcThreadAttribute(
                attribute_storage, 0, _PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                ctypes.byref(inherited_handles), ctypes.sizeof(inherited_handles), None, None,
            ):
                raise WindowsProcessSupervisorError("process handle inheritance could not be restricted")
            startup_ex = _StartupInfoEx()
            startup = startup_ex.StartupInfo
            startup.cb = ctypes.sizeof(_StartupInfoEx)
            startup.dwFlags = _STARTF_USESTDHANDLES
            startup.hStdInput = stdin_handle
            startup.hStdOutput = stdout_write
            startup.hStdError = stderr_write
            startup_ex.lpAttributeList = ctypes.cast(attribute_storage, ctypes.c_void_p)
            environment = self._environment_block(request.environment, kernel32)
            command_line = subprocess.list2cmdline([str(executable), *request.arguments])
            if len(command_line) >= _MAX_WINDOWS_COMMAND_LINE:
                raise WindowsProcessSupervisorError("Windows command line exceeds the native length limit")
            mutable_command_line = ctypes.create_unicode_buffer(command_line)
            created = kernel32.CreateProcessW(
                str(executable), mutable_command_line, None, None, True,
                _CREATE_SUSPENDED | _CREATE_NO_WINDOW | _CREATE_UNICODE_ENVIRONMENT | _EXTENDED_STARTUPINFO_PRESENT, environment,
                str(working_directory), ctypes.cast(ctypes.byref(startup_ex), ctypes.POINTER(_StartupInfo)), ctypes.byref(process_info),
            )
            if not created:
                raise WindowsProcessSupervisorError(
                    f"CreateProcessW failed (Windows error {ctypes.get_last_error()})"
                )
            process_created = True
            self._close_handle(kernel32, stdin_handle)
            stdin_handle = None
            self._close_handle(kernel32, stdout_write)
            stdout_write = None
            self._close_handle(kernel32, stderr_write)
            stderr_write = None

            job = self._job_factory()
            job.assign_suspended_process(int(process_info.hProcess))
            if cancellation is not None and cancellation.is_set():
                job.terminate(1)
                job.wait_for_empty(_TERMINATION_GRACE_MS)
                return self._result(ProcessExecutionState.CANCELLED, None, b"", b"", False, started, request.max_output_bytes)

            for name, handle in (("stdout", stdout_read), ("stderr", stderr_read)):
                reader = threading.Thread(
                    target=self._drain_pipe,
                    args=(kernel32, handle, output[name], truncated, name, request.max_output_bytes, reader_errors),
                    daemon=True,
                )
                reader.start()
                readers.append(reader)

            resumed_count = kernel32.ResumeThread(process_info.hThread)
            if resumed_count != 1:
                raise WindowsProcessSupervisorError(
                    "ResumeThread did not confirm exactly one suspended primary thread"
                )
            resumed = True
            deadline = started + request.timeout_seconds
            state = ProcessExecutionState.SUCCEEDED
            while True:
                if cancellation is not None and cancellation.is_set():
                    state = ProcessExecutionState.CANCELLED
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    state = ProcessExecutionState.TIMED_OUT
                    break
                wait_result = kernel32.WaitForSingleObject(
                    process_info.hProcess, min(100, max(1, int(remaining * 1000)))
                )
                if wait_result == _WAIT_OBJECT_0:
                    break
                if wait_result == _WAIT_FAILED:
                    raise WindowsProcessSupervisorError(
                        f"process wait failed (Windows error {ctypes.get_last_error()})"
                    )
                if wait_result != _WAIT_TIMEOUT:
                    raise WindowsProcessSupervisorError("process wait returned an unknown status")

            if state in {ProcessExecutionState.CANCELLED, ProcessExecutionState.TIMED_OUT}:
                job.terminate(1)
                job.wait_for_empty(_TERMINATION_GRACE_MS)
            else:
                # A root process may exit while a descendant remains active.
                # The Job Object is authoritative for the whole process tree.
                try:
                    job.wait_for_empty(_TERMINATION_GRACE_MS)
                except ProcessContainmentError:
                    job.terminate(1)
                    job.wait_for_empty(_TERMINATION_GRACE_MS)
                    state = ProcessExecutionState.FAILED

            for reader in readers:
                reader.join(timeout=_TERMINATION_GRACE_MS / 1000)
                if reader.is_alive():
                    raise WindowsProcessSupervisorError("process output pipe did not close")
            if reader_errors:
                raise WindowsProcessSupervisorError("process output could not be read safely")
            exit_code = None
            if state is ProcessExecutionState.SUCCEEDED:
                native_exit_code = wintypes.DWORD()
                if not kernel32.GetExitCodeProcess(process_info.hProcess, ctypes.byref(native_exit_code)):
                    raise WindowsProcessSupervisorError("process exit status could not be read")
                exit_code = int(native_exit_code.value)
                if exit_code != 0:
                    state = ProcessExecutionState.FAILED
            return self._result(
                state, exit_code,
                bytes(output["stdout"]), bytes(output["stderr"]),
                truncated["stdout"] or truncated["stderr"], started, request.max_output_bytes,
            )
        except BaseException:
            if process_created and job is not None:
                try:
                    if job.is_open:
                        job.terminate(1)
                        job.wait_for_empty(_TERMINATION_GRACE_MS)
                except ProcessContainmentError:
                    pass
            if process_created and not resumed:
                kernel32.TerminateProcess(process_info.hProcess, 1)
                kernel32.WaitForSingleObject(process_info.hProcess, _TERMINATION_GRACE_MS)
            raise
        finally:
            if attributes_initialized:
                kernel32.DeleteProcThreadAttributeList(attribute_storage)
            for handle in (stdin_handle, stdout_write, stderr_write, stdout_read, stderr_read):
                if handle:
                    self._close_handle(kernel32, handle)
            try:
                if job is not None:
                    job.close()
            finally:
                if process_created:
                    self._close_handle(kernel32, process_info.hThread)
                    self._close_handle(kernel32, process_info.hProcess)

    @staticmethod
    def _configure_api(kernel32) -> None:
        kernel32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)]
        kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
        kernel32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]
        kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
        kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
        kernel32.DeleteProcThreadAttributeList.restype = None
        kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.GetWindowsDirectoryW.argtypes = [wintypes.LPWSTR, wintypes.UINT]
        kernel32.GetWindowsDirectoryW.restype = wintypes.UINT
        kernel32.CreatePipe.argtypes = [ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p, wintypes.DWORD]
        kernel32.CreatePipe.restype = wintypes.BOOL
        kernel32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
        kernel32.SetHandleInformation.restype = wintypes.BOOL
        kernel32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        kernel32.ReadFile.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
        kernel32.ResumeThread.restype = wintypes.DWORD
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateProcess.restype = wintypes.BOOL
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CreateProcessW.argtypes = [
            wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
            ctypes.POINTER(_StartupInfo), ctypes.POINTER(_ProcessInformation),
        ]
        kernel32.CreateProcessW.restype = wintypes.BOOL

    @staticmethod
    def _create_pipe(kernel32):
        read_handle, write_handle = wintypes.HANDLE(), wintypes.HANDLE()
        security = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), None, True)
        if not kernel32.CreatePipe(
            ctypes.byref(read_handle), ctypes.byref(write_handle), ctypes.byref(security), 0
        ):
            raise WindowsProcessSupervisorError("anonymous output pipe creation failed")
        if not kernel32.SetHandleInformation(read_handle, _HANDLE_FLAG_INHERIT, 0):
            kernel32.CloseHandle(read_handle)
            kernel32.CloseHandle(write_handle)
            raise WindowsProcessSupervisorError("output pipe inheritance could not be restricted")
        return read_handle, write_handle

    @staticmethod
    def _close_handle(kernel32, handle) -> None:
        if handle and not kernel32.CloseHandle(handle):
            raise WindowsProcessSupervisorError(
                f"native handle close failed (Windows error {ctypes.get_last_error()})"
            )

    @staticmethod
    def _environment_block(environment: Mapping[str, str], kernel32):
        system_root_buffer = ctypes.create_unicode_buffer(32_768)
        length = kernel32.GetWindowsDirectoryW(system_root_buffer, len(system_root_buffer))
        if length == 0 or length >= len(system_root_buffer):
            raise WindowsProcessSupervisorError("Windows system directory could not be verified")
        values = {"SystemRoot": system_root_buffer.value}
        values.update(environment)
        entries = [f"{key}={value}" for key, value in sorted(values.items(), key=lambda item: item[0].upper())]
        return ctypes.create_unicode_buffer("\0".join(entries) + "\0")

    @staticmethod
    def _drain_pipe(kernel32, handle, destination, truncated, name, limit, errors) -> None:
        while True:
            buffer = ctypes.create_string_buffer(_READ_CHUNK)
            read_count = wintypes.DWORD()
            succeeded = kernel32.ReadFile(handle, buffer, _READ_CHUNK, ctypes.byref(read_count), None)
            if not succeeded or read_count.value == 0:
                error = ctypes.get_last_error()
                if error not in {0, 109, 232}:
                    errors.append(error)
                return
            remaining = limit - len(destination)
            if remaining > 0:
                destination.extend(buffer.raw[: min(remaining, read_count.value)])
            if read_count.value > remaining:
                truncated[name] = True

    @staticmethod
    def _result(state, exit_code, stdout, stderr, truncated, started, max_output_bytes):
        redacted_stdout = _redact_output(stdout.decode("utf-8", errors="ignore"))
        redacted_stderr = _redact_output(stderr.decode("utf-8", errors="ignore"))
        encoded_stdout = redacted_stdout.encode("utf-8")
        encoded_stderr = redacted_stderr.encode("utf-8")
        bounded_stdout = encoded_stdout[:max_output_bytes].decode("utf-8", errors="ignore")
        bounded_stderr = encoded_stderr[:max_output_bytes].decode("utf-8", errors="ignore")
        output_was_truncated = (
            truncated
            or len(bounded_stdout.encode("utf-8")) < len(encoded_stdout)
            or len(bounded_stderr.encode("utf-8")) < len(encoded_stderr)
        )
        return ProcessExecutionResult(
            state=state,
            exit_code=exit_code,
            stdout=bounded_stdout,
            stderr=bounded_stderr,
            output_truncated=output_was_truncated,
            redaction_applied=True,
            duration_ms=max(0, int((time.monotonic() - started) * 1000)),
        )
