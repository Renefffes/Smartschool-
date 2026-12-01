"""v1.1 tools: document trees, statistics, study material from documents."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import PurePosixPath
from typing import Any

from smartschool_mcp.more_tools import data as d
from smartschool_mcp.more_tools import logic
from smartschool_mcp.more_tools.base import LOCAL, pure, run, tool

CAT = "Documenten & studiemateriaal"
MAX_TEXT_IN = 60_000  # text tools cut longer input here


def _ext(name: str | None) -> str:
    return PurePosixPath(name or "").suffix.lower().lstrip(".") or "?"


def _size_kb(e: dict[str, Any]) -> float:
    try:
        return float(str(e.get("size_kb") or 0).replace(",", "."))
    except ValueError:
        return 0.0


def _file_view(e: dict[str, Any]) -> dict[str, Any]:
    return {"course": e.get("course"), "course_id": e.get("course_id"), "folder": e.get("folder"), "name": e.get("name"), "doc_id": e.get("doc_id"), "modified": str(e.get("modified") or "")[:16] or None, "size_kb": e.get("size_kb")}


@tool(CAT)
def get_document_tree(course: str, max_folders: int = 25) -> dict[str, Any]:
    """All files and links of one course's Documenten, every folder walked (cached 5 min)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        c = d.find_course(ctx, course)
        tree = d.doc_tree(ctx, c, min(max_folders, 40))
        per: dict[str, list[str]] = defaultdict(list)
        for e in tree:
            per[e.get("folder") or "/"].append(f"{e.get('name')} (doc_id {e.get('doc_id')})" if e.get("kind") == "file" else f"{e.get('name')} → {e.get('url')}")
        return {"course": c.name, "course_id": c.id, "folders": dict(per), "files": sum(1 for e in tree if e.get("kind") == "file")}

    return run("Documentenboom mislukt", body)


@tool(CAT)
def get_document_stats(max_courses: int = 25) -> dict[str, Any]:
    """Per course: number of files, links, total size and file types (courses scanned in parallel)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        entries, failed = d.all_docs(ctx, None, max_courses)
        per: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in entries:
            per[e["course"]].append(e)
        out = []
        for c, es in sorted(per.items()):
            files_ = [e for e in es if e.get("kind") == "file"]
            out.append({"course": c, "files": len(files_), "links": len(es) - len(files_), "size_mb": round(sum(_size_kb(e) for e in files_) / 1024, 1), "types": dict(Counter(_ext(e["name"]) for e in files_).most_common(5))})
        return {"courses": out, "failed": failed}

    return run("Documentstatistiek mislukt", body)


@tool(CAT)
def find_documents_by_type(extension: str, course: str | None = None) -> dict[str, Any]:
    """Course documents of one file type, e.g. 'pdf', 'pptx', 'docx'."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        ext = extension.lower().lstrip(".")
        entries, _f = d.all_docs(ctx, course)
        hits = [_file_view(e) for e in entries if e.get("kind") == "file" and _ext(e["name"]) == ext]
        return {"extension": ext, "documents": hits[:60], "total": len(hits)}

    return run("Documenten per type mislukt", body)


@tool(CAT)
def get_largest_documents(n: int = 10) -> dict[str, Any]:
    """The biggest files in your course documents."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        entries, _f = d.all_docs(ctx)
        files_ = sorted((e for e in entries if e.get("kind") == "file"), key=lambda e: -_size_kb(e))
        return {"documents": [_file_view(e) for e in files_[:n]]}

    return run("Grootste documenten mislukt", body)


@tool(CAT)
def get_course_links(course: str | None = None) -> dict[str, Any]:
    """Every web link (snelkoppeling) stored in course Documenten."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        entries, _f = d.all_docs(ctx, course)
        links = [{"course": e["course"], "folder": e.get("folder"), "name": e["name"], "url": e.get("url")} for e in entries if e.get("kind") == "link"]
        return {"links": links[:80], "total": len(links)}

    return run("Vaklinks mislukt", body)


@tool(CAT)
def get_new_documents_by_course(days: int = 7) -> dict[str, Any]:
    """New or changed course files of the last N days, grouped per course."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        cutoff = (d.today() - timedelta(days=days)).isoformat()
        entries, _f = d.all_docs(ctx)
        per: dict[str, list[str]] = defaultdict(list)
        for e in entries:
            if e.get("kind") == "file" and str(e.get("modified") or "")[:10] >= cutoff:
                per[e["course"]].append(f"{e['name']} (doc_id {e['doc_id']}, {str(e['modified'])[:10]})")
        return {"days": days, "courses": [{"course": c, "files": v} for c, v in sorted(per.items())]}

    return run("Nieuwe documenten mislukt", body)


def _doc(ctx: d.Ctx, course: str, doc_id: int, folder_id: int | None) -> tuple[str, str]:
    name, text = d.doc_text(ctx, course, doc_id, folder_id)
    if not text.strip():
        raise ValueError(f"Geen tekst gevonden in {name} (scan of afbeelding?)")
    return name, text


@tool(CAT)
def get_document_outline(course: str, doc_id: int, folder_id: int | None = None) -> dict[str, Any]:
    """Headings/structure of a course document (PDF, Word, PowerPoint...)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        name, text = _doc(ctx, course, doc_id, folder_id)
        return {"document": name, "outline": logic.outline(text), "reading_minutes": logic.reading_minutes(text)}

    return run("Inhoudstafel mislukt", body)


@tool(CAT)
def make_flashcards(course: str, doc_id: int, n: int = 20, folder_id: int | None = None) -> dict[str, Any]:
    """Flashcards (term → uitleg) extracted from a course document's definitions."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        name, text = _doc(ctx, course, doc_id, folder_id)
        cards = logic.flashcards(text, n)
        return {"document": name, "flashcards": cards, "note": None if cards else "Geen definities gevonden; lees het document met read_course_document en maak zelf kaartjes."}

    return run("Flashcards maken mislukt", body)


@tool(CAT)
def make_practice_test(course: str, doc_id: int, n: int = 10, folder_id: int | None = None) -> dict[str, Any]:
    """Fill-in-the-blank practice questions (with answers) from a course document."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        name, text = _doc(ctx, course, doc_id, folder_id)
        return {"document": name, "questions": logic.cloze_questions(text, n), "tip": "Vraag ze één voor één; antwoorden pas tonen na het antwoord van de leerling."}

    return run("Oefentoets maken mislukt", body)


@tool(CAT)
def get_document_keywords(course: str, doc_id: int, n: int = 25, folder_id: int | None = None) -> dict[str, Any]:
    """Most important words of a course document (stopwords removed)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        name, text = _doc(ctx, course, doc_id, folder_id)
        return {"document": name, "keywords": logic.keywords(text, n)}

    return run("Kernwoorden mislukt", body)


@tool(CAT)
def search_in_document(course: str, doc_id: int, query: str, folder_id: int | None = None) -> dict[str, Any]:
    """Find a word or phrase inside a course document; returns matching passages."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        name, text = _doc(ctx, course, doc_id, folder_id)
        hits = logic.search_lines(text, query)
        return {"document": name, "query": query, "matches": hits, "total": len(hits)}

    return run("Zoeken in document mislukt", body)


@tool(CAT)
def estimate_reading_time(course: str, doc_id: int, folder_id: int | None = None) -> dict[str, Any]:
    """Words, reading time and suggested study time of a course document."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        name, text = _doc(ctx, course, doc_id, folder_id)
        mins = logic.reading_minutes(text)
        return {"document": name, "words": len(logic.words(text)), "reading_minutes": mins, "study_minutes": mins * 3}

    return run("Leestijd mislukt", body)


@tool(CAT)
def get_document_summary_material(course: str, doc_id: int, n: int = 8, folder_id: int | None = None) -> dict[str, Any]:
    """Raw material for a summary: outline, key sentences and keywords of a course document."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        name, text = _doc(ctx, course, doc_id, folder_id)
        return {"document": name, "outline": logic.outline(text, 25), "key_sentences": logic.key_sentences(text, n), "keywords": [k["word"] for k in logic.keywords(text, 15)]}

    return run("Samenvattingsmateriaal mislukt", body)


@tool(CAT)
def get_documents_for_test(element_id: str, days: int = 60) -> dict[str, Any]:
    """Course documents that probably belong to an upcoming test (element_id from get_upcoming_tests): name matches + newest files."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        test = next((t for t in d.tests(ctx, days) if t["id"] == str(element_id)), None)
        if test is None:
            raise LookupError(f"Toets {element_id} niet gevonden in de komende {days} dagen")
        course = test["courses"][0] if test["courses"] else None
        if not course:
            raise LookupError("Deze toets hoort bij geen vak")
        entries, _f = d.all_docs(ctx, course)
        files_ = [e for e in entries if e.get("kind") == "file"]
        terms = {w.lower() for w in logic.words(f"{test['name']} {test.get('description') or ''}") if len(w) > 3 and w.lower() not in logic.STOPWORDS}
        scored = sorted(((sum(1 for t in terms if t in (e["name"] + " " + (e.get("folder") or "")).lower()), e) for e in files_), key=lambda se: (se[0], str(se[1].get("modified"))), reverse=True)
        matches = [_file_view(e) for s, e in scored if s > 0][:15]
        newest = [_file_view(e) for e in sorted(files_, key=lambda e: str(e.get("modified")), reverse=True)[:5]]
        return {"test": d.item_view(test, 300), "matching_documents": matches, "newest_documents": newest}

    return run("Documenten voor toets mislukt", body)


@tool(CAT)
def search_my_documents(query: str) -> dict[str, Any]:
    """Search file and folder names in 'Mijn documenten' (all folders)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        hits = [e for e in d.mydocs_tree(ctx) if query.lower() in e["path"].lower()]
        return {"query": query, "results": hits[:50], "total": len(hits)}

    return run("Zoeken in Mijn documenten mislukt", body)


@tool(CAT)
def get_my_documents_tree() -> dict[str, Any]:
    """Every folder and file in 'Mijn documenten' as paths with ids."""
    return run("Mijn documenten-boom mislukt", lambda ctx: {"items": d.mydocs_tree(ctx)[:200]})


@tool(CAT)
def get_my_documents_stats() -> dict[str, Any]:
    """'Mijn documenten' totals: files, folders, size, types, favourites."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = d.mydocs_tree(ctx)
        files_ = [i for i in items if i["kind"] == "file"]
        return {"files": len(files_), "folders": len(items) - len(files_), "size_mb": round(sum(i.get("size_bytes") or 0 for i in files_) / 1_048_576, 1), "types": dict(Counter(_ext(i["path"]) for i in files_).most_common(8)), "favourites": [i["path"] for i in items if i.get("favourite")]}

    return run("Mijn documenten-statistiek mislukt", body)


@tool(CAT)
def search_intradesk(query: str) -> dict[str, Any]:
    """Search file and folder names in the school's Intradesk (all folders)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        hits = [e for e in d.intradesk_tree(ctx) if query.lower() in e["path"].lower()]
        return {"query": query, "results": hits[:50], "total": len(hits), "tip": "Download: download_intradesk_file(file_id=id)."}

    return run("Zoeken in Intradesk mislukt", body)


# ── Pure text tools (any text: pasted notes, a downloaded file's text) ─────


@tool(CAT, annotations=LOCAL)
def make_flashcards_from_text(text: str, n: int = 20) -> dict[str, Any]:
    """Flashcards (term → uitleg) from any text, e.g. notes or a file's text. No Smartschool call."""
    return pure("Flashcards mislukt", lambda: {"flashcards": logic.flashcards(text[:MAX_TEXT_IN], n)})


@tool(CAT, annotations=LOCAL)
def make_practice_test_from_text(text: str, n: int = 10) -> dict[str, Any]:
    """Fill-in-the-blank questions with answers from any text. No Smartschool call."""
    return pure("Oefentoets mislukt", lambda: {"questions": logic.cloze_questions(text[:MAX_TEXT_IN], n)})


@tool(CAT, annotations=LOCAL)
def summarize_text_structure(text: str) -> dict[str, Any]:
    """Outline, key sentences, keywords and reading time of any text. No Smartschool call."""
    def body() -> dict[str, Any]:
        t = text[:MAX_TEXT_IN]
        return {"outline": logic.outline(t, 25), "key_sentences": logic.key_sentences(t), "keywords": [k["word"] for k in logic.keywords(t, 15)], "reading_minutes": logic.reading_minutes(t)}

    return pure("Tekststructuur mislukt", body)
