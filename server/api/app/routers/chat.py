"""Chat routes — Phase 1 (plan p6/p7/p11).

- POST /conversations — create a conversation
- GET /conversations — list mine, newest first
- GET /conversations/{id} — detail + full message history (reconnect/resume:
  the client re-reads history after a disconnect instead of losing the reply)
- POST /conversations/{id}/messages — SSE stream of the assistant reply.

Streaming contract (text/event-stream, one JSON object per `data:` line):
  {"type": "delta", "content": "..."}   — token chunk, append to the bubble
  {"type": "done", "message_id": ..., "model": ..., "usage": {"prompt_tokens": n, "completion_tokens": n}}
  {"type": "error", "detail": "..."}    — model call failed; nothing was faked

Every model call is metered into usage_records. The user message is
persisted before streaming starts; the assistant message is persisted
after the stream ends, so a disconnect mid-stream never loses the user
message and the assistant reply can be re-read from history.
"""
import asyncio
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..config import settings
from ..context import build_context_messages, maybe_summarise
from ..database import get_db
from ..deps import get_current_user, get_session_factory, scoped_query
from ..models import Conversation, Message, User
from ..openrouter import OpenRouterClient, get_openrouter_client
from ..schemas import (
    ConversationCreate,
    ConversationDetailResponse,
    ConversationResponse,
    MessageResponse,
    SendMessageRequest,
)
from ..usage import UsageCapExceeded, check_daily_cap, estimate_tokens, record_usage

router = APIRouter(prefix="/conversations", tags=["chat"])


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _conversation_or_404(db: Session, conv_id: str, user: User) -> Conversation:
    conv = (
        scoped_query(db, Conversation, user.id)
        .filter(Conversation.id == conv_id)
        .first()
    )
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="conversation not found")
    return conv


def _message_out(m: Message) -> MessageResponse:
    return MessageResponse(
        id=m.id,
        role=m.role,
        content=m.content,
        model=m.model,
        created_at=m.created_at.isoformat(),
    )


def _conv_out(
    db: Session,
    conv: Conversation,
    with_messages: bool = False,
    message_count: int | None = None,
) -> dict:
    """Serialise one conversation.

    ``message_count`` is passed in by callers that already know it —
    the list endpoint counts every conversation in one GROUP BY, so
    the old per-row ``COUNT(*)`` (N+1) is gone.
    """
    if message_count is None:
        message_count = (
            db.query(func.count(Message.id))
            .filter(Message.conversation_id == conv.id)
            .scalar()
            or 0
        )
    data = {
        "id": conv.id,
        "title": conv.title,
        "summary": conv.summary,
        "created_at": conv.created_at.isoformat(),
        "updated_at": conv.updated_at.isoformat(),
        "message_count": message_count,
    }
    if with_messages:
        messages = (
            db.query(Message)
            .filter(Message.conversation_id == conv.id)
            .order_by(Message.created_at.asc(), Message.id.asc())
            .all()
        )
        data["messages"] = [_message_out(m).model_dump() for m in messages]
        data["message_count"] = len(messages)
    return data


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conv = Conversation(user_id=current_user.id, title=payload.title)
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return _conv_out(db, conv)


@router.get("", response_model=list[ConversationResponse])
def list_conversations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    limit: int = Query(100, ge=1, le=500, description="返回条数上限"),
    offset: int = Query(0, ge=0),
):
    """Mine, newest first.

    One query for the page, one GROUP BY for all message counts —
    previously this ran an extra COUNT(*) per conversation.
    """
    convs = (
        scoped_query(db, Conversation, current_user.id)
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    if not convs:
        return []

    ids = [c.id for c in convs]
    counts = dict(
        db.query(Message.conversation_id, func.count(Message.id))
        .filter(Message.conversation_id.in_(ids))
        .group_by(Message.conversation_id)
        .all()
    )
    return [_conv_out(db, c, message_count=counts.get(c.id, 0)) for c in convs]


@router.get("/{conv_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conv_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conv = _conversation_or_404(db, conv_id, current_user)
    return _conv_out(db, conv, with_messages=True)


def _prepare_turn(db: Session, conv_id: str, user: User, content: str):
    """Blocking part of a chat turn: quota check, persist the user
    message, assemble the model context.

    Kept as a plain function so the async route can push it to a worker
    thread — running these DB calls on the event loop serialised every
    concurrent request behind the slowest query.
    """
    conv = _conversation_or_404(db, conv_id, user)
    check_daily_cap(db, user.id)  # may raise UsageCapExceeded

    db.add(Message(conversation_id=conv.id, user_id=user.id, role="user", content=content))
    if not conv.title:
        conv.title = content[:40]
        db.add(conv)
    db.commit()

    return conv, build_context_messages(db, conv)


@router.post("/{conv_id}/messages")
async def send_message(
    conv_id: str,
    payload: SendMessageRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    client: Optional[OpenRouterClient] = Depends(get_openrouter_client),
    session_factory=Depends(get_session_factory),
):
    if client is None:
        # No key configured: a clear 503, never a fake reply.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="model service not configured: set OPENROUTER_API_KEY",
        )

    try:
        # Phase 4 circuit-breaker: refuse new model spend at the cap.
        conv, context = await run_in_threadpool(
            _prepare_turn, db, conv_id, current_user, payload.content
        )
    except UsageCapExceeded as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))

    model = settings.openrouter_exec_model
    user_id = current_user.id

    async def event_gen():
        sdb = session_factory()
        try:
            full = ""
            usage = None
            # 首 token 前的几秒到几十秒连接完全静默，Caddy / 运营商 NAT
            # 会判定连接死亡而断开。每 15 秒发一行 SSE 注释（客户端天然忽略）。
            agen = client.stream_chat(model, context)
            try:
                while True:
                    try:
                        delta, chunk_usage = await asyncio.wait_for(agen.__anext__(), timeout=15)
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
                        continue
                    if delta:
                        full += delta
                        yield _sse({"type": "delta", "content": delta})
                    if chunk_usage is not None:
                        usage = chunk_usage
            except Exception as exc:  # model/network failure mid-stream
                yield _sse({"type": "error", "detail": f"model request failed: {exc}"})
                return
            finally:
                aclose = getattr(agen, "aclose", None)
                if aclose is not None:
                    try:
                        await aclose()
                    except Exception:  # noqa: BLE001 — 关闭失败不影响已发出的内容
                        pass

            # Persist the assistant reply + meter the call.
            conv2 = (
                sdb.query(Conversation)
                .filter(Conversation.id == conv.id, Conversation.user_id == user_id)
                .first()
            )
            if conv2 is None:  # conversation deleted mid-stream; still report done
                yield _sse({"type": "done", "message_id": None, "model": model, "usage": None})
                return
            assistant_msg = Message(
                conversation_id=conv2.id,
                user_id=user_id,
                role="assistant",
                content=full,
                model=model,
            )
            sdb.add(assistant_msg)
            sdb.commit()
            sdb.refresh(assistant_msg)

            if usage is None:
                # Provider sent no usage object: estimate from text length
                # (documented fallback; exact numbers are used when available).
                from ..openrouter import ChatUsage

                usage = ChatUsage(
                    prompt_tokens=estimate_tokens(json.dumps(context, ensure_ascii=False)),
                    completion_tokens=estimate_tokens(full),
                )
            record_usage(sdb, user_id, model, "chat", usage)

            # Rolling summary, best effort — a failure here must not lose
            # the reply that was already persisted.
            try:
                await maybe_summarise(sdb, conv2, client)
            except Exception:
                pass

            # Muse alignment: a chat turn may have changed the data the
            # ideas are derived from (todos, events). Refresh so the
            # ideas page reflects this conversation. Best effort.
            try:
                from ..ideas import refresh_ideas

                refresh_ideas(sdb, user_id)
            except Exception:
                pass

            yield _sse(
                {
                    "type": "done",
                    "message_id": assistant_msg.id,
                    "model": model,
                    "usage": {
                        "prompt_tokens": usage.prompt_tokens,
                        "completion_tokens": usage.completion_tokens,
                    },
                }
            )
        finally:
            sdb.close()

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
