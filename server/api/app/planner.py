"""Task planner — Phase 2 (plan p6).

Turns a user prompt into a real plan: a title + ordered steps, each
step an allow-listed tool action with a risk level. Two paths:

1. Model path (preferred): the strong plan model is asked for a
   JSON-only plan. Its output is validated against ACTION_TABLE —
   unknown or forbidden actions (e.g. mail.send) are rejected, never
   executed. The plan call is metered as kind="plan".
2. Rule-based path (no model key configured): deterministic plans for
   the known prototype scenario — meeting notes -> weekly report.
   This is a real planner, not a fake reply: it reads whatever notes
   actually exist on the user's drive and writes only after approval.
   For prompts it does not recognise it raises PlannerError and the
   endpoint answers 503 (configure a model key) instead of inventing
   a plan.
"""
import json
import re
from datetime import date

from sqlalchemy.orm import Session

from .config import settings
from .connectors import ACTION_TABLE, FORBIDDEN_ACTIONS, action_spec
from .models import User
from .openrouter import OpenRouterClient
from .usage import check_daily_cap, record_usage

PLANNER_SYSTEM = """You plan work for Lumen, a personal agent. Reply with JSON ONLY, no prose:
{"title": "short task title", "steps": [{"action": "...", "target": "...", "params": {...}, "summary": "..."}]}
Available actions (use ONLY these):
- drive.list_files {"prefix": "folder/"} — L0 read
- drive.read_file {"path": "Notes/x.md"} — L0 read
- drive.create_file {"path": "Reports/x.md", "content": "..."} — L1 write (needs approval)
- calendar.freebusy {"start": "ISO", "end": "ISO"} — L0 read
- calendar.create_event {"title": "...", "start_at": "ISO", "end_at": "ISO"} — L1 write
- calendar.update_event {"event_id": "...", ...} — L2 write
- todo.list {} — L0 read
- todo.create {"title": "..."} — L1 write
- todo.complete {"todo_id": "..."} — L1 write
- mail.read {"limit": 20} or {"uid": "..."} — L0 read (inbox subjects/bodies)
- mail.draft {"to": ["a@b.com"], "subject": "...", "body": "..."} — L1 write: creates a DRAFT only, never sends
- browser.fetch {"url": "https://..."} — L0 read: fetch a public page and extract its text
- notes.list {} — L0 read: list my notes
- notes.read {"note_id": "..."} — L0 read: read one note
- notes.create {"title": "...", "content": "..."} — L1 write: create a note (markdown, local store)
- notes.update {"note_id": "...", "title": "...", "content": "..."} — L2 write
- report.generate {"notes_text": "..."} — L0 internal: draft report text from notes
Rules: read-only steps first; every write step comes after the step that produces its input; never use mail.send or any action not listed — there is NO send-mail action: if the user asks to send mail, plan a mail.draft step and say in the task title that sending is up to the user; keep steps minimal (2-5)."""


class PlannerError(Exception):
    pass


def _validate_steps(raw_steps) -> list[dict]:
    if not isinstance(raw_steps, list) or not raw_steps:
        raise PlannerError("planner returned no steps")
    if len(raw_steps) > 8:
        raise PlannerError("planner returned too many steps (max 8)")
    steps = []
    for i, s in enumerate(raw_steps):
        if not isinstance(s, dict):
            raise PlannerError(f"step {i} is not an object")
        action = s.get("action", "")
        if action in FORBIDDEN_ACTIONS:
            raise PlannerError(f"action {action} is forbidden by product policy")
        if action not in ACTION_TABLE:
            raise PlannerError(f"unknown action {action}")
        connector_type, kind, risk = action_spec(action)
        params = s.get("params") or {}
        if not isinstance(params, dict):
            raise PlannerError(f"step {i} params must be an object")
        steps.append({
            "action": action,
            "connector_type": connector_type,
            "kind": kind,
            "risk": risk,
            "target": str(s.get("target") or params.get("path") or params.get("title") or action),
            "params": params,
            "summary": str(s.get("summary") or action),
        })
    return steps


def _rule_based_plan(prompt: str, db: Session | None = None, user_id: str | None = None) -> tuple[str, list[dict]] | None:
    """Deterministic plans for known scenarios, used only when no
    model key is configured. Returns None when the prompt matches no
    known scenario (caller then reports 503)."""
    p = prompt
    if ("周报" in p or "会议纪要" in p or "纪要" in p) and ("整理" in p or "生成" in p or "写" in p):
        paths = re.findall(r"(/[A-Za-z0-9_.\-/]+\.md)", p)
        target = paths[-1] if paths else f"/Reports/{date.today().isoformat()}-周报.md"
        note_paths = [x for x in paths[:-1]] if len(paths) > 1 else []
        if not note_paths and db is not None and user_id:
            # No explicit paths in the prompt: plan explicit reads of
            # the notes that REALLY exist on the user's drive, so the
            # generated report contains their content, not just names.
            from .models import File

            rows = (
                db.query(File)
                .filter(File.user_id == user_id, File.deleted_at.is_(None))
                .order_by(File.created_at.asc())
                .all()
            )
            note_paths = ["/" + r.name for r in rows if r.name.startswith("Notes/") and r.name.endswith(".md")]
        steps = []
        if note_paths:
            for np_ in note_paths:
                steps.append({"action": "drive.read_file", "connector_type": "drive", "kind": "read", "risk": "L0",
                              "target": np_, "params": {"path": np_}, "summary": f"读取会议纪要 {np_}"})
        else:
            steps.append({"action": "drive.list_files", "connector_type": "drive", "kind": "read", "risk": "L0",
                          "target": "Notes/", "params": {"prefix": "Notes"}, "summary": "列出会议纪要文件"})
        steps.append({"action": "report.generate", "connector_type": "drive", "kind": "read", "risk": "L0",
                      "target": "周报草稿", "params": {}, "summary": "根据纪要生成周报草稿"})
        steps.append({"action": "drive.create_file", "connector_type": "drive", "kind": "write", "risk": "L1",
                      "target": target, "params": {"path": target}, "summary": f"写入周报到 {target}"})
        return ("整理会议纪要为周报", steps)
    if "待办" in p and ("汇总" in p or "列" in p or "整理" in p):
        return ("汇总待办", [
            {"action": "todo.list", "connector_type": "todo", "kind": "read", "risk": "L0",
             "target": "待办列表", "params": {}, "summary": "读取全部待办"},
        ])
    if "日历" in p and ("空" in p or "空闲" in p):
        return ("查询日历空闲", [
            {"action": "calendar.freebusy", "connector_type": "calendar", "kind": "read", "risk": "L0",
             "target": "日历空闲", "params": {"start": date.today().isoformat() + "T00:00:00+00:00",
                                              "end": date.today().isoformat() + "T23:59:59+00:00"},
             "summary": "查询今日日历空闲"},
        ])
    url_match = re.search(r"https?://[^\s\"'<>]+", p)
    if url_match and any(w in p for w in ("抓取", "提取", "打开", "读一下", "读读", "看看这个")):
        url = url_match.group(0)
        return ("抓取网页正文", [
            {"action": "browser.fetch", "connector_type": "browser", "kind": "read", "risk": "L0",
             "target": url, "params": {"url": url}, "summary": f"抓取网页正文 {url}"},
        ])
    # Phase 4 rule-based scenario: "记笔记：标题 / 内容" (no model key).
    note_match = re.search(r"(?:记笔记|新建笔记|写个笔记)[：:]\s*(.+)", p, re.DOTALL)
    if note_match:
        body = note_match.group(1).strip()
        title, _, content = body.partition("\n")
        title = title.strip() or "未命名笔记"
        return ("记笔记", [
            {"action": "notes.create", "connector_type": "notes", "kind": "write", "risk": "L1",
             "target": title, "params": {"title": title, "content": content.strip()},
             "summary": f"新建笔记 {title}"},
        ])
    return None


async def plan_task(
    db: Session, user: User, prompt: str, client: OpenRouterClient | None
) -> tuple[str, list[dict]]:
    """Return (title, validated steps). Raises PlannerError on failure."""
    if client is None:
        plan = _rule_based_plan(prompt, db, user.id)
        if plan is None:
            raise PlannerError(
                "no model configured: set OPENROUTER_API_KEY to plan arbitrary tasks "
                "(only the notes->weekly-report, todo-summary, calendar-freebusy "
                "and page-fetch scenarios have a built-in rule-based plan)"
            )
        return plan
    # Model path: the cap is checked before any model spend, so a
    # task can never push usage past the daily limit. UsageCapExceeded
    # propagates (callers map it to 429); it is not a PlannerError.
    check_daily_cap(db, user.id)
    text, usage = await client.chat_complete(
        settings.openrouter_plan_model,
        [{"role": "system", "content": PLANNER_SYSTEM}, {"role": "user", "content": prompt}],
    )
    if usage is not None:
        record_usage(db, user.id, settings.openrouter_plan_model, "plan", usage)
    try:
        data = json.loads(text.strip().removeprefix("```json").removesuffix("```").strip())
    except (json.JSONDecodeError, AttributeError) as exc:
        raise PlannerError(f"planner returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PlannerError(f"planner returned a non-object plan: {type(data).__name__}")
    title = str(data.get("title") or prompt[:40])
    return title, _validate_steps(data.get("steps"))
