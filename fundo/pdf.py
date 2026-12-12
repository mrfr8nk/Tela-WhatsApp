"""Fundo-branded PDFs (reportlab): navy/gold cover, clean body, page footer. Takes light markdown from the model."""
import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Frame, Image, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle

from . import theme
from .textclean import latex_to_unicode

ASSETS = Path(__file__).parent / "assets"
_FONT_DIRS = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", "/usr/share/fonts/TTF", "/Library/Fonts", "C:/Windows/Fonts"]
_fonts: dict | None = None


def fonts() -> dict:
    """-> {'r','b','i'} font names. DejaVu Sans when installed (full Unicode: ×, ², Greek), else built-in Helvetica."""
    global _fonts
    if _fonts:
        return _fonts
    for d in _FONT_DIRS:
        reg, bold, ital = Path(d) / "DejaVuSans.ttf", Path(d) / "DejaVuSans-Bold.ttf", Path(d) / "DejaVuSans-Oblique.ttf"
        if reg.is_file():
            pdfmetrics.registerFont(TTFont("FD", str(reg)))
            pdfmetrics.registerFont(TTFont("FD-B", str(bold if bold.is_file() else reg)))
            pdfmetrics.registerFont(TTFont("FD-I", str(ital if ital.is_file() else reg)))
            pdfmetrics.registerFontFamily("FD", normal="FD", bold="FD-B", italic="FD-I", boldItalic="FD-B")
            _fonts = {"r": "FD", "b": "FD-B", "i": "FD-I", "unicode": True}
            return _fonts
    _fonts = {"r": "Helvetica", "b": "Helvetica-Bold", "i": "Helvetica-Oblique", "unicode": False}
    return _fonts


def _safe(t: str) -> str:
    t = latex_to_unicode(t)
    if not fonts()["unicode"]:  # Helvetica only does latin-1
        t = t.encode("latin-1", "replace").decode("latin-1")
    return t


def _inline(t: str) -> str:
    t = escape(_safe(t))
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"`([^`]+)`", r"<font face='Courier'>\1</font>", t)
    return t


def styles() -> dict:
    f = fonts()
    ink = colors.HexColor(theme.INK)
    return {
        "body": ParagraphStyle("body", fontName=f["r"], fontSize=10.2, leading=15, textColor=ink, spaceAfter=5),
        "h1": ParagraphStyle("h1", fontName=f["b"], fontSize=16, leading=20, textColor=colors.HexColor(theme.NAVY), spaceBefore=12, spaceAfter=6),
        "h2": ParagraphStyle("h2", fontName=f["b"], fontSize=13, leading=17, textColor=colors.HexColor(theme.BLUE), spaceBefore=9, spaceAfter=4),
        "h3": ParagraphStyle("h3", fontName=f["b"], fontSize=11, leading=15, textColor=colors.HexColor(theme.BLUE), spaceBefore=6, spaceAfter=3),
        "li": ParagraphStyle("li", fontName=f["r"], fontSize=10.2, leading=14.5, textColor=ink, leftIndent=14, bulletIndent=3, spaceAfter=2),
        "cell": ParagraphStyle("cell", fontName=f["r"], fontSize=9, leading=12, textColor=ink),
        "cellb": ParagraphStyle("cellb", fontName=f["b"], fontSize=9, leading=12, textColor=colors.white),
        "cap": ParagraphStyle("cap", fontName=f["i"], fontSize=8.5, leading=11, textColor=colors.HexColor(theme.MUTED), alignment=TA_CENTER),
    }


def markdown_flow(text: str, st: dict | None = None) -> list:
    """Light markdown -> flowables: # headings, - bullets, 1. lists, | tables |, **bold**, blank-line paragraphs."""
    st = st or styles()
    out, para, lines = [], [], text.replace("\r", "").split("\n")

    def flush():
        if para:
            out.append(Paragraph(_inline(" ".join(para)), st["body"]))
            para.clear()

    i = 0
    while i < len(lines):
        ln = lines[i].rstrip()
        s = ln.strip()
        if not s:
            flush()
        elif re.match(r"^#{1,6}\s", s):
            flush()
            lvl = min(len(s) - len(s.lstrip("#")), 3)
            out.append(Paragraph(_inline(s.lstrip("#").strip()), st[f"h{lvl}"]))
        elif s.startswith("|") and s.count("|") >= 2:
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            i -= 1
            if rows:
                n = max(len(r) for r in rows)
                data = [[Paragraph(_inline(c), st["cellb"] if ri == 0 else st["cell"]) for c in r + [""] * (n - len(r))] for ri, r in enumerate(rows)]
                t = Table(data, repeatRows=1, hAlign="LEFT")
                t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(theme.NAVY)), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor(theme.LINE)),
                                       ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                       ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
                out += [t, Spacer(1, 6)]
        elif re.match(r"^[-*•]\s+", s):
            flush()
            out.append(Paragraph(_inline(re.sub(r"^[-*•]\s+", "", s)), st["li"], bulletText="•"))
        elif re.match(r"^\d+[.)]\s+", s):
            flush()
            num = re.match(r"^(\d+[.)])\s+", s).group(1)
            out.append(Paragraph(_inline(re.sub(r"^\d+[.)]\s+", "", s)), st["li"], bulletText=num))
        elif re.fullmatch(r"[-=_*]{3,}", s):
            flush()
            out.append(Spacer(1, 4))
        else:
            para.append(s)
        i += 1
    flush()
    return out


def build(path: Path, title: str, subtitle: str = "", meta: list[str] | None = None, body: list | str = "", cover_note: str = "",
          cover_image: Path | None = None) -> Path:
    """Write a branded PDF. `body` is markdown text or a list of (heading, markdown) sections. Returns the path."""
    f, st = fonts(), styles()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    navy, gold, sky = colors.HexColor(theme.NAVY), colors.HexColor(theme.GOLD), colors.HexColor(theme.SKY)
    W, H = A4

    def cover(c, d):
        c.saveState()
        c.setFillColor(navy)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        c.setFillColor(colors.HexColor(theme.BLUE))
        c.rect(0, H - 70 * mm, W, 70 * mm, stroke=0, fill=1)
        c.setFillColor(gold)
        c.rect(0, H - 71.5 * mm, W, 1.5 * mm, stroke=0, fill=1)
        c.setFillColor(gold)
        c.setFont(f["b"], 26)
        c.drawString(20 * mm, H - 35 * mm, theme.NAME.upper())
        c.setFillColor(sky)
        c.setFont(f["r"], 9.5)
        c.drawString(20 * mm, H - 44 * mm, "POWERED BY ARTIFICIAL INTELLIGENCE")
        c.drawString(20 * mm, H - 52 * mm, theme.TAGLINE)
        logo = ASSETS / "logo.png"
        if logo.is_file():
            try:
                c.drawImage(str(logo), W - 52 * mm, H - 60 * mm, 32 * mm, 32 * mm, mask="auto", preserveAspectRatio=True)
            except Exception:  # noqa: BLE001
                pass
        c.restoreState()

    def page(c, d):
        c.saveState()
        c.setStrokeColor(gold)
        c.setLineWidth(0.8)
        c.line(18 * mm, 14 * mm, W - 18 * mm, 14 * mm)
        c.setFont(f["r"], 8)
        c.setFillColor(colors.HexColor(theme.MUTED))
        c.drawString(18 * mm, 9.5 * mm, theme.FOOTER_PDF)
        c.drawRightString(W - 18 * mm, 9.5 * mm, f"Page {d.page - 1}")
        c.restoreState()

    doc = BaseDocTemplate(str(path), pagesize=A4, title=title, author=theme.NAME, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=20 * mm)
    cover_frame = Frame(20 * mm, 25 * mm, W - 40 * mm, H - 115 * mm, id="cover", showBoundary=0)
    body_frame = Frame(18 * mm, 20 * mm, W - 36 * mm, H - 38 * mm, id="body")
    doc.addPageTemplates([PageTemplate("cover", frames=[cover_frame], onPage=cover), PageTemplate("body", frames=[body_frame], onPage=page)])

    ts = ParagraphStyle("ct", fontName=f["b"], fontSize=24, leading=30, textColor=colors.white, spaceAfter=8)
    ss = ParagraphStyle("cs", fontName=f["r"], fontSize=12.5, leading=17, textColor=gold, spaceAfter=14)
    ms = ParagraphStyle("cm", fontName=f["r"], fontSize=10.5, leading=16, textColor=sky)
    flow = [Spacer(1, 8 * mm), Paragraph(escape(_safe(title)), ts)]
    if subtitle:
        flow.append(Paragraph(escape(_safe(subtitle)), ss))
    for m in meta or []:
        flow.append(Paragraph(escape(_safe(m)), ms))
    if cover_note:
        flow += [Spacer(1, 10 * mm), Paragraph(escape(_safe(cover_note)), ParagraphStyle("cn", parent=ms, fontSize=9, textColor=sky))]
    if cover_image and Path(cover_image).is_file():
        try:
            flow += [Spacer(1, 8 * mm), Image(str(cover_image), width=110 * mm, height=110 * mm, kind="proportional")]
        except Exception:  # noqa: BLE001
            pass
    from reportlab.platypus import NextPageTemplate
    flow += [NextPageTemplate("body"), PageBreak()]
    sections = body if isinstance(body, list) else [("", body)]
    for heading, md in sections:
        if heading:
            flow.append(Paragraph(_inline(heading), st["h1"]))
        flow += markdown_flow(md, st)
    doc.build(flow)
    return path
