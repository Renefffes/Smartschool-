"""Extra Smartschool tools (v1.0): messaging, people, grades, planner,
My Documents, Intradesk and more.

Write actions (send, reply, delete, move, upload, ...) carry
``destructiveHint``/``readOnlyHint=False`` annotations so MCP clients ask the
user before running them.
"""

from __future__ import annotations

import contextlib
import html as html_lib
import os
import re
import statistics
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from mcp.types import ToolAnnotations
from smartschool import (
    AdjustMessageLabel,
    Attachments,
    BoxType,
    Courses,
    FolderItem,
    InternetShortcut,
    Intradesk,
    IntradeskFile,
    IntradeskFolder,
    MarkMessageUnread,
    Message,
    MessageComposerForm,
    MessageHeaders,
    MessageLabel,
    MessageMoveToArchive,
    MessageMoveToTrash,
    MessageSearchGroup,
    MessageSearchUser,
    MyDocs,
    MyDocsFile,
    MyDocsFolder,
    Periods,
    PlannedElement,
    RecipientType,
    Reports,
    Results,
    Smartschool,
    SmartschoolHours,
    SmartschoolMomentInfos,
    StudentAbsences,
    TopNavCourses,
)

from smartschool_mcp import content, files, sources
from smartschool_mcp.server import (
    _attachment_file_id,
    _course_list,
    _document_entry,
    _document_folder,
    _find_course,
    _lpaths_page,
    _planner_element_summary,
    _planner_index,
    _planner_list,
    _safe_format_date,
    _session,
    current_creds_dict,
    mcp,
)

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
DANGER = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)

_TZ = ZoneInfo(os.environ.get("SMARTSCHOOL_TZ", "Europe/Brussels"))
_MAX_FOLDERS = 40


def today() -> date:
    return datetime.now(_TZ).date()


def now() -> datetime:
    return datetime.now(_TZ)


def _forget(*kinds: str) -> None:
    """After a write: drop the cached reads it made stale (this account only)."""
    from smartschool_mcp.more_tools.data import invalidate_for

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
    from smartschool_mcp.more_tools.data import user_key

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


def _class_name(session: Smartschool) -> str | None:
    with contextlib.suppress(Exception):
        for period in Periods(session):
            if period.is_active and period.class_:
                return period.class_.name
    with contextlib.suppress(Exception):
        for course in Courses(session):
            if getattr(course, "class_", None):
                return course.class_.name
    return None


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
        to: Recipients. A name ("Jan Peeters"), a 'recipient' code from
            search_people ("user:123:1" / "group:45:1"), or "klas:3B" /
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


@mcp.tool(annotations=WRITE)
def send_message_to_class(
    class_or_group: str, subject: str, body: str, attachments: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """
    Send one message to a whole class or group (e.g. "3B", "Leerlingenraad").
    Only works when your school lets your account message that group.
    ALWAYS get the user's OK on the text first.
    """
    try:
        return _compose_and_send([f"groep:{class_or_group}"], subject, body, attachments=attachments)
    except Exception as e:
        return _err("Bericht naar groep mislukt", e)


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
def reply_all_to_message(message_id: int, body: str) -> dict[str, Any]:
    """Reply to the sender and all other receivers. Get the user's OK first."""
    return reply_to_message(message_id, body, reply_all=True)


@mcp.tool(annotations=WRITE)
def forward_message(
    message_id: int, to: list[str], body: str = "", include_attachments: bool = True
) -> dict[str, Any]:
    """Forward a message (with its attachments) to others. Get the user's OK first."""
    try:
        session = _session()
        msg = _full_message(session, message_id)
        atts = []
        if include_attachments and getattr(msg, "attachment", 0):
            for a in Attachments(session, msg_id=int(message_id)):
                link = files.make_link({"t": "msg", "file": _attachment_file_id(a), "name": a.name}, current_creds_dict(), a.name)
                if link:
                    atts.append({"file_token": link, "name": a.name})
        subject = msg.subject if str(msg.subject).lower().startswith("fw") else f"Fwd: {msg.subject}"
        html_body = _to_html(body, False) + _quote(msg)
        return _compose_and_send(to, subject, html_body, attachments=atts, body_is_html=True)
    except Exception as e:
        return _err("Doorsturen mislukt", e)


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


@mcp.tool(annotations=WRITE)
def mark_message_unread(message_id: int) -> dict[str, Any]:
    """Mark a message as unread again."""
    try:
        MarkMessageUnread(_session(), int(message_id)).get()
        _forget("headers")
        return {"ok": True, "message_id": message_id}
    except Exception as e:
        return _err("Ongelezen markeren mislukt", e)


@mcp.tool(annotations=WRITE)
def set_message_flag(message_id: int, color: str = "red") -> dict[str, Any]:
    """Flag a message: color = none, green, yellow, red or blue."""
    try:
        label = {
            "none": MessageLabel.NO_FLAG, "green": MessageLabel.GREEN_FLAG, "groen": MessageLabel.GREEN_FLAG,
            "yellow": MessageLabel.YELLOW_FLAG, "geel": MessageLabel.YELLOW_FLAG, "red": MessageLabel.RED_FLAG,
            "rood": MessageLabel.RED_FLAG, "blue": MessageLabel.BLUE_FLAG, "blauw": MessageLabel.BLUE_FLAG,
        }[color.lower()]
        AdjustMessageLabel(_session(), int(message_id), label=label).get()
        _forget("headers")
        return {"ok": True, "message_id": message_id, "flag": label.name}
    except Exception as e:
        return _err("Vlag zetten mislukt", e)


@mcp.tool(annotations=WRITE)
def archive_messages(message_ids: list[int]) -> dict[str, Any]:
    """Move messages to the archive."""
    try:
        results = list(MessageMoveToArchive(_session(), [int(m) for m in message_ids]))
        _forget("headers")
        return {"archived": [r.id for r in results if r.new], "not_archived": [r.id for r in results if not r.new]}
    except Exception as e:
        return _err("Archiveren mislukt", e)


@mcp.tool(annotations=DANGER)
def delete_message(message_id: int) -> dict[str, Any]:
    """Move a message to the trash (Prullenbak). Ask the user first."""
    try:
        status = MessageMoveToTrash(_session(), int(message_id)).get()
        _forget("headers")
        return {"ok": bool(getattr(status, "is_deleted", True)), "message_id": message_id}
    except Exception as e:
        return _err("Verwijderen mislukt", e)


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


@mcp.tool(annotations=READ)
def search_all_messages(query: str, search_body: bool = False, limit: int = 25) -> dict[str, Any]:
    """
    Search inbox, sent, drafts and trash at once (subject and sender; with
    search_body also the message text, slower).
    """
    try:
        session = _session()
        q = query.lower()
        hits = []
        for box in ("INBOX", "SENT", "DRAFT", "TRASH"):
            with contextlib.suppress(Exception):
                for h in MessageHeaders(session, box_type=_box(box)):
                    hay = f"{h.subject} {h.from_}".lower()
                    found = q in hay
                    if not found and search_body:
                        with contextlib.suppress(Exception):
                            found = q in (Message(session, h.id, _box(box)).get().body or "").lower()
                    if found:
                        hits.append({"box": box, "id": h.id, "from": h.from_, "subject": h.subject, "date": str(h.date)})
                    if len(hits) >= limit:
                        break
            if len(hits) >= limit:
                break
        return {"query": query, "results": hits, "total": len(hits)}
    except Exception as e:
        return _err("Zoeken mislukt", e)


@mcp.tool(annotations=READ)
def get_inbox_summary(days: int = 14) -> dict[str, Any]:
    """Inbox overview of the last N days: count per sender, unread, attachments."""
    try:
        cutoff = now() - timedelta(days=days)
        headers = []
        for h in MessageHeaders(_session(), box_type=BoxType.INBOX):
            d = h.date if isinstance(h.date, datetime) else None
            if d is None or _local(d) >= cutoff:
                headers.append(h)
        per_sender = Counter(str(h.from_) for h in headers)
        return {
            "days": days,
            "messages": len(headers),
            "unread": sum(1 for h in headers if h.unread),
            "with_attachments": sum(1 for h in headers if h.attachment),
            "top_senders": per_sender.most_common(10),
            "latest": [{"id": h.id, "from": h.from_, "subject": h.subject, "unread": h.unread} for h in headers[:10]],
        }
    except Exception as e:
        return _err("Inbox-overzicht mislukt", e)


@mcp.tool(annotations=READ)
def read_all_message_attachments(message_id: int) -> files.ContentList:
    """Download every attachment of a message at once and give them to the AI (text, images, files)."""
    try:
        session = _session()
        blocks: files.ContentList = []
        for a in Attachments(session, msg_id=int(message_id)):
            src = {"t": "msg", "file": _attachment_file_id(a), "name": a.name, "mime": a.mime}
            name, mime, data = sources.fetch(session, src)
            blocks += files.deliver(data, name, mime, source=src, creds=current_creds_dict())
        return blocks or files.error_blocks("Dit bericht heeft geen bijlagen")
    except Exception as e:
        return files.error_blocks(f"Bijlagen lezen mislukt: {e!s}")


# ═══════════════════════════════════════════════════════════════════════════
# PEOPLE
# ═══════════════════════════════════════════════════════════════════════════


def _people(query: str) -> tuple[list[Any], list[Any]]:
    """Address-book search, cached per user for 30 minutes."""
    from smartschool_mcp.more_tools import data

    return data.people(data.Ctx(), query)


@mcp.tool(annotations=READ)
def search_people(query: str, include_groups: bool = True) -> dict[str, Any]:
    """
    Search Smartschool users (pupils, teachers, staff) and groups by name.
    Each hit has a 'recipient' code to use with send_message.
    """
    try:
        users, groups = _people(query)
        return {
            "query": query,
            "people": [_user_dict(u) for u in users],
            "groups": [_group_dict(g) for g in groups] if include_groups else [],
        }
    except Exception as e:
        return _err("Personen zoeken mislukt", e)


@mcp.tool(annotations=READ)
def search_groups(query: str) -> dict[str, Any]:
    """Search classes and groups you can message (e.g. "3B", "leerkrachten")."""
    try:
        _users, groups = _people(query)
        return {"query": query, "groups": [_group_dict(g) for g in groups]}
    except Exception as e:
        return _err("Groepen zoeken mislukt", e)


@mcp.tool(annotations=READ)
def get_classmates(class_name: str | None = None) -> dict[str, Any]:
    """
    List the pupils of your class (or of ``class_name``), found through the
    Smartschool address book. Takes a few seconds (several searches).
    """
    try:
        session = _session()
        klas = class_name or _class_name(session)
        if not klas:
            return {"error": "Kon je klas niet bepalen; geef class_name mee (bv. '3B')"}
        cache = session.__dict__.setdefault("_mcp_classmates", {})
        if klas in cache:
            return cache[klas]
        form = MessageComposerForm.create(session=session)
        found: dict[str, dict[str, Any]] = {}
        queries = [klas, *"aeiou", *"bdhjklmnrst"]
        for q in queries:
            with contextlib.suppress(Exception):
                users, _ = form.search_users(q)
                for u in users:
                    if (u.classname or "").strip().lower() == klas.strip().lower() and not u.coaccountname:
                        found[f"{u.user_id}:{u.ss_id}"] = _user_dict(u)
        result = {
            "class": klas,
            "classmates": sorted(found.values(), key=lambda x: x["name"]),
            "total": len(found),
            "note": "Gevonden via het adresboek; leerlingen die je school verbergt staan er niet bij.",
        }
        cache[klas] = result
        return result
    except Exception as e:
        return _err("Medeleerlingen ophalen mislukt", e)


@mcp.tool(annotations=READ)
def get_my_profile() -> dict[str, Any]:
    """Who is logged in: name, user id, school, class and role."""
    try:
        session = _session()
        user = dict(session.authenticated_user)
        user.pop("picture", None)
        return {
            "school": session.create_url("/"),
            "class": _class_name(session),
            "user": {k: v for k, v in user.items() if not isinstance(v, (bytes,))},
        }
    except Exception as e:
        return _err("Profiel ophalen mislukt", e)


@mcp.tool(annotations=READ)
def get_my_teachers() -> dict[str, Any]:
    """All your teachers with the courses they teach you."""
    try:
        teachers: dict[str, set[str]] = defaultdict(set)
        for course in Courses(_session()):
            for t in course.teachers or []:
                teachers[t.name.starting_with_first_name].add(course.name)
        return {
            "teachers": [{"name": n, "courses": sorted(c)} for n, c in sorted(teachers.items())],
            "total": len(teachers),
        }
    except Exception as e:
        return _err("Leerkrachten ophalen mislukt", e)


@mcp.tool(annotations=READ)
def find_teacher(course: str) -> dict[str, Any]:
    """Who teaches a course (partial name, e.g. "wisk")."""
    try:
        hits = [
            {"course": c.name, "teachers": [t.name.starting_with_first_name for t in c.teachers or []]}
            for c in Courses(_session())
            if course.lower() in c.name.lower()
        ]
        return {"query": course, "results": hits}
    except Exception as e:
        return _err("Leerkracht zoeken mislukt", e)


# ═══════════════════════════════════════════════════════════════════════════
# COURSES & DOCUMENTS
# ═══════════════════════════════════════════════════════════════════════════


def _walk_documents(session: Smartschool, course: Any, max_folders: int = _MAX_FOLDERS):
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
def get_course_overview(course: str) -> dict[str, Any]:
    """
    Everything about one course: teacher, top-level documents, leerpaden,
    and what is planned for it in the next 14 days.
    """
    try:
        session = _session()
        found = _find_course(session, course)
        top = [_document_entry(i) for i in _document_folder(session, found, None).items]
        planned = [
            i for i in _planner_items(session, today(), today() + timedelta(days=14))
            if any(found.name.lower() in c.lower() or c.lower() in found.name.lower() for c in i["courses"])
        ]
        lp = None
        with contextlib.suppress(Exception):
            page = _lpaths_page(session, f"/Lpaths/Index/Index/courseID/{found.id}/ssID/{found.platform_id}")
            lp = len(content.parse_lpath_folder(page)) if page else 0
        return {
            "course": {"id": found.id, "name": found.name, "teacher": found.teacher},
            "documents_top_folder": top,
            "learning_path_entries": lp,
            "planned_next_14_days": _clean(planned),
        }
    except Exception as e:
        return _err("Vakoverzicht mislukt", e)


@mcp.tool(annotations=READ)
def search_documents(query: str, course: str | None = None, max_courses: int = 25) -> dict[str, Any]:
    """Search document names in the Documenten of all courses (or one)."""
    try:
        from smartschool_mcp.more_tools import data

        entries, _failed = data.all_docs(data.Ctx(), course, max_courses)
        q = query.lower()
        hits = [e for e in entries if q in (e.get("name") or "").lower()]
        return {"query": query, "results": hits[:100], "total": len(hits)}
    except Exception as e:
        return _err("Documenten zoeken mislukt", e)


@mcp.tool(annotations=READ)
def get_recent_documents(days: int = 14, course: str | None = None, max_courses: int = 25) -> dict[str, Any]:
    """Documents added or changed in the last N days, newest first."""
    try:
        from smartschool_mcp.more_tools import data

        entries, _failed = data.all_docs(data.Ctx(), course, max_courses)
        cutoff = (today() - timedelta(days=days)).isoformat()
        hits = [e for e in entries if e.get("kind") == "file" and str(e.get("modified") or "")[:10] >= cutoff]
        hits.sort(key=lambda e: str(e.get("modified")), reverse=True)
        return {"days": days, "documents": hits[:60], "total": len(hits)}
    except Exception as e:
        return _err("Recente documenten mislukt", e)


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


@mcp.tool(annotations=READ)
def read_course_folder(course: str, folder_id: int | None = None, max_files: int = 8) -> files.ContentList:
    """Read every file in one Documenten folder at once (text only, max_files)."""
    try:
        session = _session()
        found = _find_course(session, course)
        blocks: files.ContentList = []
        count = 0
        for item in _document_folder(session, found, folder_id).items:
            if isinstance(item, (FolderItem, InternetShortcut)) or count >= max_files:
                continue
            count += 1
            src = {"t": "course", "cid": found.id, "doc": item.id, "folder": folder_id}
            with contextlib.suppress(Exception):
                blocks += files.deliver(item.download(), item.filename, item.mime_type, source=src, creds=current_creds_dict(), include_file=False)
        return blocks or files.error_blocks("Geen bestanden in deze map")
    except Exception as e:
        return files.error_blocks(f"Map lezen mislukt: {e!s}")


@mcp.tool(annotations=READ)
def get_learning_path_progress(max_courses: int = 20) -> dict[str, Any]:
    """Progress (%) of every leerpad in all your courses."""
    try:
        session = _session()
        out = []
        for c in list(TopNavCourses(session))[:max_courses]:
            with contextlib.suppress(Exception):
                page = _lpaths_page(session, f"/Lpaths/Index/Index/courseID/{c.id}/ssID/{c.platform_id}")
                if not page:
                    continue
                for entry in content.parse_lpath_folder(page):
                    if entry["kind"] != "learning_path":
                        continue
                    view = _lpaths_page(session, f"/Lpaths/Viewlpath/Index/courseID/{c.id}/lpathID/{entry['id']}")
                    progress = content.parse_lpath_view(view).get("progress_percent") if view else None
                    out.append({"course": c.name, "learning_path": entry["name"], "id": entry["id"], "progress_percent": progress})
        return {"learning_paths": out, "total": len(out)}
    except Exception as e:
        return _err("Leerpad-voortgang mislukt", e)


# ═══════════════════════════════════════════════════════════════════════════
# RESULTS / GRADES
# ═══════════════════════════════════════════════════════════════════════════


def _result_rows(session: Smartschool) -> list[dict[str, Any]]:
    """Result rows (per-user cache, 5 min); each call gets its own row copies."""
    from smartschool_mcp import cache
    from smartschool_mcp.more_tools.data import user_key

    rows = cache.store.get_or_set((user_key(session), "results"), lambda: _result_rows_uncached(session))
    return [dict(r) for r in rows]


def _result_rows_uncached(session: Smartschool) -> list[dict[str, Any]]:
    rows = []
    for r in Results(session):
        g = r.graphic
        achieved = getattr(g, "achieved_points", None) if getattr(g, "type", "") == "percentage" else None
        total = getattr(g, "total_points", None) if achieved is not None else None
        pct = round(achieved / total * 100, 1) if achieved is not None and total else None
        rows.append(
            {
                "id": r.identifier,
                "course": r.courses[0].name if r.courses else "Onbekend",
                "name": r.name,
                "period": r.period.name if r.period else None,
                "date": _safe_format_date(r.date),
                "published": _safe_format_date(r.availability_date),
                "achieved": achieved,
                "total": total,
                "percent": pct,
                "score": getattr(g, "description", None),
                "counts": r.does_count,
                "_obj": r,
            }
        )
    return rows


def _avg(rows: list[dict[str, Any]]) -> float | None:
    """Weighted by points: sum(achieved) / sum(total)."""
    usable = [r for r in rows if r["percent"] is not None and r["counts"] is not False and r["total"]]
    total = sum(r["total"] for r in usable)
    return round(sum(r["achieved"] for r in usable) / total * 100, 1) if total else None


def _strip(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in r.items() if k != "_obj"} for r in rows]


@mcp.tool(annotations=READ)
def get_course_averages(period: str | None = None) -> dict[str, Any]:
    """Average % per course (weighted by points), optionally for one period."""
    try:
        rows = _result_rows(_session())
        if period:
            rows = [r for r in rows if period.lower() in (r["period"] or "").lower()]
        by_course: dict[str, list] = defaultdict(list)
        for r in rows:
            by_course[r["course"]].append(r)
        averages = sorted(
            ({"course": c, "average_percent": _avg(rs), "results": len(rs)} for c, rs in by_course.items()),
            key=lambda x: (x["average_percent"] is None, -(x["average_percent"] or 0)),
        )
        return {"period": period, "overall_percent": _avg(rows), "courses": averages}
    except Exception as e:
        return _err("Gemiddelden mislukt", e)


@mcp.tool(annotations=READ)
def get_grade_statistics() -> dict[str, Any]:
    """Overall stats: average, median, best/worst results, trend of the last 10 vs before."""
    try:
        rows = [r for r in _result_rows(_session()) if r["percent"] is not None]
        if not rows:
            return {"message": "Nog geen punten"}
        rows.sort(key=lambda r: r["date"] or "")
        pcts = [r["percent"] for r in rows]
        recent, older = rows[-10:], rows[:-10]
        return {
            "count": len(rows),
            "average_percent": _avg(rows),
            "median_percent": statistics.median(pcts),
            "best": _strip(sorted(rows, key=lambda r: -r["percent"])[:3]),
            "worst": _strip(sorted(rows, key=lambda r: r["percent"])[:3]),
            "recent_average": _avg(recent),
            "earlier_average": _avg(older) if older else None,
            "trend": None if not older else ("stijgend" if (_avg(recent) or 0) > (_avg(older) or 0) else "dalend"),
        }
    except Exception as e:
        return _err("Statistieken mislukt", e)


@mcp.tool(annotations=READ)
def get_results_by_period() -> dict[str, Any]:
    """Results grouped per period (trimester/semester) with the average of each."""
    try:
        rows = _result_rows(_session())
        groups: dict[str, list] = defaultdict(list)
        for r in rows:
            groups[r["period"] or "Zonder periode"].append(r)
        return {"periods": [{"period": p, "average_percent": _avg(rs), "results": _strip(rs)} for p, rs in groups.items()]}
    except Exception as e:
        return _err("Punten per periode mislukt", e)


@mcp.tool(annotations=READ)
def get_new_results(days: int = 7) -> dict[str, Any]:
    """Results published in the last N days, with the teacher's feedback."""
    try:
        cutoff = (today() - timedelta(days=days)).isoformat()
        rows = [r for r in _result_rows(_session()) if (r["published"] or r["date"] or "") >= cutoff]
        for r in rows:
            r["feedback"] = r["_obj"].feedback[0].text if r["_obj"].feedback else ""
        return {"days": days, "results": _strip(rows), "total": len(rows)}
    except Exception as e:
        return _err("Nieuwe punten mislukt", e)


@mcp.tool(annotations=READ)
def get_result_details(result_id: str) -> dict[str, Any]:
    """One result in full: score, class average/median, feedback, goals, teacher."""
    try:
        for r in _result_rows(_session()):
            if str(r["id"]) == str(result_id):
                obj = r["_obj"]
                d = obj.details
                out = _strip([r])[0]
                out["feedback"] = [f.text for f in obj.feedback or []]
                out["teachers"] = [t.name.starting_with_first_name for t in d.teachers or []]
                out["class_stats"] = [str(getattr(getattr(c, "graphic", None), "description", c)) for c in d.central_tendencies or []]
                out["goals"] = [
                    {"goal": str(getattr(g.goal, "name", g.goal)), "score": getattr(g.graphic, "description", None)}
                    for g in d.project_goals or []
                ]
                return out
        return {"error": f"Resultaat {result_id} niet gevonden"}
    except Exception as e:
        return _err("Resultaatdetails mislukt", e)


@mcp.tool(annotations=READ)
def calculate_needed_score(course: str, target_percent: float, next_test_max_points: float) -> dict[str, Any]:
    """
    What score you need on the next test of a course to reach a target
    average (points-weighted, like most Smartschool averages).
    """
    try:
        rows = [r for r in _result_rows(_session()) if course.lower() in r["course"].lower() and r["percent"] is not None and r["counts"] is not False]
        achieved = sum(r["achieved"] for r in rows)
        total = sum(r["total"] for r in rows)
        needed = target_percent / 100 * (total + next_test_max_points) - achieved
        return {
            "course": course,
            "current_percent": round(achieved / total * 100, 1) if total else None,
            "target_percent": target_percent,
            "needed_points": round(max(needed, 0), 2),
            "out_of": next_test_max_points,
            "possible": needed <= next_test_max_points,
            "note": "Schatting: je school kan gewichten per toets of periode gebruiken.",
        }
    except Exception as e:
        return _err("Berekening mislukt", e)


@mcp.tool(annotations=READ)
def get_failing_results(threshold_percent: float = 50) -> dict[str, Any]:
    """Results below a threshold (default 50%)."""
    try:
        rows = [r for r in _result_rows(_session()) if r["percent"] is not None and r["percent"] < threshold_percent]
        return {"threshold": threshold_percent, "results": _strip(rows), "total": len(rows)}
    except Exception as e:
        return _err("Onvoldoendes ophalen mislukt", e)


@mcp.tool(annotations=READ)
def compare_with_class_average(limit: int = 10) -> dict[str, Any]:
    """Your last results next to the class average/median."""
    try:
        out = []
        for r in _result_rows(_session())[:limit]:
            stats = []
            with contextlib.suppress(Exception):
                for c in r["_obj"].details.central_tendencies or []:
                    stats.append(str(getattr(getattr(c, "graphic", None), "description", c)))
            row = _strip([r])[0]
            row["class_average_and_median"] = stats
            out.append(row)
        return {"results": out}
    except Exception as e:
        return _err("Vergelijking mislukt", e)


@mcp.tool(annotations=READ)
def download_report(report_id: str) -> files.ContentList:
    """Download a report card (rapport) and give it to the AI as text + file."""
    try:
        session = _session()
        src = {"t": "report", "id": report_id}
        name, mime, data = sources.fetch(session, src)
        return files.deliver(data, name, mime, source=src, creds=current_creds_dict())
    except Exception as e:
        return files.error_blocks(f"Rapport downloaden mislukt: {e!s}")


@mcp.tool(annotations=READ)
def list_reports_with_ids() -> dict[str, Any]:
    """Report cards with their id (for download_report)."""
    try:
        return {"reports": [{"id": r.id, "name": r.name, "date": _safe_format_date(r.date), "class": r.class_.name if r.class_ else None} for r in Reports(_session())]}
    except Exception as e:
        return _err("Rapporten ophalen mislukt", e)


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
def get_schedule_range(from_date: str, to_date: str) -> dict[str, Any]:
    """Timetable between two dates (YYYY-MM-DD), max 31 days."""
    try:
        start, end = date.fromisoformat(from_date), date.fromisoformat(to_date)
        end = min(end, start + timedelta(days=31))
        return {"from": start.isoformat(), "to": end.isoformat(), "days": _lessons_by_day(_session(), start, end + timedelta(days=1))}
    except Exception as e:
        return _err("Rooster ophalen mislukt", e)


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
def get_free_days(days: int = 120) -> dict[str, Any]:
    """Days off / holidays (lesvrije dagen) in the next N days."""
    try:
        items = _planner_items(_session(), today(), today() + timedelta(days=days), _FREE_TYPES)
        return {"free_days": [{"name": i["name"], "from": i["from"], "to": i["to"]} for i in items]}
    except Exception as e:
        return _err("Vrije dagen mislukt", e)


@mcp.tool(annotations=READ)
def get_school_events(days: int = 30) -> dict[str, Any]:
    """School activities, meetings and events (oudercontact, uitstappen...) in the next N days."""
    try:
        items = _planner_items(_session(), today(), today() + timedelta(days=days), _EVENT_TYPES)
        return {"events": _clean(items), "total": len(items)}
    except Exception as e:
        return _err("Activiteiten mislukt", e)


@mcp.tool(annotations=READ)
def get_next_lesson() -> dict[str, Any]:
    """The lesson happening now and the next one."""
    try:
        t = now()
        items = _planner_items(_session(), today(), today() + timedelta(days=7), _LESSON_TYPES)
        current = next((i for i in items if i["_start"] <= t < i["_end"]), None)
        upcoming = next((i for i in items if i["_start"] > t), None)
        return {"now": t.strftime("%Y-%m-%d %H:%M"), "current_lesson": _clean([current])[0] if current else None, "next_lesson": _clean([upcoming])[0] if upcoming else None}
    except Exception as e:
        return _err("Volgende les mislukt", e)


@mcp.tool(annotations=READ)
def get_lesson_details(moment_id: str) -> dict[str, Any]:
    """Agenda details of a lesson (moment_id from get_schedule): subject, materials to bring, tasks."""
    try:
        infos = list(SmartschoolMomentInfos(_session(), moment_id))
        return {
            "moment_id": moment_id,
            "details": [
                {"class": i.class_name, "subject": content.html_to_text(i.subject), "materials": content.html_to_text(i.materials), "assignments": [str(a) for a in i.assignments]}
                for i in infos
            ],
        }
    except Exception as e:
        return _err("Lesdetails mislukt", e)


@mcp.tool(annotations=READ)
def get_lesson_hours() -> dict[str, Any]:
    """The school's lesson hours (lesuur 1: 08:25-09:15, ...)."""
    try:
        return {"hours": [{"title": h.title, "start": h.start, "end": h.end} for h in SmartschoolHours(_session())]}
    except Exception as e:
        return _err("Lesuren mislukt", e)


@mcp.tool(annotations=READ)
def search_planner(query: str, days_back: int = 30, days_ahead: int = 90) -> dict[str, Any]:
    """Search the planner (names and descriptions) in a date window."""
    try:
        q = query.lower()
        items = _planner_items(_session(), today() - timedelta(days=days_back), today() + timedelta(days=days_ahead))
        hits = [i for i in items if q in i["name"].lower() or q in (i.get("description") or "").lower() or any(q in c.lower() for c in i["courses"])]
        return {"query": query, "results": _clean(hits), "total": len(hits)}
    except Exception as e:
        return _err("Zoeken in planner mislukt", e)


@mcp.tool(annotations=READ)
def get_today_overview() -> dict[str, Any]:
    """One call for the day: today's lessons, tests and tasks this week, unread messages, new grades."""
    session = _session()
    out: dict[str, Any] = {"date": today().isoformat()}
    with contextlib.suppress(Exception):
        out["lessons_today"] = _lessons_by_day(session, today(), today() + timedelta(days=1)).get(today().isoformat(), [])
    with contextlib.suppress(Exception):
        week = _planner_items(session, today(), today() + timedelta(days=7))
        out["tests_7_days"] = _clean([i for i in week if i["is_exam"]])
        out["tasks_7_days"] = _clean([i for i in week if i["type"] in _TASK_TYPES])
    with contextlib.suppress(Exception):
        out["unread_messages"] = get_unread_count()["unread_messages"][:10]
    with contextlib.suppress(Exception):
        out["new_results_3_days"] = get_new_results(3)["results"]
    return out


@mcp.tool(annotations=READ)
def get_deadline_radar(days: int = 14) -> dict[str, Any]:
    """All deadlines and tests for the next N days, grouped per day with urgency."""
    try:
        items = [i for i in _planner_items(_session(), today(), today() + timedelta(days=days)) if i["is_exam"] or i["type"] in _TASK_TYPES]
        per_day: dict[str, list] = defaultdict(list)
        for i in items:
            left = (i["_start"].date() - today()).days
            entry = _clean([i])[0]
            entry["days_left"] = left
            entry["urgency"] = "vandaag" if left <= 0 else "morgen" if left == 1 else "deze week" if left <= 6 else "later"
            per_day[i["_start"].strftime("%Y-%m-%d")].append(entry)
        return {"days": days, "radar": dict(sorted(per_day.items())), "total": len(items)}
    except Exception as e:
        return _err("Deadline-radar mislukt", e)


@mcp.tool(annotations=READ)
def make_study_plan(days: int = 14, minutes_per_day: int = 60, sessions_per_test: int = 3) -> dict[str, Any]:
    """
    Make a day-by-day study plan for the tests in the next N days: each test
    gets study sessions spread over the days before it.
    """
    try:
        tests = get_upcoming_tests(days).get("tests", [])
        plan: dict[str, list[str]] = defaultdict(list)
        for t in tests:
            test_day = date.fromisoformat(t["from"][:10])
            label = f"{', '.join(t['courses']) or t['name']}: {t['name']}"
            available = [(test_day - timedelta(days=d)) for d in range(1, (test_day - today()).days + 1)]
            available = [d for d in available if d.weekday() < 6 or len(available) <= 2][: max(1, sessions_per_test)]
            for d in available or [today()]:
                plan[d.isoformat()].append(label)
        schedule = []
        for d in sorted(plan):
            subjects = plan[d]
            each = max(15, minutes_per_day // len(subjects))
            schedule.append({"date": d, "sessions": [{"study": s, "minutes": each} for s in subjects]})
        return {"tests": len(tests), "plan": schedule}
    except Exception as e:
        return _err("Studieplan mislukt", e)


def build_ics(session: Smartschool, days: int = 60) -> bytes:
    items = _planner_items(session, today() - timedelta(days=7), today() + timedelta(days=days))
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")

    def esc(text: str) -> str:
        return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Smartschool MCP//NL", "X-WR-CALNAME:Smartschool"]
    for i in items:
        if i["type"] in ("planned-placeholders", "planned-lesson-cluster-moments"):
            continue
        start, end = i["_start"].astimezone(ZoneInfo("UTC")), i["_end"].astimezone(ZoneInfo("UTC"))
        title = (("TOETS: " if i["is_exam"] else "") + f"{', '.join(i['courses'])} - {i['name']}").strip(" -")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{i['id']}@smartschool-mcp",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{start:%Y%m%dT%H%M%SZ}",
            f"DTEND:{end:%Y%m%dT%H%M%SZ}",
            f"SUMMARY:{esc(title)}",
            f"DESCRIPTION:{esc(i.get('description') or '')}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines).encode()


@mcp.tool(annotations=READ)
def export_calendar_ics(days: int = 60) -> files.ContentList:
    """Export the planner (lessons, tests, tasks, events) as an .ics calendar file with a download link."""
    try:
        session = _session()
        src = {"t": "ics", "days": days}
        name, mime, data = sources.fetch(session, src)
        return files.deliver(data, name, mime, source=src, creds=current_creds_dict(), include_text=False)
    except Exception as e:
        return files.error_blocks(f"Agenda exporteren mislukt: {e!s}")


# ═══════════════════════════════════════════════════════════════════════════
# MY DOCUMENTS (Mijn documenten)
# ═══════════════════════════════════════════════════════════════════════════


def _mydocs_entry(item: Any) -> dict[str, Any]:
    if isinstance(item, MyDocsFolder):
        return {"kind": "folder", "id": item.id, "name": item.name, "favourite": item.is_favourite}
    return {"kind": "file", "id": item.id, "name": item.name, "size_bytes": item.size, "favourite": item.is_favourite}


def _mydocs_find(session: Smartschool, item_id: str) -> Any:
    root = MyDocs(session)
    if not item_id:
        return root
    pending, visited = [root], 0
    while pending and visited < 60:
        folder = pending.pop(0)
        visited += 1
        for item in folder.items:
            if item.id == str(item_id):
                return item
            if isinstance(item, MyDocsFolder):
                pending.append(item)
    raise LookupError(f"Item {item_id} niet gevonden in Mijn documenten")


@mcp.tool(annotations=READ)
def list_my_documents(folder_id: str | None = None) -> dict[str, Any]:
    """List 'Mijn documenten' (root, or a folder by id)."""
    try:
        folder = _mydocs_find(_session(), folder_id or "")
        return {"folder": folder.name, "folder_id": folder.id, "items": [_mydocs_entry(i) for i in folder.items]}
    except Exception as e:
        return _err("Mijn documenten mislukt", e)


@mcp.tool(annotations=READ)
def download_my_document(file_id: str) -> files.ContentList:
    """Download a file from 'Mijn documenten' and give it to the AI."""
    try:
        session = _session()
        item = _mydocs_find(session, file_id)
        if not isinstance(item, MyDocsFile):
            return files.error_blocks("Dat is een map, geen bestand")
        src = {"t": "mydocs", "id": item.id, "rev": item.revision_id, "name": item.name}
        name, mime, data = sources.fetch(session, src)
        return files.deliver(data, name, mime, source=src, creds=current_creds_dict())
    except Exception as e:
        return files.error_blocks(f"Downloaden mislukt: {e!s}")


@mcp.tool(annotations=WRITE)
def upload_to_my_documents(
    name: str,
    content_base64: str | None = None,
    text: str | None = None,
    file_token: str | None = None,
    folder_id: str | None = None,
) -> dict[str, Any]:
    """
    Upload a file to 'Mijn documenten'. Give content_base64, plain text, or a
    file_token/download_url from another download tool (to save e.g. a
    message attachment).
    """
    try:
        session = _session()
        folder = _mydocs_find(session, folder_id or "")
        if file_token:
            tok = files.open_link_token(files.file_token_from(file_token))
            if not tok:
                return {"error": "file_token verlopen; download het bestand opnieuw"}
            _n, _m, data = sources.fetch(session, tok["src"])
        else:
            data = files.decode_upload(content_base64, text)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / Path(name).name
            path.write_bytes(data)
            created = folder.upload(path)
        _forget("mydocs_tree")
        return {"uploaded": _mydocs_entry(created), "folder": folder.name}
    except Exception as e:
        return _err("Uploaden mislukt", e)


@mcp.tool(annotations=WRITE)
def create_my_documents_folder(name: str, parent_folder_id: str | None = None, color: str = "blue") -> dict[str, Any]:
    """Create a folder in 'Mijn documenten'."""
    try:
        parent = _mydocs_find(_session(), parent_folder_id or "")
        created = parent.create_folder(name, color=color)
        _forget("mydocs_tree")
        return {"created": _mydocs_entry(created)}
    except Exception as e:
        return _err("Map maken mislukt", e)


@mcp.tool(annotations=WRITE)
def rename_my_document(item_id: str, new_name: str) -> dict[str, Any]:
    """Rename a file or folder in 'Mijn documenten'."""
    try:
        renamed = _mydocs_find(_session(), item_id).rename(new_name)
        _forget("mydocs_tree")
        return {"renamed": _mydocs_entry(renamed)}
    except Exception as e:
        return _err("Hernoemen mislukt", e)


@mcp.tool(annotations=WRITE)
def move_my_document(item_id: str, target_folder_id: str | None = None) -> dict[str, Any]:
    """Move a file or folder to another folder (root when target is empty)."""
    try:
        session = _session()
        item = _mydocs_find(session, item_id)
        target = _mydocs_find(session, target_folder_id or "")
        moved = item.move(target)
        _forget("mydocs_tree")
        return {"moved": _mydocs_entry(moved), "to": target.name}
    except Exception as e:
        return _err("Verplaatsen mislukt", e)


@mcp.tool(annotations=DANGER)
def trash_my_document(item_id: str) -> dict[str, Any]:
    """Move a file or folder from 'Mijn documenten' to the recycle bin. Ask the user first."""
    try:
        item = _mydocs_find(_session(), item_id)
        item.trash()
        _forget("mydocs_tree")
        return {"trashed": item.name}
    except Exception as e:
        return _err("Verwijderen mislukt", e)


@mcp.tool(annotations=WRITE)
def set_my_document_favourite(item_id: str, favourite: bool = True) -> dict[str, Any]:
    """Mark or unmark a file/folder in 'Mijn documenten' as favourite."""
    try:
        item = _mydocs_find(_session(), item_id)
        item = item.mark_favourite() if favourite else item.unmark_favourite()
        _forget("mydocs_tree")
        return {"item": _mydocs_entry(item)}
    except Exception as e:
        return _err("Favoriet aanpassen mislukt", e)


# ═══════════════════════════════════════════════════════════════════════════
# INTRADESK
# ═══════════════════════════════════════════════════════════════════════════


def _intradesk_find(session: Smartschool, item_id: str) -> Any:
    root = Intradesk(session)
    if not item_id:
        return root
    pending, visited = [root], 0
    while pending and visited < 60:
        folder = pending.pop(0)
        visited += 1
        for item in folder.items:
            if item.id == str(item_id):
                return item
            if isinstance(item, IntradeskFolder):
                pending.append(item)
    raise LookupError(f"Item {item_id} niet gevonden in Intradesk")


@mcp.tool(annotations=READ)
def list_intradesk(folder_id: str | None = None) -> dict[str, Any]:
    """Browse the school's Intradesk (shared school files)."""
    try:
        folder = _intradesk_find(_session(), folder_id or "")
        return {
            "folder": folder.name,
            "items": [{"kind": "folder" if isinstance(i, IntradeskFolder) else "file", "id": i.id, "name": i.name} for i in folder.items],
        }
    except Exception as e:
        return _err("Intradesk mislukt", e)


@mcp.tool(annotations=READ)
def download_intradesk_file(file_id: str) -> files.ContentList:
    """Download an Intradesk file and give it to the AI."""
    try:
        session = _session()
        item = _intradesk_find(session, file_id)
        if not isinstance(item, IntradeskFile):
            return files.error_blocks("Dat is een map, geen bestand")
        src = {"t": "intradesk", "id": item.id, "name": item.name}
        name, mime, data = sources.fetch(session, src)
        return files.deliver(data, name, mime, source=src, creds=current_creds_dict())
    except Exception as e:
        return files.error_blocks(f"Intradesk downloaden mislukt: {e!s}")


# ═══════════════════════════════════════════════════════════════════════════
# FILES, ACCOUNT, SEARCH, MISC
# ═══════════════════════════════════════════════════════════════════════════


@mcp.tool(annotations=READ)
def read_file_link(file_token: str) -> files.ContentList:
    """Read a file again from a file_token or download_url that another tool returned (valid 1 hour)."""
    try:
        tok = files.open_link_token(files.file_token_from(file_token))
        if not tok:
            return files.error_blocks("Link verlopen; download het bestand opnieuw")
        session = _session()
        name, mime, data = sources.fetch(session, tok["src"])
        return files.deliver(data, name, mime, source=tok["src"], creds=current_creds_dict())
    except Exception as e:
        return files.error_blocks(f"Bestand lezen mislukt: {e!s}")


@mcp.tool(annotations=READ)
def check_connection() -> dict[str, Any]:
    """Test the Smartschool connection and how fast it is."""
    import time as _t

    started = _t.perf_counter()
    try:
        session = _session()
        user = session.authenticated_user
        return {
            "connected": True,
            "school": session.create_url("/"),
            "user": (user.get("name") if isinstance(user, dict) else None),
            "milliseconds": round((_t.perf_counter() - started) * 1000),
        }
    except Exception as e:
        return {"connected": False, "error": str(e), "milliseconds": round((_t.perf_counter() - started) * 1000)}


@mcp.tool(annotations=READ)
def get_school_info() -> dict[str, Any]:
    """School address, current school year and periods, number of courses."""
    try:
        session = _session()
        periods = list(Periods(session))
        active = next((p for p in periods if p.is_active), None)
        return {
            "school_url": session.create_url("/"),
            "platform_id": session.platform_id,
            "class": _class_name(session),
            "active_period": active.name if active else None,
            "school_year": (
                f"{_safe_format_date(active.skore_work_year.date_range.start)} – {_safe_format_date(active.skore_work_year.date_range.end)}" if active else None
            ),
            "periods": [p.name for p in periods],
            "courses": len(_course_list(session)),
        }
    except Exception as e:
        return _err("Schoolinfo mislukt", e)


@mcp.tool(annotations=READ)
def search_everything(query: str) -> dict[str, Any]:
    """Search messages, planner (−30/+90 days) and course document names at once."""
    out: dict[str, Any] = {"query": query}
    out["messages"] = search_all_messages(query, limit=15).get("results", [])
    out["planner"] = search_planner(query).get("results", [])[:20]
    out["documents"] = search_documents(query, max_courses=15).get("results", [])[:20]
    out["courses"] = [c for c in _course_list(_session()) if query.lower() in c["name"].lower()]
    return out


@mcp.tool(annotations=READ)
def get_absence_statistics(since: str | None = None) -> dict[str, Any]:
    """Absence stats: total, per code/reason, per month and per weekday."""
    try:
        since_date = date.fromisoformat(since) if since else None
        absences = [a for a in StudentAbsences(_session(), since=since_date) if not (since_date and a.date < since_date)]
        days = Counter(a.date for a in absences)
        return {
            "total_records": len(absences),
            "distinct_days": len(days),
            "by_code": Counter(f"{a.code} {a.description or ''}".strip() for a in absences).most_common(),
            "by_month": dict(sorted(Counter(a.date.strftime("%Y-%m") for a in absences).items())),
            "by_weekday": Counter(["ma", "di", "wo", "do", "vr", "za", "zo"][a.date.weekday()] for a in absences).most_common(),
        }
    except Exception as e:
        return _err("Afwezigheden-statistiek mislukt", e)


@mcp.tool(annotations=READ)
def list_all_courses_with_ids() -> dict[str, Any]:
    """Every course with its id and teacher (ids work in all course tools)."""
    try:
        return {"courses": _course_list(_session())}
    except Exception as e:
        return _err("Vakken ophalen mislukt", e)


# ═══════════════════════════════════════════════════════════════════════════
# PROMPTS
# ═══════════════════════════════════════════════════════════════════════════


@mcp.prompt(description="Studiehulp voor een komende toets: leerstof ophalen, samenvatten en oefenvragen maken.")
def toets_studiehulp(vak: str = "") -> str:
    return (
        f"Help me studeren voor mijn volgende toets{(' ' + vak) if vak else ''}. "
        "1) Zoek de toets met get_upcoming_tests en lees de leerstof (description) en bijlagen "
        "(download_planned_attachment). 2) Zoek de bijhorende documenten met search_documents en lees ze "
        "met read_course_document. 3) Maak een heldere samenvatting in het Nederlands, 4) 10 oefenvragen "
        "met antwoorden onderaan, 5) een studieplanning tot de toetsdatum. Verzin niets."
    )


@mcp.prompt(description="Maak een quiz uit een Smartschool-document.")
def quiz_uit_document(vak: str = "", document: str = "") -> str:
    return (
        f"Zoek het document '{document}' van het vak '{vak}' met search_documents, lees het met "
        "read_course_document en maak er een quiz van: 10 meerkeuzevragen en 5 open vragen, "
        "één voor één. Wacht telkens op mijn antwoord en geef daarna uitleg."
    )


@mcp.prompt(description="Inbox opruimen: samenvatten, belangrijk markeren, rest archiveren (met bevestiging).")
def inbox_opruimen() -> str:
    return (
        "Ruim mijn Smartschool-inbox op. Gebruik get_inbox_summary en get_unread_count. Vat elk ongelezen "
        "bericht in één zin samen. Stel voor welke ik rood moet markeren (set_message_flag), welke gelezen "
        "en welke archiveren. Voer NIETS uit voor ik 'ja' zeg."
    )
