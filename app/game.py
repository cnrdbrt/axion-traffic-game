from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
from typing import Literal
import math
import uuid

Side = Literal["over", "under"]


class GameError(ValueError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def validate_threshold(value: float) -> float:
    if not math.isfinite(value) or value < 0 or value > 10000:
        raise GameError("threshold must be a finite value between 0 and 10000")
    # Half-count lines avoid a push: an integer vehicle count cannot equal x.5.
    if not math.isclose(value * 2, round(value * 2), abs_tol=1e-8) or math.isclose(value, round(value), abs_tol=1e-8):
        raise GameError("threshold must use a half-step line, for example 10.5")
    return float(value)


def validate_stake(stake: int, minimum: int = 100, maximum: int = 1000000) -> int:
    if isinstance(stake, bool) or not isinstance(stake, int) or stake < minimum or stake > maximum:
        raise GameError(f"stake must be an integer between {minimum} and {maximum} minor units")
    return stake


def validate_odds(odds: float) -> float:
    if not math.isfinite(odds) or odds < 1.01 or odds > 100:
        raise GameError("odds must be between 1.01 and 100")
    return round(float(odds), 4)


def resolve(count: int, threshold: float) -> Side:
    if count < 0:
        raise GameError("count cannot be negative")
    line = validate_threshold(threshold)
    return "over" if count > line else "under"


def gross_payout(stake_minor: int, odds: float) -> int:
    # Payout includes the original stake. The amount is rounded down to the
    # smallest currency unit; all monetary arithmetic remains integer based.
    return int((Decimal(stake_minor) * Decimal(str(odds))).quantize(Decimal("1"), rounding=ROUND_DOWN))


def new_id() -> str:
    return str(uuid.uuid4())


@dataclass(frozen=True)
class RoundSchedule:
    betting_seconds: int
    duration_seconds: int

    def validate(self) -> "RoundSchedule":
        if not 5 <= self.betting_seconds <= 300:
            raise GameError("bettingSeconds must be between 5 and 300")
        if not 10 <= self.duration_seconds <= 900:
            raise GameError("durationSeconds must be between 10 and 900")
        return self
