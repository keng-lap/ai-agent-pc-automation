"""Linux process supervisor using only delegated cgroup v2 containment.

This provider never elevates and never falls back to process groups or PID-only
termination. It starts a fixed Python bootstrap which blocks before exec, moves
that bootstrap into a private delegated cgroup, verifies membership, then
releases it to exec the allowlisted target.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path

from ..platform_ports import (
    CapabilityReason,
    CapabilityState,
    CapabilityStatus,
    PrivilegeState,
    ProcessExecutionResult,
    ProcessExecutionState,
    ProcessLaunchSpec,
)
from .linux_privilege_inspector import LinuxPrivilegeInspector

_PROVIDER = "linux-cgroup-v2-process"
_BOOTSTRAP = """import os, sys
if sys.stdin.buffer.read(1) != b'1':
    os._exit(125)
os.execve(sys.argv[1], sys.argv[2:], dict(os.environ))"""
_REDACTION_PATTERNS = (
    re.compile(r"(?i)\b(authorization\s*:\s*bearer)\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)\b(password|passwd|token|api[_-]?key|client[_-]?secret)\s*([=:]\s*)[^\s,;]+"),
)
_CGROUP_EMPTY_TIMEOUT_SECONDS = 10.0
_READ_CHUNK = 4096


class LinuxProcessSupervisorError(RuntimeError):
    """A Linux process could not be safely launched or contained."""


def _redact_output(value: str) -> str:
    for pattern in _REDACTION_PATTERNS:
        value = pattern.sub(
            lambda match: f"{match.group(1)}"
            f"{match.group(2) if match.lastindex and match.lastindex > 1 else ' '}[REDACTED]",
            value,
        )
    return value


def _validate_registry(registry: Mapping[str, Path], label: str) -> dict[str, Path]:
    normalized: dict[str, Path] = {}
    for key, raw_path in registry.items():
        if not re.fullmatch(r"[a-z][a-z0-9_.-]{1,63}", key):
            raise ValueError(f"{label} registry keys must be fixed lowercase identifiers")
        if not isinstance(raw_path, Path) or not raw_path.is_absolute():
            raise ValueError(f"{label} registry paths must be absolute pathlib.Path values")
        normalized[key] = raw_path
    if not normalized:
        raise ValueError(f"{label} registry must not be empty")
    return normalized


class LinuxProcessSupervisor:
    """Run fixed executables only inside an existing delegated cgroup v2 subtree.

    The delegated root is supplied by trusted backend composition, not by a
    workflow request. This provider does not create delegation or alter host
    controller policy. Capability remains DEGRADED pending native acceptance.
    """

    def __init__(
        self,
        *,
        executables: Mapping[str, Path],
        working_directories: Mapping[str, Path],
        delegated_cgroup_root: Path,
        privilege_inspector: LinuxPrivilegeInspector | None = None,
    ) -> None:
        self._executables = _validate_registry(executables, "executable")
        self._working_directories = _validate_registry(working_directories, "working-directory")
        if not isinstance(delegated_cgroup_root, Path) or not delegated_cgroup_root.is_absolute():
            raise ValueError("delegated cgroup root must be an absolute pathlib.Path")
        self._delegated_root = delegated_cgroup_root
        self._privilege_inspector = privilege_inspector or LinuxPrivilegeInspector()

    @property
    def capability_status(self) -> CapabilityStatus:
        if sys.platform != "linux":
            return CapabilityStatus(
                state=CapabilityState.UNAVAILABLE,
                provider=_PROVIDER,
                reason=CapabilityReason(
                    code="LINUX_ONLY",
                    message="Linux cgroup v2 process supervision is unavailable on this host.",
                ),
            )
        if not self._delegation_available():
            return CapabilityStatus(
                state=CapabilityState.UNAVAILABLE,
                provider=_PROVIDER,
                reason=CapabilityReason(
                    code="CGROUP_V2_DELEGATION_UNAVAILABLE",
                    message="A writable delegated cgroup v2 subtree with cgroup.kill is required.",
                ),
                provider_version="1.0",
            )
        return CapabilityStatus(
            state=CapabilityState.DEGRADED,
            provider=_PROVIDER,
            reason=CapabilityReason(
                code="NATIVE_ACCEPTANCE_PENDING",
                message="Native descendant, timeout, and cleanup acceptance is still required.",
            ),
            provider_version="1.0",
        )

    @staticmethod
    def can_request_elevation() -> bool:
        return False

    def _delegation_available(self) -> bool:
        if sys.platform != "linux":
            return False
        try:
            root = self._delegated_root
            if root.is_symlink() or not root.is_dir():
                return False
            if (
                not (root / "cgroup.procs").is_file()
                or not (root / "cgroup.kill").is_file()
                or not (root / "cgroup.events").is_file()
            ):
                return False
            if not os.access(root, os.W_OK | os.X_OK):
                return False
            # A cgroup2 mount must contain this exact delegated path. The mount
            # table is kernel-provided; no shell or external command is used.
            resolved = root.resolve(strict=True)
            for line in Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines():
                left, separator, right = line.partition(" - ")
                if not separator:
                    continue
                fields = right.split()
                if not fields or fields[0] != "cgroup2":
                    continue
                mount_fields = left.split()
                if len(mount_fields) < 5:
                    continue
                mount_point = Path(mount_fields[4].replace("\\040", " "))
                try:
                    mount_resolved = mount_point.resolve(strict=True)
                    resolved.relative_to(mount_resolved)
                except (OSError, ValueError):
                    continue
                return True
            return False
        except (OSError, RuntimeError, ValueError):
            return False

    def _resolve(self, request: ProcessLaunchSpec) -> tuple[Path, Path]:
        executable = self._executables.get(request.executable_id)
        if executable is None:
            raise LinuxProcessSupervisorError("unknown executable registry ID")
        if request.working_directory_id is None:
            raise LinuxProcessSupervisorError("a registered working directory is required")
        working_directory = self._working_directories.get(request.working_directory_id)
        if working_directory is None:
            raise LinuxProcessSupervisorError("unknown working-directory registry ID")
        try:
            if executable.is_symlink() or not executable.is_file() or not os.access(executable, os.X_OK):
                raise LinuxProcessSupervisorError("registered executable is unavailable or unsafe")
            if working_directory.is_symlink() or not working_directory.is_dir():
                raise LinuxProcessSupervisorError("registered working directory is unavailable or unsafe")
        except OSError:
            raise LinuxProcessSupervisorError("registered process path could not be verified") from None
        return executable, working_directory

    @staticmethod
    def _write_control(path: Path, value: str) -> None:
        if path.is_symlink() or not path.is_file():
            raise LinuxProcessSupervisorError("required cgroup control is unavailable")
        fd = os.open(path, os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            os.write(fd, value.encode("ascii"))
        finally:
            os.close(fd)

    @staticmethod
    def _is_empty(cgroup: Path) -> bool:
        events = (cgroup / "cgroup.events").read_text(encoding="ascii")
        values = dict(
            line.split(maxsplit=1)
            for line in events.splitlines()
            if len(line.split(maxsplit=1)) == 2
        )
        return values.get("populated") == "0" and not (cgroup / "cgroup.procs").read_text(
            encoding="ascii"
        ).strip()

    def _kill_and_wait(self, cgroup: Path) -> None:
        self._write_control(cgroup / "cgroup.kill", "1")
        deadline = time.monotonic() + _CGROUP_EMPTY_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            try:
                if self._is_empty(cgroup):
                    return
            except OSError:
                break
            time.sleep(0.05)
        raise LinuxProcessSupervisorError("cgroup descendant cleanup could not be verified")

    @staticmethod
    def _drain(stream, output: bytearray, truncated: list[bool], limit: int) -> None:
        try:
            while True:
                chunk = stream.read(_READ_CHUNK)
                if not chunk:
                    return
                remaining = limit - len(output)
                if remaining > 0:
                    output.extend(chunk[:remaining])
                if len(chunk) > remaining:
                    truncated[0] = True
        finally:
            stream.close()

    @staticmethod
    def _result(
        state: ProcessExecutionState,
        exit_code: int | None,
        stdout: bytes,
        stderr: bytes,
        truncated: bool,
        started: float,
        max_output_bytes: int,
    ) -> ProcessExecutionResult:
        decoded = []
        for raw in (stdout, stderr):
            value = _redact_output(raw.decode("utf-8", errors="replace"))
            encoded = value.encode("utf-8")
            if len(encoded) > max_output_bytes:
                encoded = encoded[:max_output_bytes]
                value = encoded.decode("utf-8", errors="ignore")
                truncated = True
            decoded.append(value)
        return ProcessExecutionResult(
            state=state,
            exit_code=exit_code,
            stdout=decoded[0],
            stderr=decoded[1],
            output_truncated=truncated,
            redaction_applied=True,
            duration_ms=max(0, int((time.monotonic() - started) * 1000)),
        )

    @staticmethod
    def _wait_for_process_exit(process, deadline: float, cancellation=None) -> ProcessExecutionState:
        while process.poll() is None:
            if cancellation is not None and cancellation.is_set():
                return ProcessExecutionState.CANCELLED
            if time.monotonic() >= deadline:
                return ProcessExecutionState.TIMED_OUT
            time.sleep(0.02)
        return ProcessExecutionState.SUCCEEDED

    def run(
        self,
        request: ProcessLaunchSpec,
        *,
        cancellation=None,
    ) -> ProcessExecutionResult:
        started = time.monotonic()
        if sys.platform != "linux":
            raise LinuxProcessSupervisorError("Linux process supervision is unsupported on this host")
        if not isinstance(request, ProcessLaunchSpec):
            raise TypeError("a validated ProcessLaunchSpec is required")
        request = ProcessLaunchSpec.model_validate(request.model_dump())
        privilege = self._privilege_inspector.current_privilege()
        if privilege.state is not PrivilegeState.UNPRIVILEGED:
            raise LinuxProcessSupervisorError("process launch requires verified UNPRIVILEGED backend state")
        if not self._delegation_available():
            raise LinuxProcessSupervisorError("writable delegated cgroup v2 with cgroup.kill is required")
        executable, working_directory = self._resolve(request)
        if cancellation is not None and cancellation.is_set():
            return self._result(ProcessExecutionState.CANCELLED, None, b"", b"", False, started, request.max_output_bytes)

        cgroup = None
        process = None
        readers = []
        target_released = False
        stdout_data = bytearray()
        stderr_data = bytearray()
        stdout_truncated = [False]
        stderr_truncated = [False]
        try:
            cgroup = Path(tempfile.mkdtemp(prefix="awf-", dir=self._delegated_root))
            if cgroup.is_symlink() or cgroup.parent.resolve(strict=True) != self._delegated_root.resolve(strict=True):
                raise LinuxProcessSupervisorError("private cgroup path failed validation")
            if not (cgroup / "cgroup.procs").is_file() or not (cgroup / "cgroup.kill").is_file():
                raise LinuxProcessSupervisorError("delegated cgroup lacks required cgroup controls")
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    _BOOTSTRAP,
                    str(executable),
                    str(executable),
                    *request.arguments,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=working_directory,
                env=dict(request.environment),
                close_fds=True,
                shell=False,
                bufsize=0,
            )
            if process.stdin is None or process.stdout is None or process.stderr is None:
                raise LinuxProcessSupervisorError("bootstrap process pipes could not be created")
            # The bootstrap blocks on stdin and cannot execute the target yet.
            self._write_control(cgroup / "cgroup.procs", str(process.pid))
            members = (cgroup / "cgroup.procs").read_text(encoding="ascii").split()
            if str(process.pid) not in members:
                raise LinuxProcessSupervisorError("bootstrap cgroup membership could not be verified")
            readers = [
                threading.Thread(target=self._drain, args=(process.stdout, stdout_data, stdout_truncated, request.max_output_bytes), daemon=True),
                threading.Thread(target=self._drain, args=(process.stderr, stderr_data, stderr_truncated, request.max_output_bytes), daemon=True),
            ]
            for reader in readers:
                reader.start()
            # Treat an uncertain/partial gate write as target release so every
            # subsequent failure is handled only through cgroup-wide cleanup.
            target_released = True
            process.stdin.write(b"1")
            process.stdin.flush()
            process.stdin.close()
            deadline = started + request.timeout_seconds
            state = self._wait_for_process_exit(process, deadline, cancellation)
            # Root exit does not imply descendants exited. Kill and verify the
            # complete cgroup before returning any terminal state.
            self._kill_and_wait(cgroup)
            exit_code = process.poll()
            for reader in readers:
                reader.join(timeout=_CGROUP_EMPTY_TIMEOUT_SECONDS)
                if reader.is_alive():
                    raise LinuxProcessSupervisorError("process output pipe did not close")
            if state is ProcessExecutionState.SUCCEEDED and exit_code != 0:
                state = ProcessExecutionState.FAILED
            return self._result(
                state,
                exit_code if state in {ProcessExecutionState.SUCCEEDED, ProcessExecutionState.FAILED} else None,
                bytes(stdout_data),
                bytes(stderr_data),
                stdout_truncated[0] or stderr_truncated[0],
                started,
                request.max_output_bytes,
            )
        except BaseException:
            if target_released:
                # Once the target may have executed, never fall back to killing
                # only its root PID. cgroup-wide cleanup is mandatory.
                self._kill_and_wait(cgroup)
            elif process is not None and process.poll() is None:
                # Before the gate is released this is only the fixed bootstrap;
                # direct termination cannot leave target descendants behind.
                process.kill()
                process.wait(timeout=_CGROUP_EMPTY_TIMEOUT_SECONDS)
                if cgroup is not None and cgroup.exists() and not self._is_empty(cgroup):
                    self._kill_and_wait(cgroup)
            elif cgroup is not None and cgroup.exists():
                self._kill_and_wait(cgroup)
            raise
        finally:
            if process is not None and process.stdin is not None and not process.stdin.closed:
                process.stdin.close()
            for reader in readers:
                reader.join(timeout=0.1)
            if cgroup is not None and cgroup.exists():
                if not self._is_empty(cgroup):
                    raise LinuxProcessSupervisorError("refusing to remove a non-empty process cgroup")
                cgroup.rmdir()
