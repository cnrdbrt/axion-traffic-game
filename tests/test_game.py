import pytest

from app.game import GameError, gross_payout, resolve, validate_stake, validate_threshold


@pytest.mark.parametrize(("count", "line", "expected"), [
    (0, 0.5, "under"),
    (10, 10.5, "under"),
    (11, 10.5, "over"),
    (999, 999.5, "under"),
])
def test_over_under_has_unambiguous_result(count, line, expected):
    assert resolve(count, line) == expected


@pytest.mark.parametrize("line", [0, 1, 10, 10.25, -0.5, 10001, float("nan")])
def test_threshold_rejects_integer_and_invalid_lines(line):
    with pytest.raises(GameError):
        validate_threshold(line)


def test_stake_uses_integer_minor_units():
    assert validate_stake(100) == 100
    with pytest.raises(GameError):
        validate_stake(99)


def test_payout_rounds_down_to_minor_unit_and_includes_stake():
    assert gross_payout(101, 1.9) == 191
