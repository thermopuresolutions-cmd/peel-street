"""Spending guard: estimates every paid call and refuses to exceed the daily/monthly caps."""
from __future__ import annotations

import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from .common import STATE_DIR, log, read_json, write_json

SPEND_FILE = STATE_DIR / "spend.json"
_LOCK = threading.Lock()


class BudgetExceeded(RuntimeError):
    pass


class Budget:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.prices = cfg["prices"]
        self.daily_cap = float(cfg["budget"]["daily_cap_usd"])
        self.monthly_cap = float(cfg["budget"]["monthly_cap_usd"])
        tz = ZoneInfo(cfg["channel"]["timezone"])
        self.today = datetime.now(tz).strftime("%Y-%m-%d")
        self.month = self.today[:7]
        self.data = read_json(SPEND_FILE, {})

    def spent_today(self) -> float:
        return float(self.data.get(self.today, 0.0))

    def spent_month(self) -> float:
        return sum(float(v) for k, v in self.data.items() if k.startswith(self.month))

    def episode_estimate(self) -> float:
        d = self.cfg["daily"]
        scenes = int(d["scenes"])
        video = scenes * int(d["clip_seconds"]) * float(self.prices["video_per_second"])
        images = scenes * float(self.prices["image"])
        return round(video + images + float(self.prices["writer_per_episode"]), 4)

    def can_afford(self, amount: float) -> bool:
        return (
            self.spent_today() + amount <= self.daily_cap + 1e-9
            and self.spent_month() + amount <= self.monthly_cap + 1e-9
        )

    def charge(self, amount: float, what: str) -> None:
        """Call BEFORE a paid request. Raises if it would break a cap. Thread-safe."""
        with _LOCK:
            self._charge(amount, what)

    def _charge(self, amount: float, what: str) -> None:
        if not self.can_afford(amount):
            raise BudgetExceeded(
                f"Plafond atteint ({what}, {amount:.3f} $) : aujourd'hui {self.spent_today():.2f}/{self.daily_cap} $, "
                f"ce mois {self.spent_month():.2f}/{self.monthly_cap} $"
            )
        self.data[self.today] = round(self.spent_today() + amount, 4)
        write_json(SPEND_FILE, self.data)
        log(f"  [budget] +{amount:.3f} $ ({what}) -> jour {self.spent_today():.2f} $, mois {self.spent_month():.2f} $")
