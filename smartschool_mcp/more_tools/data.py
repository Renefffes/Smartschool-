"""Cached, parallel data access for the v1.1 tools.

Every loader takes the session once (one liveness probe per tool call, not
one per read) and keeps its parsed result in the per-user TTL cache
(:mod:`smartschool_mcp.cache`). Per-course and per-week reads run on a small
thread pool (``MCP_WORKERS``, max 4) so a 20-course scan does not wait on 20
round trips in a row; the worker threads get the caller's context, and never
log in themselves (the session is already live when they start).
"""

from __future__ import annotations

import contextlib
import contextvars
import os
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from smartschool_mcp import cache, content
from smartschool_mcp import server as srv

T = TypeVar("T")
R = TypeVar("R")

TZ = ZoneInfo(os.environ.get("SMARTSCHOOL_TZ", "Europe/Brussels"))
WORKERS = max(1, min(4, int(os.environ.get("MCP_WORKERS", "4"))))
MSG_TTL = 60.0  # message headers change more often than the rest
BODY_CHARS = 6000  # cached message text is cut here
DOC_TEXT_CHARS = 25_000  # cached document text is cut here

LESSON_TYPES = ("planned-lessons", "planned-placeholders", "planned-lesson-cluster-moments")
TASK_TYPES = ("planned-assignments", "planned-to-dos")
FREE_TYPES = ("planned-lesson-free-days",)
EVENT_TYPES = ("planned-school-activities", "planned-activities", "planned-meetings", "planned-generics")
OTHER_TYPES = TASK_TYPES + FREE_TYPES + EVENT_TYPES
DAYS = ["ma", "di", "wo", "do", "vr", "za", "zo"]


def today() -> date:
    return datetime.now(TZ).date()


def now() -> datetime:
    return datetime.now(TZ)


def local(dt: datetime) -> datetime:
    return dt.astimezone(TZ) if dt.tzinfo else dt.replace(tzinfo=TZ)


# ── Context: one session + user key per tool call ─────────────────────────


class Ctx:
    """The session of this tool call and the key its cache entries live under."""

    __slots__ = ("session", "user")

    def __init__(self) -> None:
        self.session = srv._session()
        self.user = user_key(self.session)

    def cached(self, kind: str, args: tuple[Any, ...], compute: Callable[[], T], ttl: float | None = None) -> T:
        return cache.store.get_or_set((self.user, kind, *args), compute, ttl)


def user_key(session: Any) -> str:
    creds = None
    with contextlib.suppress(Exception):
        creds = srv.current_creds()
    base = srv._creds_key(creds) if creds is not None else "env"
    user = getattr(session, "authenticated_user", None)
    uid = user.get("id") if isinstance(user, dict) else None
    return f"{base}:{uid}" if uid else base


def invalidate_for(session: Any, *kinds: str) -> None:
    """Drop cached *kinds* of the account behind *session* (after a write)."""
    with contextlib.suppress(Exception):
        key = user_key(session)
        for kind in kinds:
            cache.store.invalidate((key, kind))


def invalidate(ctx: Ctx, *kinds: str) -> None:
    if not kinds:
        cache.invalidate_user(ctx.user)
    for kind in kinds:
        cache.store.invalidate((ctx.user, kind))


def pmap(fn: Callable[[T], R], items: Iterable[T]) -> list[tuple[T, R | None, Exception | None]]:
    """Run *fn* over *items* on the small pool; keeps order, never raises."""
    items = list(items)
    if not items:
        return []

    def run(item: T) -> tuple[T, R | None, Exception | None]:
        try:
            return item, fn(item), None
        except Exception as e:  # noqa: BLE001 - reported per item
            return item, None, e

    if len(items) == 1 or WORKERS == 1:
        return [run(i) for i in items]
    context = contextvars.copy_context()
    with ThreadPoolExecutor(max_workers=min(WORKERS, len(items))) as pool:
        return list(pool.map(lambda i: context.copy().run(run, i), items))


# ── Courses ────────────────────────────────────────────────────────────────


def nav_courses(ctx: Ctx) -> list[Any]:
    return srv._nav_courses(ctx.session)  # shares the cache entry with the v1.0 tools


def skore_courses(ctx: Ctx) -> list[Any]:
    from smartschool import Courses

    return ctx.cached("skore_courses", (), lambda: list(Courses(ctx.session)))


def find_course(ctx: Ctx, wanted: str) -> Any:
    """A course by id or (part of) its name, from the cached course list."""
    courses = nav_courses(ctx)
    w = str(wanted).strip()
    if w.isdigit():
        for c in courses:
            if str(c.id) == w:
                return c
    matches = [c for c in courses if w.lower() in c.name.lower()]
    exact = [c for c in matches if c.name.lower() == w.lower()]
    if len(exact) == 1 or len(matches) == 1:
        return (exact or matches)[0]
    names = ", ".join(f"{c.name} (id {c.id})" for c in matches or courses)
    raise LookupError(f"{'Meerdere' if matches else 'Geen'} vakken voor {wanted!r}: {names}")


def course_matches(name: str, wanted: str | None) -> bool:
    if not wanted:
        return True
    a, b = name.lower(), wanted.lower()
    return b in a or (len(a) > 2 and a in b)


def teachers_by_course(ctx: Ctx) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for c in skore_courses(ctx):
        names = []
        for t in c.teachers or []:
            with contextlib.suppress(AttributeError):
                names.append(t.name.starting_with_first_name)
        out[c.name] = names
    return out


# ── Planner ────────────────────────────────────────────────────────────────


def _summaries(ctx: Ctx, start: date, end: date, types: tuple[str, ...]) -> list[dict[str, Any]]:
    from smartschool import PlannedElement

    base_url = ctx.session.create_url("/")
    out = []
    for raw in srv._planner_list(ctx.session, start, end, list(types)):
        try:
            element = PlannedElement(**raw)
        except Exception:
            continue
        srv._planner_index[str(element.id)] = (element.planned_element_type, element.platform_id)
        s = srv._planner_element_summary(element)
        detail = content.planner_detail(raw, base_url)
        s["description"] = (detail.get("description") or "")[:800]
        s["attachments"] = [{"id": a.get("id"), "name": a.get("name")} for a in detail.get("attachments") or []]
        s["links"] = [{"label": lk.get("label"), "url": lk.get("url")} for lk in detail.get("links") or []][:10]
        s["teacher"] = srv._planner_organisers(element)
        s["location"] = srv._planner_location(element)
        s["_start"] = local(element.period.date_time_from)
        s["_end"] = local(element.period.date_time_to)
        s["whole_day"] = element.period.whole_day
        out.append(s)
    out.sort(key=lambda s: s["_start"])
    return out


def planner(ctx: Ctx, start: date, end: date, types: tuple[str, ...]) -> list[dict[str, Any]]:
    return ctx.cached("planner", (start, end, types), lambda: _summaries(ctx, start, end, types))


def lessons(ctx: Ctx, start: date, end: date) -> list[dict[str, Any]]:
    """Timetable between *start* and *end* (exclusive), fetched per week in parallel and cached per week."""
    first = start - timedelta(days=start.weekday())
    mondays = []
    m = first
    while m < end:
        mondays.append(m)
        m += timedelta(weeks=1)
    weeks = pmap(lambda mon: planner(ctx, mon, mon + timedelta(days=7), LESSON_TYPES), mondays)
    out = []
    for _mon, items, err in weeks:
        if err is not None:
            raise err
        out += [i for i in items or [] if start <= i["_start"].date() < end]
    return out


def real_lessons(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Lessons without the empty timetable slots."""
    return [i for i in items if i["type"] not in content.EMPTY_SLOT_TYPES]


def upcoming(ctx: Ctx, days: int, back: int = 0) -> list[dict[str, Any]]:
    """Tasks, to-dos, events and days off from *back* days ago to *days* ahead (one cached window)."""
    span = max(days, 42)
    start = today() - timedelta(days=max(back, 0))
    items = planner(ctx, start, today() + timedelta(days=span), OTHER_TYPES)
    limit = today() + timedelta(days=days)
    return [i for i in items if i["_start"].date() <= limit]


def tests(ctx: Ctx, days: int, back: int = 0) -> list[dict[str, Any]]:
    """Tests/exams (planner tasks and lessons flagged as test), deduplicated."""
    start = today() - timedelta(days=back)
    end = today() + timedelta(days=days + 1)
    items = [i for i in upcoming(ctx, days, back) if i["is_exam"]]
    items += [i for i in lessons(ctx, start, end) if i["is_exam"]]
    items = [i for i in items if start <= i["_start"].date() < end]
    kept = [i for i in items if not any(srv._same_test(i, o) for o in items if o is not i)]
    seen, out = set(), []
    for i in sorted(kept, key=lambda x: x["_start"]):
        key = (i["_start"].date(), tuple(i["courses"]), i["name"].lower()[:20])
        if key not in seen:
            seen.add(key)
            out.append(i)
    return out


def tasks(ctx: Ctx, days: int, back: int = 0) -> list[dict[str, Any]]:
    start = today() - timedelta(days=back)
    """Assignments and to-dos that are not tests (tests come from :func:`tests`)."""
    return [i for i in upcoming(ctx, days, back) if i["type"] in TASK_TYPES and not i["is_exam"] and i["_start"].date() >= start]


def free_days(ctx: Ctx, days: int = 200) -> list[dict[str, Any]]:
    return ctx.cached(
        "free_days", (today(), days),
        lambda: _summaries(ctx, today(), today() + timedelta(days=days), FREE_TYPES),
        ttl=3600,
    )


def off_dates(ctx: Ctx, days: int = 200) -> set[date]:
    out: set[date] = set()
    for f in free_days(ctx, days):
        d = f["_start"].date()
        while d <= f["_end"].date():
            out.add(d)
            d += timedelta(days=1)
    return out


def item_view(i: dict[str, Any], description: int = 200) -> dict[str, Any]:
    """Compact view of a planner summary."""
    return {
        "id": i["id"],
        "date": f"{i['_start']:%Y-%m-%d}",
        "day": DAYS[i["_start"].weekday()],
        "time": None if i.get("whole_day") else f"{i['_start']:%H:%M}-{i['_end']:%H:%M}",
        "course": ", ".join(i["courses"]) or None,
        "name": i["name"],
        "kind": i.get("type_label"),
        "test": i["is_exam"] or None,
        "teacher": i.get("teacher"),
        "room": i.get("location"),
        "info": (i.get("description") or "")[:description] or None,
        "attachments": len(i.get("attachments") or []) or None,
    }


def lesson_view(i: dict[str, Any]) -> dict[str, Any]:
    return {
        "time": f"{i['_start']:%H:%M}-{i['_end']:%H:%M}",
        "course": ", ".join(i["courses"]) or i["name"] or None,
        "teacher": i.get("teacher"),
        "room": i.get("location"),
        "test": i["is_exam"] or None,
        "id": i["id"],
    }


# ── Results ────────────────────────────────────────────────────────────────


def results(ctx: Ctx) -> list[dict[str, Any]]:
    """Result rows (newest first) with teacher and percent."""
    def load() -> list[dict[str, Any]]:
        from smartschool_mcp.extra_tools import _result_rows

        rows = [dict(r) for r in _result_rows(ctx.session)]
        for r in rows:
            obj = r["_obj"]
            with contextlib.suppress(AttributeError):
                r["teacher"] = obj.gradebook_owner.name.starting_with_first_name
            r["feedback"] = obj.feedback[0].text if getattr(obj, "feedback", None) else ""
        return rows

    return ctx.cached("results_view", (), load)


def class_average(row: dict[str, Any]) -> float | None:
    """Class average % of one result (one request; cached per result)."""
    from smartschool_mcp.more_tools.logic import parse_fraction

    obj = row.get("_obj")
    if obj is None:
        return None
    tendencies = getattr(obj.details, "central_tendencies", None) or []
    if not tendencies:
        return None
    graphic = getattr(tendencies[0], "graphic", None)
    return parse_fraction(getattr(graphic, "description", None))


def class_averages(ctx: Ctx, rows: list[dict[str, Any]]) -> dict[str, float | None]:
    """Class averages for *rows*, fetched in parallel and cached per result id."""
    def one(row: dict[str, Any]) -> float | None:
        return ctx.cached("class_avg", (str(row["id"]),), lambda: class_average(row), ttl=1800)

    return {str(r["id"]): v for r, v, _e in pmap(one, rows)}


def result_view(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": r["id"],
        "date": r["date"],
        "course": r["course"],
        "name": r["name"],
        "score": r["score"],
        "percent": r["percent"],
        "period": r["period"],
        "counts": False if r["counts"] is False else None,
    }


# ── Messages ───────────────────────────────────────────────────────────────


def box_enum(box: str) -> Any:
    from smartschool import BoxType

    return getattr(BoxType, (box or "INBOX").upper(), BoxType.INBOX)


def headers(ctx: Ctx, box: str = "INBOX") -> list[Any]:
    from smartschool import MessageHeaders

    box = (box or "INBOX").upper()
    return ctx.cached("headers", (box,), lambda: list(MessageHeaders(ctx.session, box_type=box_enum(box))), ttl=MSG_TTL)


def header_date(h: Any) -> datetime | None:
    d = getattr(h, "date", None)
    return local(d) if isinstance(d, datetime) else None


def header_view(h: Any) -> dict[str, Any]:
    d = header_date(h)
    return {
        "id": h.id,
        "from": getattr(h, "from_", None),
        "subject": getattr(h, "subject", None),
        "date": f"{d:%Y-%m-%d %H:%M}" if d else None,
        "unread": getattr(h, "unread", None) or None,
        "attachments": getattr(h, "attachment", 0) or None,
        "flag": getattr(h, "colored_flag", 0) or None,
    }


def message(ctx: Ctx, message_id: int, box: str = "INBOX") -> dict[str, Any]:
    """One message as a small dict with plain text (opening marks it read)."""
    def load() -> dict[str, Any]:
        from smartschool import Message

        m = Message(ctx.session, int(message_id), box_enum(box)).get()
        return {
            "id": m.id,
            "from": m.from_,
            "to": [str(x) for x in m.receivers or []],
            "cc": [str(x) for x in m.ccreceivers or []],
            "subject": m.subject,
            "date": f"{local(m.date):%Y-%m-%d %H:%M}" if isinstance(m.date, datetime) else str(m.date),
            "text": content.html_to_text(m.body)[:BODY_CHARS],
            "attachments": getattr(m, "attachment", 0) or 0,
            "can_reply": getattr(m, "can_reply", None),
        }

    return ctx.cached("message", (int(message_id), box.upper()), load, ttl=600)


def messages(ctx: Ctx, ids: list[int], box: str = "INBOX") -> list[dict[str, Any]]:
    return [m for _i, m, e in pmap(lambda i: message(ctx, i, box), ids) if e is None and m]


def attachments(ctx: Ctx, message_id: int) -> list[dict[str, Any]]:
    def load() -> list[dict[str, Any]]:
        from smartschool import Attachments

        return [
            {"file_id": srv._attachment_file_id(a), "name": a.name, "mime": a.mime, "size": a.size}
            for a in Attachments(ctx.session, msg_id=int(message_id))
        ]

    return ctx.cached("attachments", (int(message_id),), load, ttl=1800)


def people(ctx: Ctx, query: str) -> tuple[list[Any], list[Any]]:
    from smartschool import MessageComposerForm

    return ctx.cached(
        "people", (query.strip().lower(),),
        lambda: MessageComposerForm.create(session=ctx.session).search_users(query),
        ttl=1800,
    )


# ── Documents ──────────────────────────────────────────────────────────────


def doc_tree(ctx: Ctx, course: Any, max_folders: int = 25) -> list[dict[str, Any]]:
    from smartschool_mcp.extra_tools import _walk_documents

    return ctx.cached("doc_tree", (course.id, max_folders), lambda: list(_walk_documents(ctx.session, course, max_folders)))


def all_docs(ctx: Ctx, course: str | None = None, max_courses: int = 25, max_folders: int = 15) -> tuple[list[dict[str, Any]], list[str]]:
    """Every course's document entries (parallel per course) and the courses that failed."""
    courses = [find_course(ctx, course)] if course else nav_courses(ctx)[:max_courses]
    entries: list[dict[str, Any]] = []
    failed: list[str] = []
    for c, items, err in pmap(lambda c: doc_tree(ctx, c, max_folders), courses):
        if err is not None:
            failed.append(c.name)
        else:
            entries += items or []
    return entries, failed


def doc_text(ctx: Ctx, course: str, doc_id: int, folder_id: int | None = None) -> tuple[str, str]:
    """(name, text) of a course document; only the (capped) text is cached."""
    from smartschool_mcp import files, sources

    found = find_course(ctx, course)

    def load() -> tuple[str, str]:
        src = {"t": "course", "cid": found.id, "doc": int(doc_id), "folder": folder_id}
        name, mime, data = sources.fetch(ctx.session, src)
        text = files.extract_text(name, files.guess_mime(name, mime), data) or ""
        return name, text[:DOC_TEXT_CHARS]

    return cache.text_store.get_or_set((ctx.user, "doc_text", found.id, int(doc_id)), load)


def mydocs_tree(ctx: Ctx, max_folders: int = 40) -> list[dict[str, Any]]:
    def load() -> list[dict[str, Any]]:
        from smartschool import MyDocs, MyDocsFolder

        out: list[dict[str, Any]] = []
        pending: list[tuple[Any, str]] = [(MyDocs(ctx.session), "")]
        visited = 0
        while pending and visited < max_folders:
            folder, trail = pending.pop(0)
            visited += 1
            with contextlib.suppress(Exception):
                for item in folder.items:
                    path = f"{trail}/{item.name}".strip("/")
                    if isinstance(item, MyDocsFolder):
                        out.append({"kind": "folder", "id": item.id, "path": path})
                        pending.append((item, path))
                    else:
                        out.append({"kind": "file", "id": item.id, "path": path, "size_bytes": getattr(item, "size", None), "favourite": item.is_favourite or None})
        return out

    return ctx.cached("mydocs_tree", (max_folders,), load)


def intradesk_tree(ctx: Ctx, max_folders: int = 40) -> list[dict[str, Any]]:
    def load() -> list[dict[str, Any]]:
        from smartschool import Intradesk, IntradeskFolder

        out: list[dict[str, Any]] = []
        pending: list[tuple[Any, str]] = [(Intradesk(ctx.session), "")]
        visited = 0
        while pending and visited < max_folders:
            folder, trail = pending.pop(0)
            visited += 1
            with contextlib.suppress(Exception):
                for item in folder.items:
                    path = f"{trail}/{item.name}".strip("/")
                    if isinstance(item, IntradeskFolder):
                        out.append({"kind": "folder", "id": item.id, "path": path})
                        pending.append((item, path))
                    else:
                        out.append({"kind": "file", "id": item.id, "path": path})
        return out

    return ctx.cached("intradesk_tree", (max_folders,), load, ttl=1800)


# ── LVS, periods, reports ──────────────────────────────────────────────────


def periods(ctx: Ctx) -> list[Any]:
    from smartschool import Periods

    return ctx.cached("periods", (), lambda: list(Periods(ctx.session)), ttl=3600)


def reports(ctx: Ctx) -> list[Any]:
    from smartschool import Reports

    return ctx.cached("reports", (), lambda: list(Reports(ctx.session)), ttl=1800)


def absences(ctx: Ctx) -> list[Any]:
    from smartschool import StudentAbsences

    return ctx.cached("absences", (), lambda: sorted(StudentAbsences(ctx.session), key=lambda a: a.date, reverse=True), ttl=900)


def notes(ctx: Ctx) -> list[Any]:
    from smartschool import StudentNotes

    return ctx.cached(
        "notes", (),
        lambda: sorted((n for n in StudentNotes(ctx.session) if not n.private), key=lambda n: n.date, reverse=True),
        ttl=900,
    )


def lesson_hours(ctx: Ctx) -> list[Any]:
    from smartschool import SmartschoolHours

    return ctx.cached("hours", (), lambda: list(SmartschoolHours(ctx.session)), ttl=86400)
