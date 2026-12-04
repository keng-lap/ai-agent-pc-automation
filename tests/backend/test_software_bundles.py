def test_bundle_toggle_digest_binds_target_owner_and_session() -> None:
    from agent_backend.software_bundle_api import _bundle_toggle_digest

    base = _bundle_toggle_digest(
        action_id="a" * 32,
        enabled=True,
        expected_enabled=False,
        owner_id="owner-a",
        session_id="session-a",
    )
    assert base != _bundle_toggle_digest(
        action_id="a" * 32,
        enabled=False,
        expected_enabled=False,
        owner_id="owner-a",
        session_id="session-a",
    )
    assert base != _bundle_toggle_digest(
        action_id="a" * 32,
        enabled=True,
        expected_enabled=False,
        owner_id="owner-b",
        session_id="session-a",
    )
    assert base != _bundle_toggle_digest(
        action_id="a" * 32,
        enabled=True,
        expected_enabled=False,
        owner_id="owner-a",
        session_id="session-b",
    )


def test_bundle_execution_setting_defaults_off_and_persists_per_owner(tmp_path: Path) -> None:
    path = tmp_path / "bundle-settings.sqlite3"
    store = SQLiteBundleStore(path, secure_storage=_SecureStorage())

    assert store.get_execution_enabled(owner_id="owner-a") is False
    assert store.get_execution_enabled(owner_id="owner-b") is False

    assert store.set_execution_enabled(owner_id="owner-a", enabled=True) is True
    assert store.get_execution_enabled(owner_id="owner-a") is True
    assert store.get_execution_enabled(owner_id="owner-b") is False

    store.close()
    reopened = SQLiteBundleStore(path, secure_storage=_SecureStorage())
    assert reopened.get_execution_enabled(owner_id="owner-a") is True
    assert reopened.set_execution_enabled(owner_id="owner-a", enabled=Fal