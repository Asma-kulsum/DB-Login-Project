import math
import threading
import time

from fastapi import HTTPException, status


class LoginAttemptLimiter:
    def __init__(self, maximum_attempts: int = 5, window_seconds: int = 900) -> None:
        self.maximum_attempts = maximum_attempts
        self.window_seconds = window_seconds
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._remove_expired(now)
            attempts = self._attempts.get(key, [])
            if len(attempts) >= self.maximum_attempts:
                retry_after = math.ceil(
                    self.window_seconds - (now - attempts[0])
                )
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many failed login attempts. Please try again later.",
                    headers={"Retry-After": str(max(retry_after, 1))},
                )

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._remove_expired(now)
            self._attempts.setdefault(key, []).append(now)

    def clear(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)

    def clear_all(self) -> None:
        with self._lock:
            self._attempts.clear()

    def _remove_expired(self, now: float) -> None:
        expired_keys = []
        for key, timestamps in self._attempts.items():
            recent = [
                attempt
                for attempt in timestamps
                if now - attempt < self.window_seconds
            ]
            if recent:
                self._attempts[key] = recent
            else:
                expired_keys.append(key)
        for key in expired_keys:
            del self._attempts[key]
