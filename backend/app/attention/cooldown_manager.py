"""Cooldown manager controlling notification pacing and suppression intervals."""

import time
from typing import Dict, Optional


class CooldownManager:
    """Session-scoped manager tracking last notification timestamps and enforcing cooldown windows."""

    def __init__(self, default_cooldown_seconds: float = 30.0) -> None:
        self.default_cooldown_seconds = default_cooldown_seconds
        # key -> timestamp of last notification
        self._last_alert_times: Dict[str, float] = {}
        # key -> bool indicating if acknowledged
        self._acknowledged_keys: Dict[str, bool] = {}

    def is_on_cooldown(
        self,
        key: str,
        cooldown_seconds: Optional[float] = None,
        current_time: Optional[float] = None,
    ) -> bool:
        """True if the key was notified within the cooldown window or has been acknowledged."""
        now = current_time if current_time is not None else time.time()
        cd = cooldown_seconds if cooldown_seconds is not None else self.default_cooldown_seconds

        # If already acknowledged and no cooldown override, suppress
        if self._acknowledged_keys.get(key, False):
            # Check if within cooldown since acknowledgement
            last_time = self._last_alert_times.get(key, 0.0)
            if now - last_time < cd:
                return True

        if key not in self._last_alert_times:
            return False

        elapsed = now - self._last_alert_times[key]
        return elapsed < cd

    def record_alert(self, key: str, current_time: Optional[float] = None) -> None:
        """Record that an alert was dispatched for key."""
        now = current_time if current_time is not None else time.time()
        self._last_alert_times[key] = now

    def acknowledge_key(self, key: str, current_time: Optional[float] = None) -> None:
        """Mark a key as acknowledged by the user."""
        now = current_time if current_time is not None else time.time()
        self._acknowledged_keys[key] = True
        self._last_alert_times[key] = now

    def dismiss_key(self, key: str, current_time: Optional[float] = None) -> None:
        """Mark a key as dismissed by the user."""
        now = current_time if current_time is not None else time.time()
        self._acknowledged_keys[key] = True
        self._last_alert_times[key] = now

    def reset_key(self, key: str) -> None:
        """Clear record for a key to allow fresh alerts (e.g. on material escalation)."""
        self._last_alert_times.pop(key, None)
        self._acknowledged_keys.pop(key, None)

    def reset(self) -> None:
        """Clear all cooldown tracking for a new session."""
        self._last_alert_times.clear()
        self._acknowledged_keys.clear()

