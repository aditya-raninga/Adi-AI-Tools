"""Reads public web pages, politely (text hidden from people, a common place to plant instructions for AI tools, is left out): only the URLs you give (and, if you switch it on, the about, news, careers and leadership pages they
link to on the same site). Each site's robots.txt is respected, only web pages, text and PDFs are read, pages are kept small, and a
fetched page is reused for a few days rather than fetched again. Pages behind a login (LinkedIn and most social networks) can't be read:
paste what you need into your notes file instead. Nothing is ever posted or submitted."""
from __future__ import annotations

import hashlib
import html
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .models import Notes, Page

UA = "Account Research/1.0 (a personal research tool; reads public pages only)"
MAX_BYTES = 2_000_000
LOGIN_SITES = ("linkedin.com", "facebook.com", "instagram.com", "x.com", "twitter.com", "crunchbase.com", "glassdoor.com", "zoominfo.com", "apollo.io")
USEFUL = r"about|company|who-we-are|our-story|team|leadership|management|people|news|press|media|newsroom|blog|insights|careers|jobs|join|investors"


class _Reader(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form", "header", "aside", "template"}
    BLOCK = {"h1", "h2", "h3", "h4", "h5", "p", "li", "time", "blockquote", "td", "dt", "dd", "figcaption", "article", "section", "div"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title, self.description = "", ""
        self.blocks: List[Tuple[str, str]] = []
        self.links: List[Tuple[str, str]] = []
        self._skip, self._buf, self._tag, self._in_title, self._a = 0, [], "p", False, None
        self._hidden: List[List] = []  # [tag, depth] of elements hidden from people (display:none, hidden, aria-hidden)
        self.hidden_text = 0  # characters of hidden text left out (a common place to plant instructions aimed at AI tools)

    def _flush(self) -> None:
        t = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        dt, self._pending_dt = getattr(self, "_pending_dt", ""), ""
        if dt and self._tag == "time" and not re.search(r"(?:19|20)\d\d", t):
            t = (dt + " " + t).strip()
        if t and (self._tag == "li" or not self.blocks or self.blocks[-1][1] != t):  # list items may repeat (two openings for the same job)
            self.blocks.append((self._tag, t))
        self._buf = []

    VOID = {"br", "img", "meta", "link", "input", "hr", "source", "wbr", "area", "base", "col", "embed", "param", "track"}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self._hidden:
            if tag == self._hidden[-1][0] and tag not in self.VOID:
                self._hidden[-1][1] += 1
            return
        style = re.sub(r"\s+", "", (a.get("style") or "").lower())
        if tag not in self.VOID and ("hidden" in a or (a.get("aria-hidden") or "").lower() == "true"
                                     or "display:none" in style or "visibility:hidden" in style or "font-size:0" in style):
            self._flush()
            self._hidden.append([tag, 1])
            return
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "meta" and (a.get("name") or a.get("property") or "").lower() in ("description", "og:description") and not self.description:
            self.description = (a.get("content") or "").strip()
        elif tag == "a" and a.get("href"):
            self._a = [a["href"], ""]
        elif tag in self.BLOCK or tag == "br":
            self._flush()
            if tag != "br":
                self._tag = "time" if tag == "time" else tag
            if tag == "time" and a.get("datetime"):
                self._pending_dt = a["datetime"][:10]  # used only if the visible text has no date

    def handle_endtag(self, tag):
        if self._hidden:
            if tag == self._hidden[-1][0]:
                self._hidden[-1][1] -= 1
                if self._hidden[-1][1] == 0:
                    self._hidden.pop()
            return
        if tag in self.SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag == "title":
            self._in_title = False
        elif tag == "a" and self._a:
            self.links.append((self._a[0], re.sub(r"\s+", " ", self._a[1]).strip()))
            self._a = None
        elif tag in self.BLOCK:
            self._flush()
            self._tag = "p"

    def handle_data(self, data):
        if self._hidden:
            self.hidden_text += len(data.strip())
            return
        if self._a is not None:
            self._a[1] += data  # link text counts even in menus (that's where "About" and "News" live)
        if self._in_title:
            self.title += data
        elif not self._skip:
            self._buf.append(data)


def parse_html(raw: str, url: str) -> Tuple[str, str, List[Tuple[str, str]], List[Tuple[str, str]], int]:
    r = _Reader()
    r.feed(raw)
    r.close()
    r._flush()
    host = urllib.parse.urlparse(url).netloc
    links, seen = [], set()
    for href, label in r.links:
        full = urllib.parse.urljoin(url, href).split("#")[0]
        if urllib.parse.urlparse(full).netloc == host and full.startswith("http") and full not in seen:
            seen.add(full)
            links.append((full, label))
    blocks = [(t, x) for t, x in r.blocks if len(x) > 1]
    return html.unescape(r.title).strip(), r.description, blocks, links, r.hidden_text


def page_from(pid: str, url: str, raw: str, fetched: Optional[date], kind: str = "web") -> Page:
    if "<html" in raw[:2000].lower() or "<body" in raw[:5000].lower() or "<p" in raw[:5000].lower():
        title, desc, blocks, links, hidden = parse_html(raw, url)
    else:
        title, desc, links, hidden = "", "", [], 0
        blocks = [("p", re.sub(r"\s+", " ", x).strip()) for x in raw.splitlines() if x.strip()]
    p = Page(pid, url, title, "\n".join(x for _, x in blocks), fetched, desc, blocks, links, kind)
    p.hidden_chars = hidden
    return p


def needs_login(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower()
    return any(host == d or host.endswith("." + d) for d in LOGIN_SITES)


class Fetcher:
    """Fetches pages for one run: robots.txt checked once per site, a short pause between requests to the same site, and a cache."""

    def __init__(self, cache: Optional[Path], cache_days: int, as_of: date, offline: Optional[Path], notes: Notes):
        self.cache, self.cache_days, self.as_of, self.notes = cache, cache_days, as_of, notes
        self.robots: Dict[str, Optional[urllib.robotparser.RobotFileParser]] = {}
        self.last: Dict[str, float] = {}
        self.offline: Dict[str, dict] = {}
        self.offline_dir = offline
        if offline and (offline / "manifest.json").is_file():
            self.offline = json.loads((offline / "manifest.json").read_text(encoding="utf-8"))
        self.fetched = 0

    def allowed(self, url: str) -> bool:
        p = urllib.parse.urlparse(url)
        root = f"{p.scheme}://{p.netloc}"
        if root not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                req = urllib.request.Request(root + "/robots.txt", headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    rp.parse(resp.read(200_000).decode("utf-8", errors="replace").splitlines())
            except urllib.error.HTTPError as exc:
                rp = None if exc.code in (401, 403) else urllib.robotparser.RobotFileParser()  # no robots.txt: allowed; forbidden: treat as no
                if rp is not None:
                    rp.parse([])
            except Exception:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse([])
            self.robots[root] = rp
        rp = self.robots[root]
        return rp is not None and rp.can_fetch(UA, url)

    def get(self, url: str, pid: str) -> Optional[Page]:
        if url in self.offline:  # the demo's saved copy
            meta = self.offline[url]
            raw = (self.offline_dir / meta["file"]).read_text(encoding="utf-8")
            return page_from(pid, url, raw, date.fromisoformat(meta["fetched"]))
        if self.offline:
            return None  # demo mode: never goes online
        if needs_login(url):
            self.notes.add(f"{url} needs a login, so it can't be read. Copy what you need into your notes file for this company instead.")
            return None
        key = hashlib.sha1(url.encode()).hexdigest()[:20]
        cpath = self.cache / f"{key}.json" if self.cache else None
        if cpath and cpath.is_file():
            try:
                c = json.loads(cpath.read_text(encoding="utf-8"))
                when = date.fromisoformat(c["fetched"])
                if (self.as_of - when).days <= self.cache_days:
                    return page_from(pid, url, c["raw"], when)
            except (ValueError, KeyError):
                pass
        if not self.allowed(url):
            self.notes.add(f"{url}: the site asks tools like this one not to read that page (robots.txt), so it was skipped.")
            return None
        host = urllib.parse.urlparse(url).netloc
        wait = 1.5 - (time.time() - self.last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        self.last[host] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,text/plain,application/pdf;q=0.8"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                ctype = resp.headers.get("Content-Type", "").lower()
                data = resp.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            self.notes.add(f"{url} couldn't be read (HTTP {exc.code})" + (": it may need a login." if exc.code in (401, 403) else "."))
            return None
        except Exception as exc:
            self.notes.add(f"{url} couldn't be read: {exc}")
            return None
        self.fetched += 1
        if "pdf" in ctype or url.lower().endswith(".pdf"):
            try:
                from pypdf import PdfReader
                raw = "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(data[:MAX_BYTES])).pages[:30])
            except ImportError:
                self.notes.add(f"{url} is a PDF. To read PDFs, run  python3 -m pip install pypdf")
                return None
            except Exception as exc:
                self.notes.add(f"{url}: the PDF couldn't be read ({exc}).")
                return None
        elif "html" in ctype or "text" in ctype or not ctype or (b"<html" in data[:3000].lower() or b"<body" in data[:3000].lower()):
            # some servers label web pages wrongly (e.g. "application/octet-stream"): if it looks like HTML, read it as HTML
            charset = re.search(r"charset=([\w-]+)", ctype)
            raw = data[:MAX_BYTES].decode(charset.group(1) if charset else "utf-8", errors="replace")
        else:
            self.notes.add(f"{url} isn't a web page or a PDF ({ctype.split(';')[0]}), so it was skipped.")
            return None
        if len(data) > MAX_BYTES:
            self.notes.add(f"{url} is very large; only the first part was read.")
        if cpath:
            cpath.parent.mkdir(parents=True, exist_ok=True)
            cpath.write_text(json.dumps({"url": url, "fetched": self.as_of.isoformat(), "raw": raw}), encoding="utf-8")
        return page_from(pid, url, raw, self.as_of)


def useful_links(pages: List[Page], already: set, limit: int) -> List[str]:
    """Same-site links worth reading for a briefing: about, team, news, careers."""
    out = []
    for p in pages:
        for url, label in p.links:
            path = urllib.parse.urlparse(url).path.lower()
            if url in already or url in out or path.count("/") > 2:
                continue
            if re.search(USEFUL, path) or re.search(USEFUL, label.lower()):
                out.append(url)
    return out[:limit]


def news_search_url(company: str) -> str:
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": f'"{company}"', "hl": "en-US", "gl": "US", "ceid": "US:en"})


def rss_page(pid: str, raw: str, url: str, fetched: date) -> Page:
    """A news search result (RSS) as a page: one line per article, with its date."""
    items = re.findall(r"<item>(.*?)</item>", raw, re.S)
    lines = []
    for it in items[:25]:
        t = re.search(r"<title>(.*?)</title>", it, re.S)
        d = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
        if t:
            lines.append(("li", (html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", t.group(1))).strip() + (f" ({d.group(1).strip()[5:16]})" if d else ""))))
    return Page(pid, url, "News search", "\n".join(x for _, x in lines), fetched, "", lines, [], "news search")
