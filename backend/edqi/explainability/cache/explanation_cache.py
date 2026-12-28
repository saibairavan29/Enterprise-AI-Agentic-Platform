import time
import threading
from collections import OrderedDict
from abc import ABC, abstractmethod
from edqi.explainability.logging.explainability_logger import ExplainabilityLogger

class BaseCache(ABC):
    """
    Polymorphic cache interface managing explainability report lookups.
    """
    @abstractmethod
    def get(self, key: str) -> dict:
        pass

    @abstractmethod
    def set(self, key: str, value: dict, timeout: int = 3600):
        pass

    @abstractmethod
    def delete(self, key: str):
        pass

    @abstractmethod
    def clear(self):
        pass


class MemoryCache(BaseCache):
    """
    Thread-safe bounded LRU + TTL in-memory cache implementation.
    """
    def __init__(self, max_entries: int = 128):
        self._store = OrderedDict()
        self._max_entries = max(1, int(max_entries))
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> dict:
        key_str = str(key)
        with self._lock:
            entry = self._store.get(key_str)
            if entry is not None:
                value, expires_at = entry
                if expires_at is None or time.monotonic() <= expires_at:
                    self._store.move_to_end(key_str)
                    self.hits += 1
                    ExplainabilityLogger.cache_hit(key_str)
                    return value
                del self._store[key_str]
            self.misses += 1
        ExplainabilityLogger.cache_miss(key_str)
        return None

    def set(self, key: str, value: dict, timeout: int = 3600):
        key_str = str(key)
        expires_at = (time.monotonic() + timeout) if timeout and timeout > 0 else None
        with self._lock:
            if key_str in self._store:
                self._store.move_to_end(key_str)
            self._store[key_str] = (value, expires_at)
            while len(self._store) > self._max_entries:
                self._store.popitem(last=False)
        ExplainabilityLogger.info(f"Cached explanation report for key: {key_str}")

    def delete(self, key: str):
        key_str = str(key)
        with self._lock:
            if key_str in self._store:
                del self._store[key_str]

    def clear(self):
        with self._lock:
            self._store.clear()
            self.hits = 0
            self.misses = 0
        ExplainabilityLogger.info("Explanation cache cleared.")
