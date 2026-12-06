"""Tests for the read-only fixed-drive capacity endpoint."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from agent_backend import storage_api


def usage(total, used, free):
    return SimpleNamespace(total=total, used=used, free=free)


@pytest.fixture
def windows_platform(monkeypatch):
    monkeypatch.setattr(storage_api.sys, "platform", "win32")


def test_windows_drive_enumerator_returns_only_fixed_logical_drives(monkeypatch):
    monkeypatch.setattr(storage_api.sys, "platform", "win32")

    class FakeKernel32:
        GetLogicalDrives = lambda self: (1 << 2) | (1 << 3) | (1 << 4)
        GetDriveTypeW = lambda self, root: 3 if root in ("C:\\", "E:\\") else 2

    kernel32 = FakeKernel32()
    monkeypatch.setattr(storage_api.ctypes, "WinDLL", lambda *_args, **_kwargs: kernel32, raising=False)

    assert storage_api._windows_fixed_drive_roots() == ("C:\\", "E:\\")


def test_returns_fixed_drive_capacity_and_marks_only_staging_volume(windows_platform):
    snapshot = storage_api.collect_storage_snapshot(
        Path(r"D:\\agent\\winget-work"),
        drive_roots=("C:\\", "D:\\"),
        usage_reader=lambda root: usage(1000, 400, 600) if root == "C:\\" else usage(2000, 500, 1500),
    )

    assert snapshot.available is True
    assert snapshot.reason is None
    assert [(item.drive, item.total_bytes, item.free_bytes, item.is_staging_volume)
            for item in snapshot.drives] == [
        ("C:", 1000, 600, False),
        ("D:", 2000, 1500, True),
    ]


def test_skips_inaccessible_drive_and_marks_snapshot_partial(windows_platform):
    def usage_reader(root):
        if root == "D:\\":
            raise OSError("synthetic inaccessible drive")
        return usage(1000, 400, 600)

    snapshot = storage_api.collect_storage_snapshot(
        Path(r"C:\\work"),
        drive_roots=("C:\\", "D:\\"),
        usage_reader=usage_reader,
    )

    assert snapshot.available is True
    assert snapshot.reason == "partial"
    assert [item.drive for item in snapshot.drives] == ["C:"]


@pytest.mark.parametrize("root", ("relative", "not-a-drive"))
def test_ignores_malformed_drive_roots(windows_platform, root):
    snapshot = storage_api.collect_storage_snapshot(
        Path(r"C:\\work"),
        drive_roots=(root,),
        usage_reader=lambda _root: usage(1000, 400, 600),
    )

    assert snapshot.available is False
    assert snapshot.reason == "drive_capacity_unavailable"
    assert snapshot.drives == ()


def test_rejects_impossible_capacity_values(windows_platform):
    snapshot = storage_api.collect_storage_snapshot(
        Path(r"C:\\work"),
        drive_roots=("C:\\",),
        usage_reader=lambda _root: usage(100, 10, 200),
    )

    assert snapshot.available is False
    assert snapshot.reason == "drive_capacity_unavailable"


def test_non_windows_platform_returns_unknown_without_drive_access(monkeypatch):
    monkeypatch.setattr(storage_api.sys, "platform", "linux")
    snapshot = storage_api.collect_storage_snapshot(
        Path("/tmp/winget-work"),
        drive_roots=("C:\\",),
        usage_reader=lambda _root: pytest.fail("must not inspect drives off Windows"),
    )

    assert snapshot.available is False
    assert snapshot.reason == "platform_unsupported"
    assert snapshot.drives == ()


def test_endpoint_does_not_expose_staging_path(windows_platform, monkeypatch, tmp_path):
    monkeypatch.setattr(
        storage_api,
        "collect_storage_snapshot",
        lambda work_root: storage_api.StorageSnapshot(
            available=True,
            reason=None,
            checked_at="2026-12-06T00:00:00Z",
            drives=(),
        ),
    )
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(settings=SimpleNamespace(job_store_path=tmp_path / "jobs.sqlite"))
        )
    )

    response = storage_api.get_storage_snapshot(request)

    assert response.available is True
    assert str(tmp_path) not in response.model_dump_json()
