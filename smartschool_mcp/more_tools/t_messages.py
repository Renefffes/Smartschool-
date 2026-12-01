"""v1.1 tools: message analysis, threads, attachments, drafts (never sent)."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from smartschool_mcp.more_tools import data as d
from smartschool_mcp.more_tools import logic
from smartschool_mcp.more_tools.base import WRITE, run, tool

CAT = "Berichten"
DRAFT_NOTE = "CONCEPT: niets verstuurd. Toon dit aan de gebruiker; pas na een duidelijk 'ja' send_message gebruiken."


def _since(days: int) -> datetime:
    return d.now() - timedelta(days=days)


def _recent(ctx: d.Ctx, days: int, box: str = "INBOX") -> list[Any]:
    cutoff = _since(days)
    return [h for h in d.headers(ctx, box) if (d.header_date(h) or cutoff) >= cutoff]


def _teacher_names(ctx: d.Ctx) -> set[str]:
    return {n.lower() for names in d.teachers_by_course(ctx).values() for n in names}


def _is_teacher(sender: str, teachers: set[str]) -> bool:
    s = (sender or "").lower()
    return any(t and (t in s or s in t) for t in teachers)


@tool(CAT)
def get_unanswered_messages(days: int = 30, teachers_only: bool = False) -> dict[str, Any]:
    """Inbox messages you can reply to but never answered (no 'hasreply'), newest first."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        teachers = _teacher_names(ctx) if teachers_only else set()
        hs = [h for h in _recent(ctx, days) if getattr(h, "allowreply", True) and not getattr(h, "hasreply", False)]
        if teachers_only:
            hs = [h for h in hs if _is_teacher(h.from_, teachers)]
        return {"days": days, "messages": [d.header_view(h) for h in hs[:40]], "total": len(hs)}

    return run("Onbeantwoorde berichten mislukt", body)


@tool(CAT)
def get_messages_from_teacher(name: str, limit: int = 20) -> dict[str, Any]:
    """Inbox messages from one person (partial name), newest first."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        hs = [h for h in d.headers(ctx) if name.lower() in (h.from_ or "").lower()]
        return {"from": name, "messages": [d.header_view(h) for h in hs[:limit]], "total": len(hs)}

    return run("Berichten van leerkracht mislukt", body)


@tool(CAT)
def get_teacher_messages(days: int = 30, unread_only: bool = False) -> dict[str, Any]:
    """Messages from any of your teachers in the last N days (optionally unread only)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        teachers = _teacher_names(ctx)
        hs = [h for h in _recent(ctx, days) if _is_teacher(h.from_, teachers) and (h.unread or not unread_only)]
        return {"messages": [d.header_view(h) for h in hs[:40]], "total": len(hs)}

    return run("Berichten van leerkrachten mislukt", body)


@tool(CAT)
def get_message_thread(message_id: int, include_text: bool = True) -> dict[str, Any]:
    """Conversation view: all inbox and sent messages with the same subject (Re:/Fwd: ignored), oldest first."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        base = next((h for box in ("INBOX", "SENT") for h in d.headers(ctx, box) if h.id == int(message_id)), None)
        if base is None:
            raise LookupError(f"Bericht {message_id} niet gevonden in inbox of verzonden")
        key = logic.thread_subject(base.subject)
        found = []
        for box in ("INBOX", "SENT"):
            found += [(box, h) for h in d.headers(ctx, box) if logic.thread_subject(h.subject) == key]
        found.sort(key=lambda bh: d.header_date(bh[1]) or datetime.min.replace(tzinfo=d.TZ))
        found = found[-15:]
        texts: dict[int, str] = {}
        if include_text:
            for box in ("INBOX", "SENT"):
                for m in d.messages(ctx, [h.id for b, h in found if b == box], box):
                    texts[m["id"]] = logic.short(m["text"], 1200)
        return {"subject": key, "messages": [{"box": b, **d.header_view(h), "text": texts.get(h.id)} for b, h in found]}

    return run("Gesprek ophalen mislukt", body)


def _with_attachments(ctx: d.Ctx, days: int, max_messages: int) -> list[tuple[Any, list[dict[str, Any]]]]:
    hs = [h for h in _recent(ctx, days) if getattr(h, "attachment", 0)][:max_messages]
    return [(h, atts or []) for h, atts, err in d.pmap(lambda h: d.attachments(ctx, h.id), hs) if err is None]


@tool(CAT)
def search_attachments(query: str, days: int = 120, max_messages: int = 60) -> dict[str, Any]:
    """Find message attachments by file name (searches the newest messages with attachments, in parallel)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        q = query.lower()
        hits = [{"message_id": h.id, "subject": h.subject, "from": h.from_, **a} for h, atts in _with_attachments(ctx, days, max_messages) for a in atts if q in (a["name"] or "").lower()]
        return {"query": query, "attachments": hits[:40], "total": len(hits), "tip": "Download: download_attachment(message_id, file_id) of read_all_message_attachments."}

    return run("Bijlagen zoeken mislukt", body)


@tool(CAT)
def list_recent_attachments(days: int = 14, max_messages: int = 30) -> dict[str, Any]:
    """Every attachment received in the last N days."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        out = [{"message_id": h.id, "subject": h.subject, "from": h.from_, "date": d.header_view(h)["date"], **a} for h, atts in _with_attachments(ctx, days, max_messages) for a in atts]
        return {"days": days, "attachments": out[:60], "total": len(out)}

    return run("Recente bijlagen mislukt", body)


_FLAG_COLORS = {0: "none", 1: "green", 2: "yellow", 3: "red", 4: "blue"}


@tool(CAT)
def get_flagged_messages(color: str | None = None) -> dict[str, Any]:
    """Inbox messages with a flag (optionally one color: green, yellow, red, blue)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        hs = [h for h in d.headers(ctx) if getattr(h, "colored_flag", 0)]
        out = [{**d.header_view(h), "flag": _FLAG_COLORS.get(h.colored_flag, h.colored_flag)} for h in hs]
        if color:
            out = [o for o in out if o["flag"] == color.lower()]
        return {"messages": out[:50], "total": len(out)}

    return run("Gemarkeerde berichten mislukt", body)


@tool(CAT)
def get_messages_in_range(from_date: str, to_date: str, box: str = "INBOX") -> dict[str, Any]:
    """Messages of a mailbox between two dates (YYYY-MM-DD, inclusive)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        a, b = date.fromisoformat(from_date), date.fromisoformat(to_date)
        hs = [h for h in d.headers(ctx, box) if d.header_date(h) and a <= d.header_date(h).date() <= b]
        return {"messages": [d.header_view(h) for h in hs[:60]], "total": len(hs)}

    return run("Berichten in periode mislukt", body)


@tool(CAT)
def get_sent_messages_summary(days: int = 30) -> dict[str, Any]:
    """What you sent in the last N days: count and subjects."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        hs = _recent(ctx, days, "SENT")
        return {"days": days, "sent": len(hs), "messages": [d.header_view(h) for h in hs[:30]]}

    return run("Verzonden berichten mislukt", body)


@tool(CAT)
def get_messaging_statistics(days: int = 90) -> dict[str, Any]:
    """Message stats: received/sent per month, top senders, unread share, attachments."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        inbox, sent = _recent(ctx, days), _recent(ctx, days, "SENT")
        months = Counter(f"{d.header_date(h):%Y-%m}" for h in inbox if d.header_date(h))
        sent_m = Counter(f"{d.header_date(h):%Y-%m}" for h in sent if d.header_date(h))
        return {
            "days": days, "received": len(inbox), "sent": len(sent),
            "unread": sum(1 for h in inbox if h.unread), "with_attachments": sum(1 for h in inbox if h.attachment),
            "per_month": [{"month": m, "received": months[m], "sent": sent_m[m]} for m in sorted(set(months) | set(sent_m))],
            "top_senders": Counter(h.from_ for h in inbox).most_common(8),
        }

    return run("Berichtstatistiek mislukt", body)


@tool(CAT)
def get_message_digest(days: int = 3, max_messages: int = 10, unread_only: bool = True) -> dict[str, Any]:
    """Text of recent (unread) messages, shortened, ready to summarise. Opening marks them read."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        hs = [h for h in _recent(ctx, days) if h.unread or not unread_only][: max(1, min(max_messages, 20))]
        msgs = d.messages(ctx, [h.id for h in hs])
        return {"messages": [{"id": m["id"], "from": m["from"], "subject": m["subject"], "date": m["date"], "text": logic.short(m["text"], 700), "attachments": m["attachments"] or None} for m in msgs]}

    return run("Berichtendigest mislukt", body)


@tool(CAT)
def extract_message_dates(days: int = 14, max_messages: int = 15) -> dict[str, Any]:
    """Dates mentioned in recent messages (e.g. '14/12', '3 januari'), with context: find deadlines hidden in mail."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        hs = _recent(ctx, days)[: max(1, min(max_messages, 25))]
        out = []
        for m in d.messages(ctx, [h.id for h in hs]):
            for hit in logic.find_dates(f"{m['subject']}\n{m['text']}", d.today()):
                out.append({**hit, "message_id": m["id"], "subject": m["subject"], "from": m["from"]})
        return {"dates": sorted(out, key=lambda x: x["date"])[:60]}

    return run("Datums uit berichten mislukt", body)


@tool(CAT)
def get_messages_with_attachments(days: int = 30) -> dict[str, Any]:
    """Inbox messages of the last N days that have attachments."""
    return run("Berichten met bijlagen mislukt", lambda ctx: {"messages": [d.header_view(h) for h in _recent(ctx, days) if h.attachment][:50]})


@tool(CAT)
def get_oldest_unread(n: int = 10) -> dict[str, Any]:
    """Your oldest unread inbox messages (the ones you keep skipping)."""
    return run("Oudste ongelezen mislukt", lambda ctx: {"messages": [d.header_view(h) for h in sorted((h for h in d.headers(ctx) if h.unread), key=lambda h: d.header_date(h) or d.now())[:n]]})


@tool(CAT)
def get_mailbox_counts() -> dict[str, Any]:
    """Number of messages (and unread) in inbox, sent, drafts, scheduled and trash (read in parallel)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        boxes = ["INBOX", "SENT", "DRAFT", "SCHEDULED", "TRASH"]
        out = {}
        for box, hs, err in d.pmap(lambda b: d.headers(ctx, b), boxes):
            out[box.lower()] = {"error": str(err)} if err else {"total": len(hs or []), "unread": sum(1 for h in hs or [] if getattr(h, "unread", False))}
        return out

    return run("Mappen tellen mislukt", body)


@tool(CAT)
def get_message_senders(days: int = 90) -> dict[str, Any]:
    """Everyone who messaged you in N days: count, unread and last date."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        per: dict[str, dict[str, Any]] = {}
        for h in _recent(ctx, days):
            e = per.setdefault(h.from_, {"sender": h.from_, "messages": 0, "unread": 0, "last": None})
            e["messages"] += 1
            e["unread"] += 1 if h.unread else 0
            dt = d.header_view(h)["date"]
            e["last"] = max(e["last"] or "", dt or "")
        return {"senders": sorted(per.values(), key=lambda x: -x["messages"])[:40]}

    return run("Afzenders mislukt", body)


@tool(CAT)
def get_messages_today() -> dict[str, Any]:
    """Messages received today."""
    return run("Berichten vandaag mislukt", lambda ctx: {"messages": [d.header_view(h) for h in d.headers(ctx) if d.header_date(h) and d.header_date(h).date() == d.today()]})


# ── Drafts (never sent) ───────────────────────────────────────────────────


def _resolve(ctx: d.Ctx, who: str) -> dict[str, Any]:
    who = (who or "").strip()
    if re.fullmatch(r"(user|group):\d+:\d+", who):
        return {"input": who, "recipient": who, "status": "ok"}
    query = who.split(":", 1)[1].strip() if who.lower().startswith(("klas:", "groep:")) else who
    users, groups = d.people(ctx, query)
    want_group = who.lower().startswith(("klas:", "groep:"))
    pool = list(groups) if want_group else list(users) or list(groups)
    exact = [p for p in pool if p.value.strip().lower() == query.lower()]
    pick = exact[0] if len(exact) == 1 else pool[0] if len(pool) == 1 else None
    if pick is None:
        return {"input": who, "status": "ambiguous" if pool else "not_found", "options": [p.value for p in pool[:8]]}
    code = f"user:{pick.user_id}:{pick.ss_id}" if hasattr(pick, "user_id") else f"group:{pick.group_id}:{pick.ss_id}"
    return {"input": who, "name": pick.value, "recipient": code, "status": "ok"}


def _draft(ctx: d.Ctx, to: list[str], subject: str, body: str, cc: list[str] | None = None) -> dict[str, Any]:
    rec = [_resolve(ctx, w) for w in to]
    ccs = [_resolve(ctx, w) for w in cc or []]
    ready = all(r["status"] == "ok" for r in rec + ccs) and bool(rec)
    return {
        "draft": {"to": rec, "cc": ccs, "subject": subject, "body": body},
        "ready_to_send": ready,
        "sent": False,
        "next_step": DRAFT_NOTE + (" Gebruik de 'recipient'-codes in send_message." if ready else " Kies eerst de juiste ontvanger."),
    }


@tool(CAT)
def draft_message(to: list[str], subject: str, body: str, cc: list[str] | None = None) -> dict[str, Any]:
    """Prepare a message WITHOUT sending: checks recipients (names → recipient codes) and shows the draft."""
    return run("Concept maken mislukt", lambda ctx: _draft(ctx, to, subject, body, cc))


@tool(CAT)
def draft_reply(message_id: int, body: str) -> dict[str, Any]:
    """Prepare a reply WITHOUT sending: original sender, Re: subject, your text and a short quote."""
    def run_(ctx: d.Ctx) -> dict[str, Any]:
        m = d.message(ctx, message_id)
        subject = m["subject"] if str(m["subject"]).lower().startswith("re:") else f"Re: {m['subject']}"
        out = _draft(ctx, [m["from"]], subject, body)
        out["quoted"] = logic.short(m["text"], 400)
        out["next_step"] = DRAFT_NOTE + f" Versturen: reply_to_message(message_id={message_id}, body=...)."
        return out

    return run("Antwoordconcept mislukt", run_)


@tool(CAT)
def draft_message_to_teacher(course: str, subject: str, body: str) -> dict[str, Any]:
    """Prepare a message to the teacher(s) of a course WITHOUT sending."""
    def run_(ctx: d.Ctx) -> dict[str, Any]:
        teachers = next((t for c, t in d.teachers_by_course(ctx).items() if d.course_matches(c, course)), None)
        if not teachers:
            raise LookupError(f"Geen leerkracht gevonden voor vak {course!r}")
        return {"course": course, **_draft(ctx, teachers, subject, body)}

    return run("Concept naar leerkracht mislukt", run_)


# ── Bulk actions (write) ──────────────────────────────────────────────────


@tool(CAT, annotations=WRITE)
def mark_all_read_from(sender: str, dry_run: bool = True) -> dict[str, Any]:
    """Mark every unread message from a sender (partial name) as read. dry_run=True only lists them; ask the user first."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        hs = [h for h in d.headers(ctx) if h.unread and sender.lower() in (h.from_ or "").lower()]
        if dry_run:
            return {"dry_run": True, "would_mark": [d.header_view(h) for h in hs]}
        done = [m["id"] for m in d.messages(ctx, [h.id for h in hs])]
        d.invalidate(ctx, "headers")
        return {"marked_read": done, "failed": [h.id for h in hs if h.id not in done]}

    return run("Gelezen markeren mislukt", body)


@tool(CAT, annotations=WRITE)
def archive_old_messages(older_than_days: int = 60, read_only: bool = True, dry_run: bool = True) -> dict[str, Any]:
    """Archive inbox messages older than N days (only read ones by default). dry_run=True only lists; ask the user first."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        cutoff = _since(older_than_days)
        hs = [h for h in d.headers(ctx) if d.header_date(h) and d.header_date(h) < cutoff and not (read_only and h.unread)]
        if dry_run:
            return {"dry_run": True, "would_archive": len(hs), "examples": [d.header_view(h) for h in hs[:15]]}
        from smartschool import MessageMoveToArchive

        done = []
        for i in range(0, len(hs), 50):
            done += [r.id for r in MessageMoveToArchive(ctx.session, [h.id for h in hs[i : i + 50]]) if r.new]
        d.invalidate(ctx, "headers")
        return {"archived": len(done)}

    return run("Archiveren mislukt", body)


@tool(CAT, annotations=WRITE)
def flag_messages_from(sender: str, color: str = "red", dry_run: bool = True) -> dict[str, Any]:
    """Flag all inbox messages of a sender (partial name). color: none/green/yellow/red/blue. dry_run lists only."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        from smartschool import AdjustMessageLabel, MessageLabel

        label = {"none": MessageLabel.NO_FLAG, "green": MessageLabel.GREEN_FLAG, "groen": MessageLabel.GREEN_FLAG, "yellow": MessageLabel.YELLOW_FLAG, "geel": MessageLabel.YELLOW_FLAG, "red": MessageLabel.RED_FLAG, "rood": MessageLabel.RED_FLAG, "blue": MessageLabel.BLUE_FLAG, "blauw": MessageLabel.BLUE_FLAG}[color.lower()]
        hs = [h for h in d.headers(ctx) if sender.lower() in (h.from_ or "").lower()]
        if dry_run:
            return {"dry_run": True, "would_flag": [d.header_view(h) for h in hs[:30]], "total": len(hs)}
        ok = [h.id for h, _r, err in d.pmap(lambda h: AdjustMessageLabel(ctx.session, int(h.id), label=label).get(), hs) if err is None]
        d.invalidate(ctx, "headers")
        return {"flagged": ok, "flag": label.name}

    return run("Markeren mislukt", body)
