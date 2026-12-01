"""Fetch any Smartschool file from a small, serialisable description.

Every download tool and the ``/files/<token>`` link use the same
descriptions, so a link can fetch the file again later without anything
being stored on the server.

Kinds:
  {"t": "msg", "file": <file_id>, "name": ...}                 message attachment
  {"t": "planner", "et": <type>, "pid": <platform>, "eid": <element>, "aid": <attachment>}
  {"t": "course", "cid": <course id>, "doc": <doc id>, "folder": <folder id|None>}
  {"t": "mydocs", "id": <file id>, "rev": <revision id>}
  {"t": "intradesk", "id": <file id>}
  {"t": "report", "id": <report id>}
  {"t": "url", "path": <path on the school host>}               e.g. homepage image
  {"t": "ics", "days": n}                                       planner export
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from smartschool import FolderItem, InternetShortcut, Reports, Smartschool

_MAX_FOLDERS = 40


def fetch(session: Smartschool, src: dict[str, Any]) -> tuple[str, str | None, bytes]:
    kind = src.get("t")
    if kind == "msg":
        resp = session.get(f"/?module=Messages&file=download&fileID={int(src['file'])}&target=0")
        resp.raise_for_status()
        return src.get("name") or f"bijlage_{src['file']}", src.get("mime"), resp.content

    if kind == "planner":
        url = f"/planner/api/v1/{src['et']}/{int(src['pid'])}/{src['eid']}"
        resp = session.get(f"{url}/attachments/{src['aid']}/download")
        resp.raise_for_status()
        return src.get("name") or f"bijlage_{src['aid']}", src.get("mime"), resp.content

    if kind == "course":
        from smartschool_mcp.server import _document_folder, _find_course

        course = _find_course(session, str(src["cid"]))
        folder_id = src.get("folder")
        pending = [_document_folder(session, course, folder_id)]
        visited = 0
        while pending and visited < _MAX_FOLDERS:
            folder = pending.pop(0)
            visited += 1
            for item in folder.items:
                if isinstance(item, FolderItem):
                    if folder_id is None:
                        pending.append(item)
                elif item.id == int(src["doc"]) and not isinstance(item, InternetShortcut):
                    return item.filename, item.mime_type, item.download()
        raise LookupError(f"Document {src['doc']} niet gevonden in {course.name}")

    if kind == "mydocs":
        resp = session.get(f"/mydoc/api/v1/files/{src['id']}/revisions/{src['rev']}/download")
        resp.raise_for_status()
        return src.get("name") or "document", src.get("mime"), resp.content

    if kind == "intradesk":
        resp = session.get(f"/intradesk/api/v1/{session.platform_id}/files/{src['id']}/download")
        resp.raise_for_status()
        return src.get("name") or "intradesk", src.get("mime"), resp.content

    if kind == "report":
        for report in Reports(session):
            if str(report.id) == str(src["id"]):
                name = f"{report.name or 'rapport'}.pdf"
                return name, "application/pdf", report.download()
        raise LookupError(f"Rapport {src['id']} niet gevonden")

    if kind == "url":
        path = str(src["path"])
        if path.startswith("http"):
            base = session.create_url("/")
            if not path.startswith(base):
                raise ValueError("Alleen bestanden van je eigen Smartschool")
        resp = session.get(path)
        resp.raise_for_status()
        name = Path(unquote(urlparse(path).path)).name or "bestand"
        return name, resp.headers.get("Content-Type", "").split(";")[0] or None, resp.content

    if kind == "ics":
        from smartschool_mcp.extra_tools import build_ics

        return "smartschool-planner.ics", "text/calendar", build_ics(session, int(src.get("days", 60)))

    raise ValueError(f"Onbekend bestandstype {kind!r}")
