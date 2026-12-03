import time
from collections import defaultdict


def normalize_email(email: str) -> str:
    return email.strip().lower()


def client_ip_from(forwarded_for: str | None, peer: str | None = None) -> str:
    """La última dirección de X-Forwarded-For es la que agregó el proxy. Si no hay, el socket."""
    if forwarded_for:
        parts = [part.strip() for part in forwarded_for.split(",") if part.strip()]
        if parts:
            return parts[-1][:64]
    if peer and peer.strip():
        return peer.strip()[:64]
    return "unknown"


class SlidingWindow:
    """Límite en memoria. En Railway hay un solo proceso; se reinicia con cada deploy."""

    def __init__(self, limit: int, window_seconds: int) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = defaultdict(list)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        recent = [stamp for stamp in self._hits.get(key, []) if now - stamp < self.window_seconds]
        if len(recent) >= self.limit:
            self._hits[key] = recent
            return False
        recent.append(now)
        self._hits[key] = recent
        return True


class EmailSendLimit:
    """Correos de confirmación por dirección: 3 por hora y 10 por día.

    El conteo vive en memoria y se reinicia con el proceso, igual que el límite por IP.
    """

    def __init__(
        self,
        *,
        hour_limit: int = 3,
        day_limit: int = 10,
        clock=None,
    ) -> None:
        self.hour_limit = hour_limit
        self.day_limit = day_limit
        self._clock = clock or time.monotonic
        self._hits: dict[str, list[float]] = defaultdict(list)

    def allow(self, email: str) -> bool:
        key = normalize_email(email)
        if not key:
            return False
        now = self._clock()
        day = 24 * 60 * 60
        hour = 60 * 60
        recent = [stamp for stamp in self._hits.get(key, []) if now - stamp < day]
        sent_this_hour = sum(1 for stamp in recent if now - stamp < hour)
        if sent_this_hour >= self.hour_limit or len(recent) >= self.day_limit:
            self._hits[key] = recent
            return False
        recent.append(now)
        self._hits[key] = recent
        return True


ingest_by_key = SlidingWindow(limit=12, window_seconds=60 * 60)
alerts_by_ip = SlidingWindow(limit=10, window_seconds=60 * 60)
requests_by_ip = SlidingWindow(limit=10, window_seconds=60 * 60)
v1_by_ip = SlidingWindow(limit=60, window_seconds=60)
alert_emails = EmailSendLimit()
