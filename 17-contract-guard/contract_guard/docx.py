"""Writes simple Word documents (.docx) with no extra installs: headings, paragraphs, bullets, tables and page breaks.
Word, Google Docs, Pages and LibreOffice all open them.

Redlines are real tracked changes: deleted words are wrapped in <w:del> (with <w:delText>) and proposed words in <w:ins>, each with
an author, a date and an id, so Word's Review tab can accept or reject them one by one."""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import List, Optional, Sequence, Tuple, Union
from xml.sax.saxutils import escape

Run = Union[str, Tuple[str, str]]  # plain text, or (text, format): b bold, i italic, D a tracked deletion, I a tracked insertion

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""
RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""
NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _style(sid: str, name: str, size: int, bold: bool = True, before: int = 240, after: int = 80, color: str = "1B1D21") -> str:
    return (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
            f'<w:pPr><w:keepNext/><w:spacing w:before="{before}" w:after="{after}"/><w:outlineLvl w:val="{0 if sid == "Title" else int(sid[-1]) - 1}"/></w:pPr>'
            f'<w:rPr>{"<w:b/>" if bold else ""}<w:color w:val="{color}"/><w:sz w:val="{size}"/></w:rPr></w:style>')


STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {NS}>'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="21"/></w:rPr></w:rPrDefault>'
          '<w:pPrDefault><w:pPr><w:spacing w:after="100" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          + _style("Title", "Title", 40, before=0, after=120) + _style("Heading1", "heading 1", 30, before=360, after=120)
          + _style("Heading2", "heading 2", 24, before=240, after=80) + _style("Heading3", "heading 3", 21, before=160, after=60, color="2F5BD3")
          + '<w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/><w:basedOn w:val="Normal"/>'
            '<w:pPr><w:spacing w:after="40"/><w:ind w:left="360" w:hanging="240"/></w:pPr></w:style>'
          + '<w:style w:type="paragraph" w:styleId="Small"><w:name w:val="Small"/><w:basedOn w:val="Normal"/><w:rPr><w:color w:val="5C6370"/><w:sz w:val="18"/></w:rPr></w:style>'
          + '</w:styles>')


def _runs(runs: Sequence[Run], size: Optional[int] = None, track: Optional[dict] = None) -> str:
    """Runs of text. With `track` ({"author", "date", "ids"}), D and I runs become tracked deletions and insertions."""
    out = []
    for r in runs:
        text, fmt = (r, "") if isinstance(r, str) else r
        if text == "":
            continue
        props = ("<w:b/>" if "b" in fmt else "") + ("<w:i/>" if "i" in fmt else "") + (f'<w:sz w:val="{size}"/>' if size else "")
        deleted = "D" in fmt
        tag = "w:delText" if deleted else "w:t"
        parts = str(text).split("\n")
        body = '<w:br/>'.join(f'<{tag} xml:space="preserve">{escape(p)}</{tag}>' for p in parts)
        run = f"<w:r>{f'<w:rPr>{props}</w:rPr>' if props else ''}{body}</w:r>"
        if ("D" in fmt or "I" in fmt) and track is not None:
            track["ids"] += 1
            kind = "w:del" if deleted else "w:ins"
            run = f'<{kind} w:id="{track["ids"]}" w:author="{escape(track["author"])}" w:date="{track["date"]}">{run}</{kind}>'
        out.append(run)
    return "".join(out)


class Docx:
    def __init__(self, landscape: bool = False, author: str = "Contract Guard", date: str = "2026-01-01T00:00:00Z") -> None:
        self.body: List[str] = []
        self.landscape = landscape
        self.track = {"author": author, "date": date, "ids": 0}  # tracked changes: who, when, and a running id

    def _p(self, runs: Sequence[Run], style: str = "", size: Optional[int] = None, extra: str = "") -> None:
        ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + extra
        self.body.append(f"<w:p>{f'<w:pPr>{ppr}</w:pPr>' if ppr else ''}{_runs(runs, size, self.track)}</w:p>")

    def title(self, text: str) -> None:
        self._p([text], "Title")

    def heading(self, text: str, level: int = 1) -> None:
        self._p([text], f"Heading{level}")

    def para(self, *runs: Run, small: bool = False) -> None:
        self._p(runs or [""], "Small" if small else "")

    def bullet(self, *runs: Run) -> None:
        self._p([("•\t", "")] + list(runs), "ListBullet", extra='<w:tabs><w:tab w:val="left" w:pos="360"/></w:tabs>')

    def page_break(self) -> None:
        self.body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')

    def table(self, rows: List[List[Union[str, Sequence[Run]]]], widths: Optional[List[int]] = None, header: bool = True, size: int = 18) -> None:
        """widths in twentieths of a point (a 16 cm column is about 9000)."""
        n = max(len(r) for r in rows) if rows else 0
        if not n:
            return
        widths = widths or [int((15000 if self.landscape else 9600) / n)] * n
        border = "".join(f'<w:{b} w:val="single" w:sz="4" w:space="0" w:color="C9CCD1"/>' for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
        xml = [f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblBorders>{border}</w:tblBorders>'
               '<w:tblCellMar><w:top w:w="40" w:type="dxa"/><w:left w:w="80" w:type="dxa"/><w:bottom w:w="40" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar>'
               '</w:tblPr><w:tblGrid>' + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"]
        for i, row in enumerate(rows):
            head = header and i == 0
            xml.append("<w:tr>" + ('<w:trPr><w:tblHeader/></w:trPr>' if head else ""))
            for j in range(n):
                cell = row[j] if j < len(row) else ""
                runs = [(cell, "b")] if head and isinstance(cell, str) else ([cell] if isinstance(cell, str) else list(cell))
                shade = '<w:shd w:val="clear" w:color="auto" w:fill="EEF0F3"/>' if head else ""
                xml.append(f'<w:tc><w:tcPr><w:tcW w:w="{widths[j]}" w:type="dxa"/>{shade}</w:tcPr><w:p><w:pPr><w:spacing w:after="0"/></w:pPr>'
                           f'{_runs(runs, size, self.track)}</w:p></w:tc>')
            xml.append("</w:tr>")
        xml.append("</w:tbl>")
        self.body.append("".join(xml))
        self._p([""])

    def save(self, path: Path) -> None:
        w, h = (16838, 11906) if self.landscape else (11906, 16838)  # A4
        sect = (f'<w:sectPr><w:pgSz w:w="{w}" w:h="{h}"{" w:orient=" + chr(34) + "landscape" + chr(34) if self.landscape else ""}/>'
                '<w:pgMar w:top="1000" w:right="1000" w:bottom="1000" w:left="1000" w:header="500" w:footer="500" w:gutter="0"/></w:sectPr>')
        doc = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{"".join(self.body)}{sect}</w:body></w:document>'
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in (("[Content_Types].xml", CONTENT_TYPES), ("_rels/.rels", RELS), ("word/_rels/document.xml.rels", DOC_RELS),
                               ("word/styles.xml", STYLES), ("word/document.xml", doc)):
                zinfo = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))  # fixed date: the same input gives the same file
                zinfo.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zinfo, data)
