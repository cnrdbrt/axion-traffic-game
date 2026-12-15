import pytest
from app.game import GameError,gross_payout,resolve,validate_threshold

def test_over_under_resolution():
    assert resolve(11,10.5)=="over"
    assert resolve(10,10.5)=="under"

def test_whole_number_threshold_rejected_to_avoid_push():
    with pytest.raises(GameError):
        validate_threshold(10)

def test_payout_includes_stake_and_rounds_down():
    assert gross_payout(250,2.25)==562
