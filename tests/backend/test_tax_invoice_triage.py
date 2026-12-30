from __future__ import annotations

import hashlib

import pytest

from agent_backend.tax_invoice_triage import (
    SAMPLE_RATE_PERCENT,
    SAMPLING_ALGORITHM_VERSION,
    select_sampled_documents,
)


def _digest(index: int) -> str:
    return hashlib.sha256(f"synthetic-invoice-{index}".encode()).hexdigest()


def test_sampling_is_deterministic_and_uses_content_identity() -> None:
    digests = [_digest(index) for index in range(1000)]

    first = select_sampled_documents(digests)
    second = select_sampled_documents(reversed(digests))

    assert first == second
    assert all(digest in digests for digest in first)
    assert 0 < len(first) < 100
    assert SAMPLING_ALGORITHM_VERSION == "sha256-threshold-minimum-one/1"
    assert SAMPLE_RATE_PERCENT == 5


def test_sampling_selects_at_least_one_document_for_small_nonempty_batches() -> None:
    for size in range(1, 20):
        digests = [_digest(index) for index in range(size)]
        selected = select_sampled_documents(digests)
        assert len(selected) >= 1
        assert selected.issubset(set(digests))


def test_sampling_returns_empty_for_empty_batch() -> None:
    assert select_sampled_documents([]) == frozenset()


def test_sampling_deduplicates_identical_content() -> None:
    digest = _digest(1)
    assert select_sampled_documents([digest, digest]) <= {digest}
    assert len(select_sampled_documents([digest, digest])) == 1


@pytest.mark.parametrize("digest", ["", "A" * 64, "g" * 64, "0" * 63])
def test_sampling_rejects_invalid_content_digest(digest: str) -> None:
    with pytest.raises(ValueError):
        select_sampled_documents([digest])
