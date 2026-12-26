import asyncio
import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..database import SessionLocal
from ..events import hub
from ..security import current_user

router = APIRouter(tags=["realtime"])


@router.get("/events")
async def stream(request: Request):
    """Server-sent events. Send the bearer token in the Authorization header."""
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(401, "Bearer token required")
    with SessionLocal() as db:  # short-lived: do not hold a DB session open for the stream
        me = current_user(token=auth.split(" ", 1)[1], db=db)
        role, uid = me.role.value, me.id

    async def gen():
        sub = hub.subscribe(role, asyncio.get_running_loop(), uid)
        try:
            yield "retry: 3000\n\n"
            yield f"data: {json.dumps({'topic': 'hello', 'text': 'Live updates connected'})}\n\n"
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(sub.queue.get(), timeout=15)
                    yield f"data: {json.dumps(ev)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            hub.unsubscribe(sub)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
