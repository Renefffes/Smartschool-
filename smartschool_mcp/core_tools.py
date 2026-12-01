"""Core Smartschool tools added on top of the originals in server.py (v1.2):
messages (read, send, reply, mark read, unread count), document search and
reading, week timetable, tests, homework and the exam schedule.

Write actions (send, reply, mark read) carry
``destructiveHint``/``readOnlyHint=False`` annotations so MCP clients ask the
user before running them.
"""

from __future__ import annotations

import contextlib
import html as html_lib
import os
import re
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from mcp.types import ToolAnnotations
from smartschool import (
    Attachments,
    BoxType,
    FolderItem,
    Message,
    MessageComposerForm,
    MessageHeaders,
    MessageSearchGroup,
    MessageSearchUser,
    PlannedElement,
    RecipientType,
    Smartschool,
)

from smartschool_mcp import content, files, sources
from smartschool_mcp.server import (
    _attachment_file_id,
    _document_entry,
    _document_folder,
    _find_course,
    _nav_courses,
    _planner_element_summary,
    _planner_index,
    _planner_list,
    _session,
    current_creds_dict,
    mcp,
)

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
DANGER = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)

_TZ = ZoneInfo(os.environ.get("SMARTSCHOOL_TZ", "Europe/Brussels"))
_MAX_FOLDERS = 15


def today() -> date:
    return datetime.now(_TZ).date()


def _forget(*kinds: str) -> None:
    """After a write: drop the cached reads it made stale (this account only)."""
    from smartschool_mcp.cache import invalidate_for

    with contextlib.suppress(Exception):
        invalidate_for(_session(), *kinds)


def _err(what: str, e: Exception) -> dict[str, Any]:
    return {"error": f"{what}: {e!s}"}


def _local(dt: datetime) -> datetime:
    return dt.astimezone(_TZ) if dt.tzinfo else dt.replace(tzinfo=_TZ)


# ═══════════════════════════════════════════════════════════════════════════
# Helpers: planner
# ═══════════════════════════════════════════════════════════════════════════


def _planner_items(
    session: Smartschool, start: date, end: date, types: list[str] | None = None
) -> list[dict[str, Any]]:
    """Planner elements between *start* and *end* (per-user cache, 5 min)."""
    from smartschool_mcp import cache
    from smartschool_mcp.cache import user_key

    key = (user_key(session), "planner_items", start, end, tuple(types or ()))
    return list(cache.store.get_or_set(key, lambda: _planner_items_uncached(session, start, end, types)))


def _planner_items_uncached(
    session: Smartschool, start: date, end: date, types: list[str] | None = None
) -> list[dict[str, Any]]:
    """Planner elements between *start* and *end* with readable details."""
    base_url = session.create_url("/")
    out = []
    for raw in _planner_list(session, start, end, types):
        try:
            element = PlannedElement(**raw)
        except Exception:
            continue
        _planner_index[str(element.id)] = (element.planned_element_type, element.platform_id)
        summary = _planner_element_summary(element)
        detail = content.planner_detail(raw, base_url)
        summary.update(content.content_flags(detail))
        summary["description"] = (detail.get("description") or "")[:600]
        summary["attachments"] = [
            {"id": a.get("id"), "name": a.get("name")} for a in detail.get("attachments") or []
        ]
        summary["_start"] = _local(element.period.date_time_from)
        summary["_end"] = _local(element.period.date_time_to)
        summary["whole_day"] = element.period.whole_day
        summary["deadline"] = element.period.deadline
        out.append(summary)
    out.sort(key=lambda s: s["_start"])
    return out


def _clean(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in i.items() if not k.startswith("_")} for i in items]


_LESSON_TYPES = ["planned-lessons", "planned-placeholders", "planned-lesson-cluster-moments"]
_TASK_TYPES = ["planned-assignments", "planned-to-dos"]
_FREE_TYPES = ["planned-lesson-free-days"]
_EVENT_TYPES = ["planned-school-activities", "planned-activities", "planned-meetings", "planned-generics"]


def _lessons_by_day(session: Smartschool, start: date, end: date) -> dict[str, list[dict[str, Any]]]:
    days: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in _planner_items(session, start, end, _LESSON_TYPES):
        days[item["_start"].strftime("%Y-%m-%d")].append(
            {
                "time": f"{item['_start']:%H:%M}-{item['_end']:%H:%M}",
                "course": ", ".join(item["courses"]) or None,
                "name": item["name"],
                "is_exam": item["is_exam"],
                "id": item["id"],
            }
        )
    return dict(sorted(days.items()))


# ═══════════════════════════════════════════════════════════════════════════
# Helpers: messages and people
# ═══════════════════════════════════════════════════════════════════════════


def _box(box_type: str) -> BoxType:
    return getattr(BoxType, (box_type or "INBOX").upper(), BoxType.INBOX)


def _user_dict(u: MessageSearchUser) -> dict[str, Any]:
    return {
        "type": "user",
        "name": u.value,
        "recipient": f"user:{u.user_id}:{u.ss_id}",
        "class": u.classname,
        "school": u.schoolname,
        "co_account": u.coaccountname,
        "picture": u.picture,
    }


def _group_dict(g: MessageSearchGroup) -> dict[str, Any]:
    return {
        "type": "group",
        "name": g.value,
        "recipient": f"group:{g.group_id}:{g.ss_id}",
        "description": g.description,
    }


def _resolve_recipient(form: MessageComposerForm, who: str) -> MessageSearchUser | MessageSearchGroup:
    """A recipient from 'user:<id>:<ssid>', 'group:<id>:<ssid>' or a name."""
    who = (who or "").strip()
    m = re.fullmatch(r"(user|group):(\d+):(\d+)", who)
    if m:
        kind, rid, ssid = m.group(1), int(m.group(2)), int(m.group(3))
        if kind == "user":
            return MessageSearchUser(user_id=rid, value=who, ss_id=ssid, user_lt=0)
        return MessageSearchGroup(group_id=rid, value=who, ss_id=ssid)
    want_group = who.lower().startswith("klas:") or who.lower().startswith("groep:")
    query = who.split(":", 1)[1].strip() if want_group else who
    users, groups = form.search_users(query)
    pool: list[Any] = list(groups) if want_group else list(users) or list(groups)
    exact = [p for p in pool if p.value.strip().lower() == query.lower()]
    if len(exact) == 1:
        return exact[0]
    if len(pool) == 1:
        return pool[0]
    options = [_user_dict(u) for u in users[:10]] + [_group_dict(g) for g in groups[:5]]
    raise LookupError(
        f"{'Meerdere' if pool else 'Geen'} ontvangers gevonden voor {who!r}. "
        f"Gebruik de exacte 'recipient' code: {options}"
    )


def _attach_files(form: MessageComposerForm, attachments: list[dict[str, Any]] | None) -> list[str]:
    """Upload attachments: {name, content_base64 | text | file_token}."""
    names: list[str] = []
    if not attachments:
        return names
    with tempfile.TemporaryDirectory() as tmp:
        for att in attachments:
            token = att.get("file_token")
            if token:
                data_tok = files.open_link_token(files.file_token_from(token))
                if not data_tok:
                    raise ValueError("file_token is verlopen; download het bestand opnieuw")
                name, _mime, data = sources.fetch(form.session, data_tok["src"])
                name = att.get("name") or name
            else:
                name = att.get("name") or "bijlage.txt"
                data = files.decode_upload(att.get("content_base64"), att.get("text"))
            path = Path(tmp) / Path(name).name
            path.write_bytes(data)
            form.add_attachment(path)
            names.append(path.name)
    return names


def _to_html(body: str, is_html: bool) -> str:
    if is_html:
        return body
    return "<p>" + html_lib.escape(body).replace("\n\n", "</p><p>").replace("\n", "<br>") + "</p>"


def _compose_and_send(
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    attachments: list[dict[str, Any]] | None = None,
    body_is_html: bool = False,
) -> dict[str, Any]:
    session = _session()
    form = MessageComposerForm.create(session=session)
    added: dict[str, list[str]] = {"to": [], "cc": [], "bcc": []}
    for field, people, rtype in (
        ("to", to, RecipientType.TO),
        ("cc", cc or [], RecipientType.CC),
        ("bcc", bcc or [], RecipientType.BCC),
    ):
        for who in people:
            recipient = _resolve_recipient(form, who)
            form.add_recipient(recipient, rtype)
            added[field].append(recipient.value)
    if not added["to"]:
        raise ValueError("Minstens één ontvanger nodig in 'to'")
    form.set_subject(subject)
    form.set_message_html(_to_html(body, body_is_html))
    uploaded = _attach_files(form, attachments)
    resp = form.send()
    ok = resp.status_code < 400
    _forget("headers", "message")
    return {"sent": ok, "status": resp.status_code, "recipients": added, "subject": subject, "attachments": uploaded}


# ═══════════════════════════════════════════════════════════════════════════
# MESSAGES
# ═══════════════════════════════════════════════════════════════════════════


@mcp.tool(annotations=WRITE)
def send_message(
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    attachments: list[dict[str, Any]] | None = None,
    body_is_html: bool = False,
) -> dict[str, Any]:
    """
    Send a Smartschool message. ALWAYS show the user the draft (recipients,
    subject, text) and get their OK before calling this.

    Args:
        to: Recipients. A name ("Jan Peeters"), a recipient code
            ("user:123:1" / "group:45:1"), or "klas:3B" /
            "groep:<name>" for a class or group.
        subject: Subject line.
        body: Text (plain text; newlines kept) or HTML with body_is_html.
        cc / bcc: Same formats as ``to``.
        attachments: Files: {"name": "x.pdf", "content_base64": ...} or
            {"name": "notes.txt", "text": ...} or {"file_token": <file_token or
            download_url from any download tool>}.
    """
    try:
        return _compose_and_send(to, subject, body, cc, bcc, attachments, body_is_html)
    except Exception as e:
        return _err("Bericht versturen mislukt", e)


def _full_message(session: Smartschool, message_id: int, box_type: str = "INBOX") -> Any:
    return Message(session, int(message_id), _box(box_type)).get()


@mcp.tool(annotations=READ)
def get_message(message_id: int, box_type: str = "INBOX") -> dict[str, Any]:
    """
    Read one message in full: sender, all receivers (to/cc/bcc), date, body
    as text, attachments. Opening it marks it as read.
    """
    try:
        session = _session()
        msg = _full_message(session, message_id, box_type)
        atts = [
            {"file_id": _attachment_file_id(a), "name": a.name, "mime": a.mime, "size": a.size}
            for a in Attachments(session, msg_id=int(message_id))
        ] if getattr(msg, "attachment", 0) else []
        return {
            "id": msg.id,
            "from": msg.from_,
            "to": [str(r) for r in msg.receivers or []],
            "cc": [str(r) for r in msg.ccreceivers or []],
            "bcc": [str(r) for r in msg.bccreceivers or []],
            "subject": msg.subject,
            "date": str(msg.date),
            "body_text": content.html_to_text(msg.body),
            "can_reply": getattr(msg, "can_reply", None),
            "attachments": atts,
        }
    except Exception as e:
        return _err("Bericht lezen mislukt", e)


def _quote(msg: Any) -> str:
    original = html_lib.escape(content.html_to_text(msg.body)).replace("\n", "<br>")
    return f"<br><br><hr><p>Op {msg.date} schreef {html_lib.escape(str(msg.from_))}:</p><blockquote>{original}</blockquote>"


@mcp.tool(annotations=WRITE)
def reply_to_message(
    message_id: int,
    body: str,
    reply_all: bool = False,
    include_original: bool = True,
    attachments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Reply to a message (to the sender, or everyone with reply_all).
    ALWAYS get the user's OK on the reply text first.
    """
    try:
        session = _session()
        msg = _full_message(session, message_id)
        recipients = [str(msg.from_)]
        cc: list[str] = []
        if reply_all:
            me = str(session.authenticated_user.get("name", {}).get("startingWithFirstName", "")) if isinstance(session.authenticated_user.get("name"), dict) else ""
            others = [str(r) for r in (msg.receivers or []) + (msg.ccreceivers or [])]
            cc = [o for o in others if o and o != me and o != recipients[0]]
        subject = msg.subject if str(msg.subject).lower().startswith("re:") else f"Re: {msg.subject}"
        html_body = _to_html(body, False) + (_quote(msg) if include_original else "")
        result = _compose_and_send(recipients, subject, html_body, cc, None, attachments, True)
        result["in_reply_to"] = message_id
        return result
    except Exception as e:
        return _err("Antwoorden mislukt", e)


@mcp.tool(annotations=WRITE)
def mark_messages_read(message_ids: list[int]) -> dict[str, Any]:
    """Mark one or more messages as read (by opening them)."""
    session = _session()
    done, failed = [], {}
    for mid in message_ids:
        try:
            _full_message(session, mid)
            done.append(mid)
        except Exception as e:
            failed[str(mid)] = str(e)
    _forget("headers")
    return {"marked_read": done, "failed": failed}


@mcp.tool(annotations=READ)
def get_unread_count() -> dict[str, Any]:
    """How many unread messages are in the inbox, and from whom."""
    try:
        headers = list(MessageHeaders(_session(), box_type=BoxType.INBOX))
        unread = [h for h in headers if getattr(h, "unread", False)]
        return {
            "unread": len(unread),
            "total_in_inbox": len(headers),
            "unread_messages": [
                {"id": h.id, "from": h.from_, "subject": h.subject, "date": str(h.date)} for h in unread[:30]
            ],
        }
    except Exception as e:
        return _err("Ongelezen tellen mislukt", e)


# ═══════════════════════════════════════════════════════════════════════════
# COURSES & DOCUMENTS
# ═══════════════════════════════════════════════════════════════════════════


def _walk_documents(session: Smartschool, course: Any, max_folders: int = _MAX_FOLDERS):
    """Every file in a course's Documenten (breadth-first, max *max_folders* folders)."""
    pending = [(_document_folder(session, course, None), "")]
    visited = 0
    while pending and visited < max_folders:
        folder, trail = pending.pop(0)
        visited += 1
        try:
            items = folder.items
        except Exception:
            continue
        for item in items:
            if isinstance(item, FolderItem):
                pending.append((item, f"{trail}/{item.name}".strip("/")))
            else:
                entry = _document_entry(item)
                entry["folder"] = trail or "/"
                entry["course"] = course.name
                entry["course_id"] = course.id
                yield entry


@mcp.tool(annotations=READ)
def search_documents(query: str, course: str | None = None, max_courses: int = 25) -> dict[str, Any]:
    """Zoek documenten op naam in de Documenten van alle vakken (of één vak)."""
    try:
        from smartschool_mcp import cache

        session = _session()
        user = cache.user_key(session)
        courses = [_find_course(session, course)] if course else _nav_courses(session)[:max_courses]

        def tree(c: Any) -> list[dict[str, Any]]:
            return cache.store.get_or_set((user, "doc_tree", c.id), lambda: list(_walk_documents(session, c)))

        entries: list[dict[str, Any]] = []
        failed: list[str] = []
        for c, items, err in cache.pmap(tree, courses):
            if err is not None:
                failed.append(c.name)
            else:
                entries += items or []
        q = query.lower()
        hits = [e for e in entries if q in (e.get("name") or "").lower()]
        return {"query": query, "results": hits[:60], "total": len(hits), "failed_courses": failed or None}
    except Exception as e:
        return _err("Documenten zoeken mislukt", e)


@mcp.tool(annotations=READ)
def read_course_document(course: str, doc_id: int, folder_id: int | None = None) -> files.ContentList:
    """Read a course document as text (PDF, Word, PowerPoint, Excel...), without the raw file."""
    try:
        session = _session()
        found = _find_course(session, course)
        src = {"t": "course", "cid": found.id, "doc": doc_id, "folder": folder_id}
        name, mime, data = sources.fetch(session, src)
        return files.deliver(data, name, mime, source=src, creds=current_creds_dict(), include_file=False)
    except Exception as e:
        return files.error_blocks(f"Document lezen mislukt: {e!s}")


# ═══════════════════════════════════════════════════════════════════════════
# PLANNER & AGENDA
# ═══════════════════════════════════════════════════════════════════════════


@mcp.tool(annotations=READ)
def get_week_schedule(week_offset: int = 0) -> dict[str, Any]:
    """Timetable for a whole week (Mon-Sun). 0 = this week, 1 = next week."""
    try:
        monday = today() - timedelta(days=today().weekday()) + timedelta(weeks=week_offset)
        return {"week_start": monday.isoformat(), "days": _lessons_by_day(_session(), monday, monday + timedelta(days=7))}
    except Exception as e:
        return _err("Weekrooster mislukt", e)


@mcp.tool(annotations=READ)
def get_upcoming_tests(days: int = 21) -> dict[str, Any]:
    """Tests and exams in the next N days, with the leerstof (description)."""
    try:
        items = [i for i in _planner_items(_session(), today(), today() + timedelta(days=days)) if i["is_exam"]]
        seen, out = set(), []
        for i in items:
            key = (i["_start"].date(), tuple(i["courses"]), i["name"].lower()[:20])
            if key not in seen:
                seen.add(key)
                out.append(i)
        return {"days": days, "tests": _clean(out), "total": len(out)}
    except Exception as e:
        return _err("Toetsen ophalen mislukt", e)


@mcp.tool(annotations=READ)
def get_homework(days: int = 14) -> dict[str, Any]:
    """Assignments and to-dos due in the next N days."""
    try:
        items = _planner_items(_session(), today(), today() + timedelta(days=days), _TASK_TYPES)
        return {"days": days, "homework": _clean(items), "total": len(items)}
    except Exception as e:
        return _err("Taken ophalen mislukt", e)


@mcp.tool(annotations=READ)
def get_exam_schedule(days: int = 60) -> dict[str, Any]:
    """Examenrooster: examenperiodes en alle toetsen/examens per dag (komende N dagen)."""
    try:
        session = _session()
        start, end = today(), today() + timedelta(days=days)
        items = _planner_items(session, start, end)
        periods = [
            {"name": i["name"], "from": f"{i['_start']:%Y-%m-%d}", "to": f"{i['_end']:%Y-%m-%d}"}
            for i in items
            if i.get("type") in _EVENT_TYPES and "exam" in (i.get("name") or "").lower()
        ]
        per_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
        seen: set[tuple[Any, ...]] = set()
        for i in items:
            if not i.get("is_exam"):
                continue
            key = (i["_start"].date(), tuple(i["courses"]), i["name"].lower()[:20])
            if key in seen:
                continue
            seen.add(key)
            per_day[f"{i['_start']:%Y-%m-%d}"].append(
                {
                    "time": None if i.get("whole_day") else f"{i['_start']:%H:%M}-{i['_end']:%H:%M}",
                    "course": ", ".join(i["courses"]) or None,
                    "name": i["name"],
                    "id": i["id"],
                    "description": (i.get("description") or "")[:200] or None,
                }
            )
        return {"exam_periods": periods, "per_day": dict(sorted(per_day.items())), "total_tests": len(seen)}
    except Exception as e:
        return _err("Examenrooster mislukt", e)
