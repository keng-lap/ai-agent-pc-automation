import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import agent_backend.winget_inventory as inventory
from agent_backend.winget_inventory import (
    WinGetInventoryError,
    parse_winget_export,
    read_installed_packages,
)


def export_payload(packages=None):
    return json.dumps(
        {
            "$schema": "https://aka.ms/winget-packages.schema.2.0.json",
            "CreationDate": "2026-12-02T00:00:00.000-00:00",
            "Sources": [
                {
                    "SourceDetails": {
                        "Name": "winget",
                        "Argument": "https://cdn.winget.microsoft.com/cache",
                    },
                    "Packages": packages if packages is not None else [
                        {"PackageIdentifier": "Example.Editor", "Version": "2.4.1"}
                    ],
                }
            ],
        }
    )


def test_inventory_uses_exact_package_id_and_does_not_infer_scope_or_publisher():
    [candidate] = parse_winget_export(export_payload())

    assert candidate.package_id == "Example.Editor"
    assert candidate.display_name == "Example.Editor"
    assert candidate.version == "2.4.1"
    assert candidate.scope is None
    assert candidate.publisher is None
    assert candidate.evidence_status == "CONDITIONAL"


@pytest.mark.parametrize(
    "payload",
    [
        "not-json",
        json.dumps({"Sources": "invalid"}),
        json.dumps({"Sources": [{"Packages": [{"Version": "1.0"}]}]}),
        json.dumps({"Sources": [{"Packages": [{"PackageIdentifier": "bad id"}]}]}),
    ],
)
def test_inventory_rejects_malformed_or_incomplete_export(payload):
    with pytest.raises(WinGetInventoryError):
        parse_winget_export(payload)


def test_inventory_rejects_duplicate_package_identity():
    package = {"PackageIdentifier": "Example.Editor", "Version": "2.4.1"}
    with pytest.raises(WinGetInventoryError, match="duplicate"):
        parse_winget_export(export_payload([package, package]))


def test_inventory_rejects_more_than_one_hundred_candidates():
    packages = [
        {"PackageIdentifier": f"Example.Package{i}", "Version": "1.0"}
        for i in range(101)
    ]
    with pytest.raises(WinGetInventoryError, match="candidate limit"):
        parse_winget_export(export_payload(packages))


def test_inventory_runner_uses_fixed_read_only_arguments_and_shell_false(tmp_path):
    executable = tmp_path / "winget.exe"
    executable.write_text("test", encoding="utf-8")
    calls = []

    def fake_runner(args, **kwargs):
        calls.append((args, kwargs))
        output = Path(args[args.index("--output") + 1])
        output.write_text(export_payload(), encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout=b"\\x81", stderr=b"\\x81")

    [candidate] = read_installed_packages(
        runner=fake_runner,
        executable=executable,
    )

    assert candidate.package_id == "Example.Editor"
    args, kwargs = calls[0]
    assert args[1:3] == ["export", "--output"]
    assert "--include-versions" in args
    assert "--accept-source-agreements" in args
    assert kwargs["shell"] is False
    assert kwargs["capture_output"] is True
    assert kwargs["text"] is False
    assert kwargs["timeout"] == 30


def test_inventory_nonzero_exit_fails_closed(tmp_path):
    executable = tmp_path / "winget.exe"
    executable.write_text("test", encoding="utf-8")

    def fake_runner(_args, **_kwargs):
        return SimpleNamespace(returncode=1, stdout=b"\\x81", stderr=b"\\x81")

    with pytest.raises(WinGetInventoryError):
        read_installed_packages(runner=fake_runner, executable=executable)


def test_inventory_timeout_fails_closed(tmp_path):
    executable = tmp_path / "winget.exe"
    executable.write_text("test", encoding="utf-8")

    def fake_runner(_args, **_kwargs):
        raise inventory.subprocess.TimeoutExpired("winget", 30)

    with pytest.raises(WinGetInventoryError):
        read_installed_packages(runner=fake_runner, executable=executable)
