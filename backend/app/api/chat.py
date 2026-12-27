from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..agent.loop import run_turn
from ..auth import RateLimit, current_user, raw_token
from ..config import settings
from ..db import get_db
from ..models import ChatSession, User
from .commerce import SSE_HEADERS, sse

router = APIRouter(prefix="/api")
chat_limit = RateLimit(60)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    session_id: str | None = None


@router.post("/chat", dependencies=[Depends(chat_limit)])
def chat(body: ChatIn, token: str = Depends(raw_token), user: User = Depends(current_user),
         db: Session = Depends(get_db)):
    if not settings.llm_api_key:
        raise HTTPException(503, "Genie needs LLM_API_KEY to be set on the server")
    if body.session_id:
        session = db.get(ChatSession, body.session_id)
        if not session or session.user_id != user.id:
            raise HTTPException(404, "No such chat")
    else:
        session = ChatSession(user_id=user.id)
        db.add(session)
        db.commit()

    async def stream():
        yield sse({"type": "session", "session_id": session.id})
        async for event in run_turn(user, token, session.id, body.message):
            yield sse(event)

    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)
