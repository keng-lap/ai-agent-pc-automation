"""Deterministic operational risk triage and invoice spot sampling.

This module only classifies extraction quality. It does not make tax eligibility
or statutory approval decisions.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

SAMPLE_RATE_PERCENT = 5
SAMPLING_ALGORITHM_VERSION = "sha256-threshold-minimum-one/1"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_HASH_SPACE = 1 << 256


def select_sampled_documents(content_digests: Iterable[str]) -> frozenset[str]:
    """Select a stable 5% sample, with one minimum when candidates exist.

    The SHA-256 digest is the sampling input, so unchanged document content has
    stable membership across rescans and process restarts. Duplicate digests
    are treated as one document identity.
    """
    digests = set(content_digests)
    if any(not isinstance(item, str) or not _SHA256.fullmatch(item) for item in digests):
        raise ValueError("sample content digest must be a lowercase SHA-256 value")
    if not digests:
        return frozenset()

    selected = {
        digest
        for digest in digests
        if int(digest, 16) * 100 < SAMPLE_RATE_PERCENT * _HASH_SPACE
    }
    if not selected:
        selected.add(min(digests))
    return frozenset(selected)
