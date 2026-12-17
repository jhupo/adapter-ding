"""Per-session callback deduplication."""

from collections import OrderedDict
import time

from nonebot.utils import logger_wrapper

log = logger_wrapper("dingtalk")


class DeduplicationCache:
    """Bounded first-seen TTL deduplication set for Stream callback messages."""

    def __init__(self, *, capacity: int = 2048, ttl: float = 600.0) -> None:
        self._capacity = max(1, capacity)
        self._ttl = ttl
        self._entries: OrderedDict[str, float] = OrderedDict()

    def check_and_record(self, key: str) -> bool:
        """Return True if key was already seen within TTL; otherwise record it."""
        now = time.monotonic()
        self._evict_expired(now)

        if key in self._entries:
            return True

        self._entries[key] = now + self._ttl
        while len(self._entries) > self._capacity:
            self._entries.popitem(last=False)
        return False

    def _evict_expired(self, now: float) -> None:
        while self._entries:
            oldest_key, expires_at = next(iter(self._entries.items()))
            if expires_at > now:
                break
            del self._entries[oldest_key]

    def __len__(self) -> int:
        self._evict_expired(time.monotonic())
        return len(self._entries)
