"""Long-term memory retrieval, v1 (Phase 3, plan p6/p11).

Retrieval is deliberately simple and explainable: keyword overlap
(CJK 2-char grams + latin words) plus a small recency bonus. No
embeddings, no vector store in Phase 3 — the plan's data model
already has pgvector as a later option, and this module is the one
place to swap in when that lands.

Auto-save policy (Phase 3, documented here and in the README):
the agent does NOT silently write memories from chat. Memories are
created by the user (POST /memories) or by an explicit product flow
that is itself visible — Phase 2's "remember rejection" stores an
``approval_deny`` memory, which is listed by the same API and can
be deleted there. ``approval_deny`` memories are NOT fed back into
chat context (they are JSON control records, not user facts).
"""
import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .models import Memory

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    lowered = text.lower()
    toks = set(_WORD.findall(lowered))
    cjk = "".join(_CJK.findall(lowered))
    toks.update(cjk[i : i + 2] for i in range(max(0, len(cjk) - 1)))
    return toks


def _recency_bonus(created_at: datetime) -> float:
    if created_at is None:
        return 0.0
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    days = (datetime.now(timezone.utc) - created_at).total_seconds() / 86400
    return max(0.0, 1.0 - days / 30.0)


def retrieve_relevant_memories(db: Session, user_id: str, query: str, limit: int = 5) -> list[Memory]:
    """Return up to ``limit`` memories relevant to ``query``.

    Only visible preference/fact memories are candidates. Score =
    2 * token overlap + recency bonus (0..1). Memories with no token
    overlap are never returned, however recent they are.
    """
    query_tokens = _tokens(query or "")
    if not query_tokens:
        return []
    rows = (
        db.query(Memory)
        .filter(
            Memory.user_id == user_id,
            Memory.visible.is_(True),
            Memory.kind.in_(["preference", "fact"]),
        )
        .order_by(Memory.created_at.desc())
        .all()
    )
    scored: list[tuple[float, Memory]] = []
    for row in rows:
        overlap = len(query_tokens & _tokens(row.content))
        if overlap == 0:
            continue
        scored.append((2.0 * overlap + _recency_bonus(row.created_at), row))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [row for _score, row in scored[:limit]]
