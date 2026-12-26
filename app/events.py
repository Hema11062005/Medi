"""In-process realtime event hub.

Routers call emit(db, ...) inside a request. Events are held on the session and only
published after the transaction commits, so clients never refetch data that is not
saved yet. Browsers listen through the /events server-sent-events stream.
Single-process only: to run several workers, swap this hub for Redis pub/sub.
"""
import asyncio
import threading
from dataclasses import dataclass, field

from sqlalchemy import event
from sqlalchemy.orm import Session

from .models import utcnow


@dataclass(eq=False)
class Subscriber:
    role: str
    user_id: int | None
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=200))


class Hub:
    def __init__(self):
        self._subs: set[Subscriber] = set()
        self._lock = threading.Lock()

    def subscribe(self, role: str, loop: asyncio.AbstractEventLoop, user_id: int | None = None) -> Subscriber:
        sub = Subscriber(role, user_id, loop)
        with self._lock:
            self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: Subscriber):
        with self._lock:
            self._subs.discard(sub)

    @property
    def count(self) -> int:
        return len(self._subs)

    def publish(self, ev: dict):
        with self._lock:
            subs = list(self._subs)
        for s in subs:
            if ev.get("user_id") is not None and ev["user_id"] != s.user_id:
                continue  # private to one person
            target = ev.get("role")
            if target and s.role not in (target, "admin"):
                continue
            try:
                s.loop.call_soon_threadsafe(self._put, s.queue, ev)
            except RuntimeError:  # that client's loop has closed
                self.unsubscribe(s)

    @staticmethod
    def _put(q: asyncio.Queue, ev: dict):
        try:
            q.put_nowait(ev)
        except asyncio.QueueFull:
            pass  # a stalled client misses events; it refetches on reconnect


hub = Hub()


def emit(db: Session, topic: str, text: str = "", role: str | None = None, user_id: int | None = None, **data):
    """Queue an event for publication once this session commits."""
    db.info.setdefault("events", []).append(
        {"topic": topic, "text": text, "role": role, "user_id": user_id, "at": utcnow().isoformat() + "Z", **data})


@event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session):
    for ev in session.info.pop("events", []):
        hub.publish(ev)


@event.listens_for(Session, "after_rollback")
def _drop_on_rollback(session: Session):
    session.info.pop("events", None)
