"""Hand downloaded files to the AI agent itself.

The original server wrote downloads to ``~/Downloads/smartschool`` on the
machine running the server. Hosted on Vercel that is a throw-away disk the
agent can never see, so the file was effectively lost.

Now every download returns, in the tool result itself:

* the extracted **text** (PDF, Word, PowerPoint, Excel, OpenDocument, txt,
  csv, html, json, markdown, ...), so the agent can read it right away;
* images as an MCP **image** block, so a vision model can look at them;
* the raw file as an MCP **embedded resource** (base64) when it is small
  enough;
* a **download link** (``/files/<token>``) that works for one hour, so the
  user (or an agent with web access) can open the original file.

The link token is sealed (encrypted): it holds which file to fetch and the
Smartschool login needed to fetch it, and nothing is stored on the server.
"""

from __future__ import annotations

import base64
import io
import json
import mimetypes
import os
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from mcp.types import (
    BlobResourceContents,
    EmbeddedResource,
    ImageContent,
    TextContent,
    TextResourceContents,
)

from smartschool_mcp import crypto

# Vercel caps a function response at 4.5 MB; base64 adds a third.
MAX_INLINE_BYTES = int(os.environ.get("MCP_MAX_INLINE_BYTES", str(2_500_000)))
MAX_TEXT_CHARS = int(os.environ.get("MCP_MAX_TEXT_CHARS", "60000"))
LINK_TTL_SECONDS = int(os.environ.get("MCP_FILE_LINK_TTL", "3600"))

ContentList = list[TextContent | ImageContent | EmbeddedResource]

_TEXT_EXT = {
    ".txt", ".csv", ".md", ".json", ".xml", ".html", ".htm", ".py", ".js", ".css",
    ".java", ".c", ".cpp", ".ts", ".tsv", ".ini", ".yml", ".yaml", ".log", ".srt", ".tex",
}
_IMAGE_MIME = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def guess_mime(name: str, given: str | None = None) -> str:
    if given and "/" in given and given != "application/octet-stream":
        return given
    return mimetypes.guess_type(name)[0] or given or "application/octet-stream"


# ---------------------------------------------------------------------------
# Text extraction (pure python, no heavy dependencies)
# ---------------------------------------------------------------------------


def _xml_text(data: bytes, para_tags: tuple[str, ...], text_tag: str) -> str:
    root = ET.fromstring(data)
    out: list[str] = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == text_tag and el.text:
            out.append(el.text)
        elif tag in ("tab",):
            out.append("\t")
        elif tag in ("br", "cr"):
            out.append("\n")
        if tag in para_tags:
            out.append("\n")
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()


def _docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = [n for n in z.namelist() if re.match(r"word/(document|footnotes|endnotes)\.xml", n)]
        return "\n\n".join(_xml_text(z.read(n), ("p",), "t") for n in sorted(parts))


def _pptx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        slides = sorted(
            (n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
            key=lambda n: int(re.findall(r"\d+", n)[-1]),
        )
        return "\n\n".join(
            f"--- Dia {i} ---\n" + _xml_text(z.read(n), ("p",), "t")
            for i, n in enumerate(slides, 1)
        )


def _xlsx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.iter():
                if si.tag.endswith("}si"):
                    shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
        out = []
        sheets = sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        for n in sheets:
            out.append(f"--- {Path(n).stem} ---")
            root = ET.fromstring(z.read(n))
            for row in root.iter():
                if not row.tag.endswith("}row"):
                    continue
                cells = []
                for c in row:
                    if not c.tag.endswith("}c"):
                        continue
                    v = next((x.text for x in c if x.tag.endswith("}v")), None)
                    is_ = next((x for x in c if x.tag.endswith("}is")), None)
                    if c.get("t") == "s" and v is not None:
                        v = shared[int(v)] if int(v) < len(shared) else v
                    elif is_ is not None:
                        v = "".join(t.text or "" for t in is_.iter() if t.tag.endswith("}t"))
                    cells.append(v or "")
                if any(cells):
                    out.append("\t".join(cells))
        return "\n".join(out)


def _odf_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return _xml_text(z.read("content.xml"), ("p", "h"), "span") or _xml_text(
            z.read("content.xml"), ("p", "h"), "p"
        )


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = []
    for i, page in enumerate(reader.pages, 1):
        try:
            pages.append(f"--- Pagina {i} ---\n{page.extract_text() or ''}")
        except Exception:
            pages.append(f"--- Pagina {i} --- (onleesbaar)")
        if sum(len(p) for p in pages) > MAX_TEXT_CHARS:
            break
    return "\n".join(pages)


def _html_text(data: bytes) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return re.sub(r"\n{3,}", "\n\n", soup.get_text("\n")).strip()


def extract_text(name: str, mime: str, data: bytes) -> str | None:
    """Readable text of a file, or ``None`` when it has none we can read."""
    ext = Path(name).suffix.lower()
    try:
        if ext == ".pdf" or mime == "application/pdf":
            return _pdf_text(data)
        if ext in (".docx", ".docm", ".dotx"):
            return _docx_text(data)
        if ext in (".pptx", ".ppsx"):
            return _pptx_text(data)
        if ext in (".xlsx", ".xlsm"):
            return _xlsx_text(data)
        if ext in (".odt", ".odp", ".ods"):
            return _odf_text(data)
        if ext in (".html", ".htm") or mime == "text/html":
            return _html_text(data)
        if ext in _TEXT_EXT or mime.startswith("text/") or mime in ("application/json",):
            for enc in ("utf-8", "utf-16", "cp1252", "latin-1"):
                try:
                    return data.decode(enc)
                except UnicodeDecodeError:
                    continue
    except Exception as exc:
        return f"(tekst kon niet gelezen worden: {type(exc).__name__})"
    return None


# ---------------------------------------------------------------------------
# Download links
# ---------------------------------------------------------------------------


def _base_url() -> str | None:
    url = os.environ.get("MCP_ISSUER_URL") or os.environ.get("MCP_PUBLIC_URL")
    if not url and os.environ.get("VERCEL_PROJECT_PRODUCTION_URL"):
        url = "https://" + os.environ["VERCEL_PROJECT_PRODUCTION_URL"]
    if not url and os.environ.get("RENDER_EXTERNAL_URL"):
        url = os.environ["RENDER_EXTERNAL_URL"]
    return url.rstrip("/") if url else None


def make_link(source: dict[str, Any], creds: dict[str, str] | None, name: str) -> str | None:
    """A one-hour link that streams *source* again from Smartschool."""
    base = _base_url()
    if not base:
        return None
    try:
        token = crypto.seal("file", {"src": source, "creds": creds, "name": name}, LINK_TTL_SECONDS)
    except crypto.SecretKeyMissing:
        return None
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:80] or "bestand"
    return f"{base}/files/{token}/{safe}"


def open_link_token(token: str) -> dict[str, Any] | None:
    return crypto.unseal("file", token)


def file_token_from(value: str) -> str:
    """Accept a full download link or a bare token."""
    m = re.search(r"/files/(ss1\.[A-Za-z0-9_-]+)", value or "")
    return m.group(1) if m else (value or "").strip()


# ---------------------------------------------------------------------------
# Tool result
# ---------------------------------------------------------------------------


def save_locally(data: bytes, name: str, save_path: str | None) -> str:
    """Save under *save_path* (local/stdio use); never overwrites."""
    folder = Path(save_path) if save_path else Path.home() / "Downloads" / "smartschool"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (Path(name).name or "download")
    stem, n = target.stem, 1
    while target.exists():
        target = folder / f"{stem} ({n}){target.suffix}"
        n += 1
    target.write_bytes(data)
    return str(target)


def deliver(
    data: bytes,
    name: str,
    mime: str | None = None,
    *,
    source: dict[str, Any] | None = None,
    creds: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
    include_file: bool = True,
    include_text: bool = True,
    save_path: str | None = None,
) -> ContentList:
    """Turn downloaded bytes into content the agent can read directly."""
    name = Path(name).name or "bestand"
    mime = guess_mime(name, mime)
    info: dict[str, Any] = {
        "name": name,
        "mime_type": mime,
        "size_bytes": len(data),
        **(extra or {}),
    }
    link = make_link(source, creds, name) if source else None
    if link:
        info["download_url"] = link
        info["download_url_valid_minutes"] = LINK_TTL_SECONDS // 60
        info["file_token"] = file_token_from(link)
    if save_path or os.environ.get("SMARTSCHOOL_SAVE_DOWNLOADS"):
        try:
            info["saved_to"] = save_locally(data, name, save_path)
        except OSError as exc:
            info["save_error"] = str(exc)

    blocks: ContentList = []
    text = extract_text(name, mime, data) if include_text else None
    if text is not None:
        info["text_chars"] = len(text)
        if len(text) > MAX_TEXT_CHARS:
            info["text_truncated"] = True
            text = text[:MAX_TEXT_CHARS] + "\n…(ingekort)"
    blocks.append(TextContent(type="text", text=json.dumps(info, ensure_ascii=False, indent=2)))
    if text:
        blocks.append(TextContent(type="text", text=f"=== Inhoud van {name} ===\n{text}"))

    uri = f"smartschool://file/{name}"
    if mime in _IMAGE_MIME and len(data) <= MAX_INLINE_BYTES:
        blocks.append(ImageContent(type="image", data=base64.b64encode(data).decode(), mime_type=mime))
    elif include_file and len(data) <= MAX_INLINE_BYTES and text is None:
        blocks.append(
            EmbeddedResource(
                type="resource",
                resource=BlobResourceContents(
                    uri=uri, mime_type=mime, blob=base64.b64encode(data).decode()
                ),
            )
        )
    elif include_file and text and mime.startswith("text/"):
        blocks.append(
            EmbeddedResource(
                type="resource",
                resource=TextResourceContents(uri=uri, mime_type=mime, text=text),
            )
        )
    return blocks


def error_blocks(message: str) -> ContentList:
    return [TextContent(type="text", text=json.dumps({"error": message}, ensure_ascii=False))]


def decode_upload(content_base64: str | None, text: str | None) -> bytes:
    """Bytes of a file the agent wants to upload (base64 or plain text)."""
    if content_base64:
        raw = content_base64.split(",", 1)[1] if content_base64.startswith("data:") else content_base64
        return base64.b64decode(raw + "=" * (-len(raw) % 4))
    if text is not None:
        return text.encode("utf-8")
    raise ValueError("Geef content_base64 of text mee")
