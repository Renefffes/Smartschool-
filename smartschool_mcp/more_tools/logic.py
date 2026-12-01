"""Pure helpers for the v1.1 tools: grade math, schedule gaps, text tools.

Nothing here talks to Smartschool, so all of it is unit-tested directly.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any

# ── Output ───────────────────────────────────────────────────────────────────


def compact(value: Any) -> Any:
    """Drop ``None``, empty strings, lists and dicts (recursively); keep 0/False."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if str(k).startswith("_"):
                continue
            v = compact(v)
            if v is None or v == "" or v == [] or v == {}:
                continue
            out[k] = v
        return out
    if isinstance(value, (list, tuple)):
        return [compact(v) for v in value]
    if isinstance(value, float):
        return round(value, 2)
    return value


def page(items: list[Any], limit: int, offset: int = 0) -> dict[str, Any]:
    """Slice *items* and say whether more are left."""
    limit = max(0, int(limit))
    offset = max(0, int(offset))
    chunk = items[offset : offset + limit]
    return {
        "items": chunk,
        "total": len(items),
        "has_more": offset + limit < len(items),
    }


def short(text: str | None, limit: int = 160) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ── Grades ───────────────────────────────────────────────────────────────────


def usable(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows with points that count."""
    return [
        r for r in rows
        if r.get("percent") is not None and r.get("counts") is not False and r.get("total")
    ]


def weighted_average(rows: Iterable[dict[str, Any]]) -> float | None:
    """Points-weighted average %: sum(achieved) / sum(total)."""
    rs = usable(rows)
    total = sum(r["total"] for r in rs)
    return round(sum(r["achieved"] for r in rs) / total * 100, 1) if total else None


def plain_average(values: Iterable[float]) -> float | None:
    vals = list(values)
    return round(sum(vals) / len(vals), 1) if vals else None


def slope(values: list[float]) -> float | None:
    """Least-squares slope per step (percentage points per result)."""
    n = len(values)
    if n < 2:
        return None
    mean_x = (n - 1) / 2
    mean_y = sum(values) / n
    num = sum((i - mean_x) * (v - mean_y) for i, v in enumerate(values))
    den = sum((i - mean_x) ** 2 for i in range(n))
    return round(num / den, 2) if den else None


def trend_label(s: float | None) -> str:
    if s is None:
        return "te weinig punten"
    if s > 0.75:
        return "stijgend"
    if s < -0.75:
        return "dalend"
    return "stabiel"


def simulate(rows: list[dict[str, Any]], extra: list[tuple[float, float]]) -> dict[str, Any]:
    """Average now and after adding hypothetical (achieved, total) scores."""
    before = weighted_average(rows)
    fake = [
        {"percent": a / t * 100 if t else None, "achieved": a, "total": t, "counts": True}
        for a, t in extra
    ]
    after = weighted_average(list(rows) + fake)
    return {
        "current_percent": before,
        "new_percent": after,
        "change": round(after - before, 1) if after is not None and before is not None else None,
    }


def needed_points(rows: list[dict[str, Any]], target_percent: float, max_points: float) -> dict[str, Any]:
    rs = usable(rows)
    achieved = sum(r["achieved"] for r in rs)
    total = sum(r["total"] for r in rs)
    needed = target_percent / 100 * (total + max_points) - achieved
    return {
        "needed_points": round(max(needed, 0.0), 2),
        "out_of": max_points,
        "needed_percent": round(max(needed, 0.0) / max_points * 100, 1) if max_points else None,
        "possible": needed <= max_points,
    }


def distribution(percents: Iterable[float], bucket: int = 10) -> list[dict[str, Any]]:
    bucket = max(1, int(bucket))
    counts: Counter[int] = Counter()
    for p in percents:
        last = ((100 - 1) // bucket) * bucket  # 100% falls in the top bucket
        counts[max(0, min(int(p // bucket) * bucket, last))] += 1
    return [{"range": f"{b}-{min(b + bucket, 100)}%", "count": counts[b]} for b in sorted(counts)]


def pass_streak(rows: list[dict[str, Any]], threshold: float = 50) -> dict[str, Any]:
    """Current and longest run of results at or above *threshold* (oldest first input)."""
    current = longest = 0
    for r in rows:
        if r["percent"] >= threshold:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return {"current_streak": current, "longest_streak": longest}


def drop_lowest(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rs = usable(rows)
    if len(rs) < 2:
        return {"current_percent": weighted_average(rs), "without_lowest": None}
    lowest = min(rs, key=lambda r: r["percent"])
    rest = [r for r in rs if r is not lowest]
    return {
        "current_percent": weighted_average(rs),
        "without_lowest": weighted_average(rest),
        "dropped": {"name": lowest.get("name"), "percent": lowest["percent"]},
    }


def group_by(rows: Iterable[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        out[str(r.get(key) or "-")].append(r)
    return dict(out)


def course_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rs = sorted(usable(rows), key=lambda r: r.get("date") or "")
    pcts = [r["percent"] for r in rs]
    s = slope(pcts)
    return {
        "results": len(rows),
        "average_percent": weighted_average(rs),
        "median_percent": round(statistics.median(pcts), 1) if pcts else None,
        "best_percent": max(pcts) if pcts else None,
        "worst_percent": min(pcts) if pcts else None,
        "slope": s,
        "trend": trend_label(s),
        "points_lost": round(sum(r["total"] - r["achieved"] for r in rs), 1),
    }


def parse_number(text: Any) -> float | None:
    """First number in a text such as '12,5/20' or '62 %' (comma or dot)."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    m = re.search(r"-?\d+(?:[.,]\d+)?", str(text))
    return float(m.group(0).replace(",", ".")) if m else None


def parse_fraction(text: Any) -> float | None:
    """'12,5/20' -> 62.5 (percent); a bare number is returned as is."""
    if text is None:
        return None
    m = re.search(r"(-?\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)", str(text))
    if m:
        a, b = (float(x.replace(",", ".")) for x in m.groups())
        return round(a / b * 100, 1) if b else None
    return parse_number(text)


def convert_score(achieved: float, total: float, scale: float = 20) -> dict[str, Any]:
    if not total:
        raise ValueError("total moet groter zijn dan 0")
    pct = achieved / total * 100
    return {"percent": round(pct, 1), "on_scale": round(pct / 100 * scale, 2), "scale": scale, "passed": pct >= 50}


# ── Schedule ─────────────────────────────────────────────────────────────────


def merge_intervals(intervals: Iterable[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[tuple[datetime, datetime]] = []
    for start, end in sorted(intervals):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def gaps(
    busy: Iterable[tuple[datetime, datetime]],
    window_start: datetime,
    window_end: datetime,
    min_minutes: int = 0,
) -> list[tuple[datetime, datetime]]:
    """Free blocks of at least *min_minutes* inside a window."""
    free = []
    cursor = window_start
    for start, end in merge_intervals(busy):
        if end <= window_start or start >= window_end:
            continue
        if start > cursor:
            free.append((cursor, min(start, window_end)))
        cursor = max(cursor, end)
    if cursor < window_end:
        free.append((cursor, window_end))
    return [(a, b) for a, b in free if (b - a).total_seconds() / 60 >= min_minutes]


def minutes(a: datetime, b: datetime) -> int:
    return int((b - a).total_seconds() // 60)


def week_monday(d: date, offset_weeks: int = 0) -> date:
    return d - timedelta(days=d.weekday()) + timedelta(weeks=offset_weeks)


def slot_key(lesson: dict[str, Any]) -> tuple[int, str]:
    """(weekday, 'HH:MM-HH:MM') of a lesson with '_start'/'_end' datetimes."""
    return lesson["_start"].weekday(), f"{lesson['_start']:%H:%M}-{lesson['_end']:%H:%M}"


def diff_weeks(base: list[dict[str, Any]], other: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Lessons that differ between two weeks, compared per weekday and time slot."""
    def index(lessons: list[dict[str, Any]]) -> dict[tuple[int, str], str]:
        out: dict[tuple[int, str], str] = {}
        for lesson in lessons:
            out[slot_key(lesson)] = ", ".join(lesson.get("courses") or []) or lesson.get("name") or "?"
        return out

    a, b = index(base), index(other)
    days = ["ma", "di", "wo", "do", "vr", "za", "zo"]
    removed = [{"day": days[k[0]], "time": k[1], "course": a[k]} for k in sorted(a) if k not in b]
    added = [{"day": days[k[0]], "time": k[1], "course": b[k]} for k in sorted(b) if k not in a]
    changed = [
        {"day": days[k[0]], "time": k[1], "was": a[k], "now": b[k]}
        for k in sorted(a) if k in b and a[k] != b[k]
    ]
    return {"missing": removed, "extra": added, "changed": changed}


def school_days(start: date, end: date, off: set[date]) -> int:
    """Weekdays from *start* to *end* (inclusive) that are not in *off*."""
    n, d = 0, start
    while d <= end:
        if d.weekday() < 5 and d not in off:
            n += 1
        d += timedelta(days=1)
    return n


def load_score(tests: int, tasks: int) -> int:
    return tests * 3 + tasks


# ── Messages ─────────────────────────────────────────────────────────────────

_PREFIX_RE = re.compile(r"^\s*((re|antw|aw|fw|fwd|tr|doorst)\s*:\s*)+", re.I)


def thread_subject(subject: str | None) -> str:
    return _PREFIX_RE.sub("", subject or "").strip().lower()


_MONTHS = {
    "januari": 1, "februari": 2, "maart": 3, "april": 4, "mei": 5, "juni": 6, "juli": 7,
    "augustus": 8, "september": 9, "oktober": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mrt": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9,
    "sept": 9, "okt": 10, "nov": 11, "dec": 12,
}
_NUM_DATE_RE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b")
_WORD_DATE_RE = re.compile(r"\b(\d{1,2})\s+(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?\b(?:\s+(\d{4}))?", re.I)


def find_dates(text: str, today: date) -> list[dict[str, Any]]:
    """Dates mentioned in Dutch text ('14/12', '3 januari 2027'), with context."""
    hits: dict[str, dict[str, Any]] = {}

    def add(day: int, month: int, year: int | None, pos: int) -> None:
        y = year or today.year
        if y < 100:
            y += 2000
        try:
            d = date(y, month, day)
        except ValueError:
            return
        if year is None and d < today - timedelta(days=60):
            d = date(y + 1, month, day) if month <= 12 else d
        ctx = short(text[max(0, pos - 60) : pos + 60], 140)
        hits.setdefault(d.isoformat(), {"date": d.isoformat(), "context": ctx})

    for m in _NUM_DATE_RE.finditer(text):
        day, month = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12:
            add(day, month, int(m.group(3)) if m.group(3) else None, m.start())
    for m in _WORD_DATE_RE.finditer(text):
        add(int(m.group(1)), _MONTHS[m.group(2).lower()], int(m.group(3)) if m.group(3) else None, m.start())
    return sorted(hits.values(), key=lambda h: h["date"])


# ── Text (study material) ────────────────────────────────────────────────────

STOPWORDS = frozenset(
    """de het een en van in op te dat die is voor met zijn er niet aan als ook om door
    maar bij of uit dan over nog naar tot kan wordt worden werd deze dit wat zo al zich
    hun haar hij zij ze we wij je jij u ik mijn jouw onze uw was waren heeft hebben had
    meer veel wel geen toe na onder tussen zonder wanneer waar hoe welke wie elk elke
    alle ander andere eens zeer the and of to in is for on with as by an be this that are""".split()
)
_WORD_RE = re.compile(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'-]{2,}")


def words(text: str) -> list[str]:
    return _WORD_RE.findall(text or "")


def keywords(text: str, n: int = 20) -> list[dict[str, Any]]:
    counts = Counter(w.lower() for w in words(text) if w.lower() not in STOPWORDS and len(w) > 3)
    return [{"word": w, "count": c} for w, c in counts.most_common(n)]


def sentences(text: str) -> list[str]:
    flat = re.sub(r"[ \t]+", " ", text or "")
    parts = re.split(r"(?<=[.!?])\s+|\n{2,}|\n(?=[-•*\d])", flat)
    return [p.strip(" -•*\n") for p in parts if len(p.strip()) > 20]


def reading_minutes(text: str, wpm: int = 180) -> int:
    return max(1, round(len(words(text)) / wpm)) if text else 0


_HEADING_RE = re.compile(r"^\s*((\d+(\.\d+)*)[.)]?\s+\S.{0,80}|[A-ZÀ-Þ0-9][A-ZÀ-Þ0-9 ,:'-]{3,60}|(hoofdstuk|deel|les|thema|module)\s+\S.{0,70})\s*$", re.I)


def outline(text: str, limit: int = 60) -> list[str]:
    """Probable headings: numbered lines, ALL CAPS lines, 'Hoofdstuk ...'."""
    out = []
    for line in (text or "").splitlines():
        s = line.strip()
        if 3 < len(s) <= 90 and _HEADING_RE.match(s) and not s.endswith((",", ";")):
            if not out or out[-1] != s:
                out.append(s)
        if len(out) >= limit:
            break
    return out


_DEF_PATTERNS = [
    re.compile(r"^\s*[-•*]?\s*([^:\n]{2,60}?)\s*[:=–]\s+(.{8,300})$"),
    re.compile(r"^\s*(.{2,60}?)\s+(?:is|zijn|betekent|noemt men|heet|wordt genoemd)\s+(.{8,300})$", re.I),
]


def flashcards(text: str, n: int = 20) -> list[dict[str, str]]:
    """Term/definition pairs from lines like 'Term: uitleg' or 'X is ...'."""
    cards: list[dict[str, str]] = []
    seen: set[str] = set()
    candidates = [line for line in (text or "").splitlines() if line.strip()] + sentences(text)
    for line in candidates:
        for pat in _DEF_PATTERNS:
            m = pat.match(line.strip())
            if not m:
                continue
            term, definition = m.group(1).strip(" -•*"), m.group(2).strip()
            if len(term.split()) > 7 or term.lower() in seen or term.lower() in STOPWORDS:
                continue
            seen.add(term.lower())
            cards.append({"front": term, "back": short(definition, 240)})
            break
        if len(cards) >= n:
            break
    return cards


def cloze_questions(text: str, n: int = 10) -> list[dict[str, str]]:
    """Fill-in-the-blank questions: the rarest long keyword of a sentence is blanked."""
    sents = sentences(text)
    freq = Counter(w.lower() for w in words(text))
    out: list[dict[str, str]] = []
    used: set[str] = set()
    for s in sents:
        if not 40 <= len(s) <= 260:
            continue
        cands = [w for w in words(s) if len(w) > 5 and w.lower() not in STOPWORDS and w.lower() not in used]
        if not cands:
            continue
        answer = min(cands, key=lambda w: (freq[w.lower()] < 2, -len(w)))
        used.add(answer.lower())
        out.append({"question": re.sub(rf"\b{re.escape(answer)}\b", "_____", s, count=1), "answer": answer})
        if len(out) >= n:
            break
    return out


def key_sentences(text: str, n: int = 8) -> list[str]:
    """Sentences scored by keyword weight: a crude extractive summary."""
    sents = sentences(text)
    if not sents:
        return []
    freq = Counter(w.lower() for w in words(text) if w.lower() not in STOPWORDS)
    scored = []
    for i, s in enumerate(sents):
        ws = [w.lower() for w in words(s) if w.lower() not in STOPWORDS]
        if not ws:
            continue
        scored.append((sum(freq[w] for w in ws) / (len(ws) ** 0.5), i, s))
    best = sorted(sorted(scored, reverse=True)[:n], key=lambda t: t[1])
    return [short(s, 300) for _sc, _i, s in best]


def search_lines(text: str, query: str, context: int = 1, limit: int = 20) -> list[str]:
    lines = (text or "").splitlines()
    q = query.lower()
    out = []
    for i, line in enumerate(lines):
        if q in line.lower():
            chunk = " ".join(x.strip() for x in lines[max(0, i - context) : i + context + 1] if x.strip())
            out.append(short(chunk, 300))
            if len(out) >= limit:
                break
    return out


def study_minutes(description: str, attachments: int, is_exam: bool) -> int:
    """Heuristic study time: base 30 (test) / 15 (task) + text and attachments."""
    base = 30 if is_exam else 15
    return base + min(90, len(words(description)) // 4) + 15 * min(attachments, 4)
