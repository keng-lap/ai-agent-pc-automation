from __future__ import annotations

from typing import cast

import pytest
from pydantic import ValidationError

from agent_backend.platform_ports import (
    CONTRACT_VERSION,
    CapabilityDiscovery,
    CapabilityReason,
    CapabilitySnapshot,
    CapabilityState,
    CapabilityStatus,
    PlatformId,
    PrivilegeState,
    PrivilegeStatus,
    ProcessExecutionResult,
    ProcessExecutionState,
    ProcessLaunchSpec,
)


class FakeDiscovery:
    def __init__(self, platform: PlatformId, state: CapabilityState) -> None:
        self.platform = platform
        self.state = state

    def discover(self) -> CapabilitySnapshot:
        return CapabilitySnapshot(
            contract_version=CONTRACT_VERSION,
            platform=self.platform,
            observed_at="2026-01-01T00:00:00Z",
            capabilities={
                "secure_state_storage": CapabilityStatus(
                    state=self.state,
                    reason=CapabilityReason(
                        code="PROVIDER_NOT_CONFIGURED",
                        message="No reviewed provider is configured.",
                    ),
                    provider="fake",
                )
            },
        )


@pytest.mark.parametrize("platform", list(PlatformId))
def test_discovery_contract_is_read_only_and_versioned(platform: PlatformId) -> None:
    discovery = cast(CapabilityDiscovery, FakeDiscovery(platform, CapabilityState.UNKNOWN))

    snapshot = discovery.discover()

    assert snapshot.contract_version == "1.0"
    assert snapshot.platform is platform
    assert snapshot.capabilities["secure_state_storage"].state is CapabilityState.UNKNOWN
    assert snapshot.capabilities["secure_state_storage"].reason is not None


@pytest.mark.parametrize(
    "state",
    [
        CapabilityState.AVAILABLE,
        CapabilityState.UNAVAILABLE,
        CapabilityState.NEEDS_PERMISSION,
        CapabilityState.DEGRADED,
        CapabilityState.UNKNOWN,
    ],
)
def test_all_capability_states_are_serializable(state: CapabilityState) -> None:
    status = CapabilityStatus(state=state, provider="fake")

    assert CapabilityStatus.model_validate(status.model_dump()) == status


def test_unknown_is_not_coerced_to_available() -> None:
    snapshot = FakeDiscovery(PlatformId.MACOS, CapabilityState.UNKNOWN).discover()

    assert snapshot.capabilities["secure_state_storage"].state is CapabilityState.UNKNOWN


def test_contract_rejects_unknown_fields_and_invalid_reason_codes() -> None:
    with pytest.raises(ValidationError):
        CapabilityStatus(state="AVAILABLE", provider="fake", authorized=True)

    with pytest.raises(ValidationError):
        CapabilityReason(code="lowercase", message="Invalid reason code")


@pytest.mark.parametrize("state", list(PrivilegeState))
def test_privilege_states_are_typed_and_serializable(state: PrivilegeState) -> None:
    status = PrivilegeStatus(
        state=state,
        provider="test-provider",
        reason_code="INSPECTION_RESULT",
        evidence=("NATIVE_TOKEN_QUERY",),
    )

    assert PrivilegeStatus.model_validate(status.model_dump()) == status


def test_privilege_status_rejects_unknown_fields_and_invalid_reason_codes() -> None:
    with pytest.raises(ValidationError):
        PrivilegeStatus(
            state=PrivilegeState.UNKNOWN,
            provider="test",
            reason_code="bad-code",
            authorized=True,
        )


def test_process_launch_spec_uses_registry_ids_and_bounded_argv_environment() -> None:
    request = ProcessLaunchSpec(
        executable_id="git",
        arguments=("status", "--short"),
        environment={"LANG": "C"},
        working_directory_id="repo_root",
        timeout_seconds=5.0,
        max_output_bytes=4096,
    )

    assert request.executable_id == "git"
    assert request.arguments == ("status", "--short")
    assert request.environment == {"LANG": "C"}
    assert request.max_output_bytes == 4096


def test_process_launch_spec_rejects_paths_shell_fields_and_unbounded_input() -> None:
    with pytest.raises(ValidationError):
        ProcessLaunchSpec(executable_id="/usr/bin/git")

    with pytest.raises(ValidationError):
        ProcessLaunchSpec(executable_id="git", command="git status")

    with pytest.raises(ValidationError):
        ProcessLaunchSpec(executable_id="git", arguments=("bad\x00argument",))

    with pytest.raises(ValidationError):
        ProcessLaunchSpec(executable_id="git", environment={"PATH": "/untrusted"})

    with pytest.raises(ValidationError):
        ProcessLaunchSpec(executable_id="git", max_output_bytes=2_000_000)


def test_process_launch_spec_rejects_dynamic_loader_environment_variables() -> None:
    with pytest.raises(ValidationError):
        ProcessLaunchSpec(executable_id="git", environment={"LD_PRELOAD": "/tmp/inject.so"})


def test_process_result_requires_redaction_and_bounded_output() -> None:
    result = ProcessExecutionResult(
        state=ProcessExecutionState.SUCCEEDED,
        exit_code=0,
        stdout="ok",
        redaction_applied=True,
        duration_ms=12,
    )

    assert result.redaction_applied is True
    assert ProcessExecutionResult.model_validate(result.model_dump()) == result

    with pytest.raises(ValidationError):
        ProcessExecutionResult(
            state=ProcessExecutionState.SUCCEEDED,
            exit_code=0,
            stdout="secret",
            redaction_applied=False,
            duration_ms=12,
        )

    with pytest.raises(ValidationError):
        ProcessExecutionResult(
            state=ProcessExecutionState.SUCCEEDED,
            exit_code=0,
            stdout="é" * 600_000,
            redaction_applied=True,
            duration_ms=12,
        )


class FakeSuspendedProcessContainment:
    is_open = True

    def assign_suspended_process(self, process_handle: int) -> None:
        pass

    def terminate(self, exit_code: int = 1) -> None:
        pass

    def wait_for_empty(self, timeout_ms: int = 10_000) -> None:
        pass

    def close(self) -> None:
        pass


def test_suspended_process_containment_is_a_distinct_runtime_contract():
    from agent_backend.platform_ports import SuspendedProcessContainment

    provider = FakeSuspendedProcessContainment()

    assert isinstance(provider, SuspendedProcessContainment)
    assert provider.is_open
