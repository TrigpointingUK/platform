"""
Validation tests for the TLog create/update schemas.
"""

from datetime import date, time

import pytest
from pydantic import ValidationError

from api.schemas.tlog import TLogCreate, TLogUpdate


def _create(**overrides):
    fields = {"date": date(2024, 1, 1), "time": time(12, 0), "condition": "G"}
    fields.update(overrides)
    return TLogCreate(**fields)


@pytest.mark.parametrize("score", [0, 5, 10])
def test_create_accepts_scores_out_of_ten(score):
    assert _create(score=score).score == score


@pytest.mark.parametrize("score", [-1, 11, 32767, -32768])
def test_create_rejects_out_of_range_score(score):
    with pytest.raises(ValidationError):
        _create(score=score)


@pytest.mark.parametrize("score", [-1, 11, 32767])
def test_update_rejects_out_of_range_score(score):
    with pytest.raises(ValidationError):
        TLogUpdate(score=score)


def test_update_allows_score_to_be_omitted():
    assert TLogUpdate().score is None
