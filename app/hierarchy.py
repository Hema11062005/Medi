"""Reporting lines: who works below whom."""
from collections import defaultdict, deque

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models


def children(db: Session) -> dict[int, list[int]]:
    kids: dict[int, list[int]] = defaultdict(list)
    for uid, mid in db.execute(select(models.User.id, models.User.manager_id)):
        if mid:
            kids[mid].append(uid)
    return kids


def below(user_id: int, kids: dict[int, list[int]]) -> set[int]:
    """Everyone who reports to user_id, directly or through someone else."""
    seen: set[int] = set()
    queue = deque(kids.get(user_id, []))
    while queue:
        x = queue.popleft()
        if x not in seen:
            seen.add(x)
            queue.extend(kids.get(x, []))
    return seen


def would_loop(db: Session, user_id: int, manager_id: int) -> bool:
    """True if making manager_id the boss of user_id would create a cycle."""
    return manager_id == user_id or manager_id in below(user_id, children(db))
