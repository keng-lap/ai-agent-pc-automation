from __future__ import annotations

from pathlib import Path

from agent_backend.tax_invoice_reader.runtime import find_tesseract_executable


def test_resolves_setup_managed_per_user_tesseract(monkeypatch, tmp_path: Path) -> None:
    install = tmp_path / "Programs" / "Tesseract-OCR"
    install.mkdir(parents=True)
    executable = install / "tesseract.exe"
    executable.write_bytes(b"synthetic executable")

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.setattr("agent_backend.tax_invoice_reader.runtime.shutil.which", lambda _: None)

    assert find_tesseract_executable() == str(executable.resolve())


def test_returns_none_when_tesseract_is_not_installed(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.setattr("agent_backend.tax_invoice_reader.runtime.shutil.which", lambda _: None)

    assert find_tesseract_executable() is None


def test_falls_back_to_tesseract_on_path(monkeypatch, tmp_path: Path) -> None:
    executable = tmp_path / "tesseract.exe"
    executable.write_bytes(b"synthetic executable")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.setattr(
        "agent_backend.tax_invoice_reader.runtime.shutil.which",
        lambda _: str(executable),
    )

    assert find_tesseract_executable() == str(executable.resolve())
