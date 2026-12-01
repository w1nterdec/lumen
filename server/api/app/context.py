"""Context assembly + rolling summary (Phase 1, plan p6).

Three layers, as in the plan:
- session context: the most recent messages (bounded by
  ``chat_context_messages``);
- long-term memory: conversation.summary, the rolling summary — stored
  on the conversation and prepended as a system message;
- task working memory: not in Phase 1 (no task engine yet).

Summarisation NEVER deletes stored messages: it only reads the older
messages, asks the cheap model to condense them, and appends the result
to ``conversations.summary``. The messages stay in the DB and are still
returned by GET /conversations/{id}.
"""
from sqlalchemy.orm import Session

from .config import settings
from .models import Conversation, Message
from .openrouter import ChatUsage
from .usage import estimate_tokens, record_usage

SYSTEM_PROMPT = (
    "你是 Lumen，一位个人智能体助手。回答简洁、直接、用中文。"
    "只读信息可以直接给出；涉及新建、修改、发送、删除的动作，"
    "先说明你要做什么、改哪里，等用户确认后再执行。"
)


def build_context_messages(db: Session, conv: Conversation) -> list[dict]:
    """Assemble the model context for one conversation."""
    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conv.id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )
    recent = messages[-settings.chat_context_messages:]
    out: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if conv.summary:
        out.append(
            {"role": "system", "content": f"此前对话摘要（仅供参考，以最新消息为准）：\n{conv.summary}"}
        )
    # Phase 3: long-term memory, retrieved against the latest user
    # message (v1 keyword + recency retrieval, see app/memories.py).
    # Only visible preference/fact memories are candidates; the user
    # can see and delete every one of them via GET/DELETE /memories.
    try:
        from .memories import retrieve_relevant_memories

        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        relevant = retrieve_relevant_memories(db, conv.user_id, last_user)
        if relevant:
            lines = "\n".join(f"- {m.content}" for m in relevant)
            out.append({"role": "system", "content": f"用户长期记忆（仅供参考，以最新消息为准）：\n{lines}"})
    except Exception:
        pass  # memory retrieval must never break chat
    out.extend({"role": m.role, "content": m.content} for m in recent)
    return out


def _total_chars(db: Session, conv: Conversation) -> int:
    messages = (
        db.query(Message).filter(Message.conversation_id == conv.id).all()
    )
    return sum(len(m.content) for m in messages)


async def maybe_summarise(db: Session, conv: Conversation, client) -> bool:
    """Rolling summary. Returns True when a summary was written.

    Triggers when the stored conversation exceeds
    ``chat_context_char_threshold`` characters and there are more than
    ``chat_summary_keep_messages`` messages. The newest
    ``chat_summary_keep_messages`` messages are never summarised away
    from the context — they stay verbatim; only older ones are condensed.
    """
    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conv.id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )
    total = sum(len(m.content) for m in messages)
    keep = settings.chat_summary_keep_messages
    if total <= settings.chat_context_char_threshold or len(messages) <= keep:
        return False

    older = messages[:-keep]
    transcript = "\n".join(f"{m.role}: {m.content}" for m in older)
    prompt = [
        {
            "role": "system",
            "content": "你是对话摘要助手。用中文写一段不超过 300 字的摘要，"
            "只保留事实、决定、待办和用户偏好，不要编造，不要加评价。",
        },
        {"role": "user", "content": transcript},
    ]
    summary_text, usage = await client.chat_complete(
        settings.openrouter_exec_model, prompt
    )
    summary_text = (summary_text or "").strip()
    if not summary_text:
        return False
    if conv.summary:
        conv.summary = conv.summary.rstrip() + "\n" + summary_text
    else:
        conv.summary = summary_text
    db.add(conv)
    db.commit()
    # The summary call is metered too (kind="summary").
    if usage is None:
        usage = ChatUsage(
            prompt_tokens=estimate_tokens(transcript),
            completion_tokens=estimate_tokens(summary_text),
        )
    record_usage(db, conv.user_id, settings.openrouter_exec_model, "summary", usage)
    return True
