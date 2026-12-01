"""Tests for conservative manifest Publisher and Authenticode subject matching."""

import pytest

from agent_backend.publisher_identity import publisher_matches_signer


@pytest.mark.parametrize(
    ("publisher", "subject"),
    [
        ("Acme Inc", "CN=Acme Editor, O=Acme Inc, C=US"),
        ("Figma, Inc.", "CN=Figma, O=Figma Incorporated, C=US"),
        ("Acme, Inc.", r"CN=Acme Editor, O=ACME\, Inc., C=US"),
        (
            "GitHub, Inc.",
            'C=US, S=California, L=San Francisco, O="GitHub, Inc.", CN="GitHub, Inc."',
        ),
    ],
)
def test_manifest_publisher_matches_signer_organization_with_conservative_normalization(
    publisher,
    subject,
):
    assert publisher_matches_signer(publisher, subject) is True


def test_common_name_is_used_only_when_subject_has_no_organization():
    assert publisher_matches_signer("Acme Incorporated", "CN=Acme Inc, C=US") is True
    assert publisher_matches_signer(
        "Acme Inc",
        "CN=Acme Inc, O=Different Publisher, C=US",
    ) is False


@pytest.mark.parametrize(
    ("publisher", "subject"),
    [
        ("Acme Inc", "CN=Acme Inc, O=Evil Corp"),
        ("Acme Inc", "CN=Acme Inc, O=Acme Inc, O=Evil Corp"),
        ("Acme Inc", "CN=Acme Inc, O=Acme LLC"),
        ("Acme Inc", "C=US"),
        ("", "CN=Acme Inc, O=Acme Inc"),
        ("Acme Inc", "CN=Acme Inc, O=Acme Inc\\"),
        ('Acme Inc', 'CN=Acme Inc, O="Acme Inc'),
    ],
)
def test_ambiguous_or_conflicting_signer_identity_fails_closed(publisher, subject):
    assert publisher_matches_signer(publisher, subject) is False
