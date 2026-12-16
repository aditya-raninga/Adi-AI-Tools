"""Reads contracts: Word, PDF, text, Markdown or HTML files from a folder, or a Notion or Confluence page (all read-only),
or your own connectors. In Word files with tracked changes, deleted text is left out and inserted text is kept, as it would read if
the changes were accepted."""
from __future__ import annotations

import base64
import html
import importlib.util
import io
import json
import os
import re
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Dict, List, Optional
from xml.etree import ElementTree

from .models import Doc, Notes

DOC_TYPES = (".docx", ".pdf", ".txt", ".md", ".markdown", ".html", ".htm")
MAX_CHARS = 150_000
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
NOTION_VERSION = "2022-06-28"


def strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text or "")
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "- ", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines() if line.strip())


def docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = ElementTree.fromstring(z.read("word/document.xml"))
    lines = []
    for p in root.iter(f"{W}p"):
        text = "".join(t.text or "" for t in p.iter(f"{W}t")).lstrip("•\t ")
        if not text.strip():
            continue
        style = p.find(f"{W}pPr/{W}pStyle")
        sid = (style.get(f"{W}val") if style is not None else "") or ""
        if sid.lower().startswith(("heading", "title")):
            text = "## " + text
        elif p.find(f"{W}pPr/{W}numPr") is not None or sid.lower().startswith("list"):
            text = "- " + text
        lines.append(text)
    return "\n".join(lines)


def text_from_bytes(name: str, data: bytes, notes: Notes) -> str:
    kind = Path(name).suffix.lower().lstrip(".")
    try:
        if kind == "docx":
            return docx_text(data)
        if kind == "pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                notes.add(f"{name} is a PDF. To read PDFs, run  python3 -m pip install pypdf  (or save the contract as Word).")
                return ""
            return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(data)).pages)
        text = data.decode("utf-8", errors="replace")
        if kind in ("vtt", "srt"):  # meeting transcripts: keep who said what, drop the timings
            lines = [l.strip() for l in text.splitlines()]
            return "\n".join(re.sub(r"^<v ([^>]+)>", r"\1: ", l).replace("</v>", "") for l in lines
                             if l and l != "WEBVTT" and "-->" not in l and not l.isdigit())
        return strip_html(text) if kind in ("html", "htm") else text
    except Exception as exc:
        notes.add(f"Could not read {name}: {exc}")
        return ""


def read_files(paths: List[Path], notes: Notes) -> List[Doc]:
    out = []
    for p in paths:
        if p.name.startswith((".", "~$")) or p.is_dir() or p.is_symlink():
            continue
        if p.suffix.lower() not in DOC_TYPES:
            notes.add(f"Skipped {p.name}: use Word (.docx), PDF, text, Markdown or HTML.")
            continue
        try:
            text = text_from_bytes(p.name, p.read_bytes(), notes)
        except OSError as exc:
            notes.add(f"Could not open {p.name}: {exc}")
            continue
        if text.strip():
            out.append(Doc(p.stem, text.strip(), p.name))
        elif not any(p.name in n for n in notes.items):
            notes.add(f"{p.name} contained no readable text." + (" It may be a scanned image: export it from the original as Word or a text PDF, "
                                                                 "or run it through OCR first." if p.suffix.lower() == ".pdf" else ""))
    return out


def read_folder(folder: Optional[Path], notes: Notes) -> List[Doc]:
    if not folder or not folder.is_dir():
        return []
    return read_files(sorted(folder.iterdir()), notes)


# --------------------------------------------------------------------------- Notion and Confluence (read-only)

def _get(url: str, headers: Dict[str, str]) -> dict:
    req = urllib.request.Request(url, headers={**headers, "Accept": "application/json", "User-Agent": "Contract Guard (read-only)"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())


def notion_page_id(link: str) -> str:
    m = re.findall(r"[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", (link or "").lower())
    return m[-1].replace("-", "") if m else ""


def notion_text_from_blocks(blocks: List[dict]) -> List[str]:
    lines = []
    for b in blocks:
        body = b.get(b.get("type", ""), {}) or {}
        text = "".join(t.get("plain_text", "") for t in body.get("rich_text", []) or [])
        if text.strip():
            prefix = {"heading_1": "# ", "heading_2": "## ", "heading_3": "### ", "bulleted_list_item": "- ", "numbered_list_item": "- "}.get(b.get("type"), "")
            lines.append(prefix + text)
    return lines


def load_notion(token: str, links: List[str], notes: Notes) -> List[Doc]:
    if links and not token:
        notes.add("Notion pages are listed in settings.ini, but NOTION_TOKEN is missing from .env.")
        return []
    out = []
    headers = {"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION}
    for link in links:
        pid = notion_page_id(link)
        if not pid:
            notes.add(f"This Notion link doesn't contain a page ID: {link}. Copy it from Notion (Share > Copy link).")
            continue
        try:
            page = _get(f"https://api.notion.com/v1/pages/{pid}", headers)
            title = next(("".join(t.get("plain_text", "") for t in p.get("title", [])) for p in (page.get("properties") or {}).values()
                          if p.get("type") == "title"), "") or "Notion page"
            lines: List[str] = []

            def walk(block_id: str, depth: int) -> None:
                cursor = None
                for _ in range(40):
                    resp = _get(f"https://api.notion.com/v1/blocks/{block_id}/children?page_size=100" + (f"&start_cursor={cursor}" if cursor else ""), headers)
                    results = resp.get("results", [])
                    lines.extend(notion_text_from_blocks(results))
                    if depth < 3:
                        for b in results:
                            if b.get("has_children") and b.get("type") != "child_page":
                                walk(b["id"], depth + 1)
                    cursor = resp.get("next_cursor")
                    if not resp.get("has_more"):
                        break

            walk(pid, 0)
            if lines:
                out.append(Doc(title, "\n".join(lines), "Notion"))
        except urllib.error.HTTPError as exc:
            notes.add("Notion refused the request. In Notion, open the page, choose ... > Connections, and add your integration."
                      if exc.code in (401, 403, 404) else f"Could not read {link} from Notion: HTTP {exc.code}")
        except Exception as exc:
            notes.add(f"Could not read {link} from Notion: {exc}")
    return out


def load_confluence(env: Dict[str, str], links: List[str], notes: Notes) -> List[Doc]:
    if not links:
        return []
    site, email, token = env.get("CONFLUENCE_SITE", "").rstrip("/"), env.get("CONFLUENCE_EMAIL", ""), env.get("CONFLUENCE_API_TOKEN", "")
    if not (site and email and token):
        notes.add("Confluence pages are listed in settings.ini, but CONFLUENCE_SITE, CONFLUENCE_EMAIL or CONFLUENCE_API_TOKEN is missing from .env.")
        return []
    if not site.startswith("http"):
        site = "https://" + site
    auth = base64.b64encode(f"{email}:{token}".encode()).decode()
    out = []
    for link in links:
        m = re.search(r"/pages/(\d+)|pageId=(\d+)", link or "")
        if not m:
            notes.add(f"This Confluence link doesn't contain a page ID: {link}. Copy the page's address from your browser.")
            continue
        try:
            page = _get(f"{site}/wiki/api/v2/pages/{m.group(1) or m.group(2)}?body-format=storage", {"Authorization": f"Basic {auth}"})
            text = strip_html(((page.get("body") or {}).get("storage") or {}).get("value", ""))
            if text:
                out.append(Doc(page.get("title", "Confluence page"), text, "Confluence"))
        except urllib.error.HTTPError as exc:
            notes.add("Confluence refused the request. Check the email and API token in .env, and that your account can view the page."
                      if exc.code in (401, 403, 404) else f"Could not read {link} from Confluence: HTTP {exc.code}")
        except Exception as exc:
            notes.add(f"Could not read {link} from Confluence: {exc}")
    return out


# --------------------------------------------------------------------------- your own connectors

def load_custom(names: List[str], folder: Path, settings: Dict[str, str], env: Dict[str, str], notes: Notes) -> List[Doc]:
    """Runs connectors/<name>.py, whose fetch_documents(settings, env) returns a list of {"title", "text"}."""
    out = []
    for name in names:
        path = folder / f"{name}.py"
        if not path.is_file():
            notes.add(f"Connector '{name}' is listed in settings.ini but {path.name} is not in the connectors folder.")
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"connector_{name}", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)  # type: ignore[union-attr]
            for r in mod.fetch_documents(settings, env) or []:
                if isinstance(r, dict) and str(r.get("text", "")).strip():
                    out.append(Doc(str(r.get("title") or name), str(r["text"]).strip(), name))
        except Exception as exc:
            notes.add(f"Connector '{name}' failed: {exc}")
    return out


def cap(docs: List[Doc], notes: Notes) -> List[Doc]:
    out = []
    for d in docs:
        if len(d.text) > MAX_CHARS:
            notes.add(f"{d.title} is very long; only the first {MAX_CHARS:,} characters were reviewed. Check the rest by hand.")
            d = Doc(d.title, d.text[:MAX_CHARS], d.source)
        out.append(d)
    return out


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[‘’“”]", "'", s or "").replace('"', "'").replace("–", "-").replace("—", "-")).strip().lower()


def quote_in(quote: str, text: str) -> bool:
    """True if the quote really appears in the text (ignoring spacing, case and curly quotes)."""
    q = norm(quote).rstrip(".…")
    return len(q) >= 8 and q in norm(text)
