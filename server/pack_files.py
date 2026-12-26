"""Office output for the approved pack. All text is ordinary text, never active content."""
import unicodedata
from io import BytesIO
from textwrap import wrap

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from pptx import Presentation
from pptx.dml.color import RGBColor as SlideRGB
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.util import Inches, Pt as SlidePt

from server.tools.checks import METHOD_LABEL, text

NAVY, INK, TEAL, SLATE = "102C3F", "213C4E", "006858", "486074"
PAPER, MINT = "F4F8F7", "88E7C5"
AUTO = "Automated test. No person approved this export."
EDIT = "Edited after preview. The changes are unverified."
TYPED = "Typed after preview. The numbers in this section are not from the source and are unverified."


def printable(value):
    """Text that Office files can hold: no control characters other than line breaks and tabs.

    Names and references come from saved jobs and imported files, which may hold characters that make python-docx
    or python-pptx fail. Each one becomes a space, so the rest of the text is kept as it was.
    """
    if isinstance(value, str):
        value = value.replace("\r\n", "\n").replace("\r", "\n")
        return "".join(" " if (unicodedata.category(c) in ("Cc", "Cs") and c not in "\n\t") or c in "\ufffe\uffff"
                       else c for c in value)
    if isinstance(value, list):
        return [printable(v) for v in value]
    if isinstance(value, dict):
        return {k: printable(v) for k, v in value.items()}
    return value


def render(draft):
    draft = printable(draft)
    document = word(draft) if draft["format"] == "docx" else slides(draft)
    document.core_properties.title = draft["title"]
    document.core_properties.author = draft["author"]
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def word(draft):
    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin, page.right_margin = Mm(25), Mm(23)
    page.top_margin, page.bottom_margin = Mm(25), Mm(25)
    body = doc.styles["Normal"]
    body.font.name, body.font.size = "Calibri", Pt(11)
    body.font.color.rgb = RGBColor.from_string(INK)
    body.paragraph_format.line_spacing = 1.22
    body.paragraph_format.space_after = Pt(6)
    body.paragraph_format.widow_control = True

    def label(p, string, size=9, color=TEAL, bold=True):
        run = p.add_run(string)
        run.bold = bold
        run.font.name = "Calibri"
        run.font.size = Pt(size)
        run.font.color.rgb = RGBColor.from_string(color)

    label(page.header.paragraphs[0], f"SECURE WORKBENCH      /      {draft['name'].upper()}")
    footer = page.footer.paragraphs[0]
    label(footer, ("AUTOMATED TEST" if draft["automated"] else "LOCAL EXPORT") + "     /     PAGE  ", 8, SLATE)
    number = OxmlElement("w:fldSimple")
    number.set(qn("w:instr"), "PAGE")
    footer._p.append(number)
    label(doc.add_paragraph(), draft["title"], 25, NAVY)
    label(doc.add_paragraph(), "Prepared by   " + text(draft["author"]), 11, INK)
    label(doc.add_paragraph(), f"{text(draft['college'])}    /    {text(draft['course'])}", 10, SLATE, False)
    if draft["automated"]:
        label(doc.add_paragraph(), AUTO, 10, "9A4113")
    label(doc.add_paragraph(), draft["notice"], 10, SLATE, False)
    for s in draft["sections"]:
        head = doc.add_paragraph(style="Heading 1")
        if s["heading"] in ("Practice quiz", "Answer key"):
            head.paragraph_format.page_break_before = True
        label(head, s["heading"], 15, TEAL)
        if s["edited"]:
            label(doc.add_paragraph(), TYPED if s.get("typed") else EDIT, 9, "9A4113")
        for line in s["text"].splitlines():
            p = doc.add_paragraph(line)
            if "____" in line and s["heading"] == "Practice quiz":
                p.paragraph_format.keep_with_next = True
    label(doc.add_paragraph(style="Heading 1"), "Sources", 15, TEAL)
    for line in [draft["source"], *draft["references"]]:
        label(doc.add_paragraph(), line, 10, SLATE, False)
    return doc


def lines_of(value, width):
    return [part for line in value.splitlines() for part in wrap(line, width, break_on_hyphens=False)]


def slides(draft):
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    blank = deck.slide_layouts[6]

    def page(color):
        slide = deck.slides.add_slide(blank)
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = SlideRGB.from_string(color)
        return slide

    def block(slide, x, y, width, height, color):
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(width), Inches(height))
        bar.fill.solid()
        bar.fill.fore_color.rgb = SlideRGB.from_string(color)
        bar.line.fill.background()

    def box(slide, x, y, width, height, value, size, color, bold=False):
        shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(width), Inches(height))
        frame = shape.text_frame
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.auto_size = MSO_AUTO_SIZE.NONE
        frame.vertical_anchor = MSO_ANCHOR.TOP
        frame.word_wrap = True
        frame.text = value
        for p in frame.paragraphs:
            p.space_before = p.space_after = SlidePt(0)
            p.line_spacing = 1.05
            p.font.name, p.font.size, p.font.bold = "Calibri", SlidePt(size), bold
            p.font.color.rgb = SlideRGB.from_string(color)

    def footer(slide, light=False):
        color = MINT if light else TEAL
        block(slide, .78, 6.68, 11.77, .015, color)
        status = AUTO if draft["automated"] else "SECURE WORKBENCH"
        if METHOD_LABEL in draft["notice"]:
            status += "     /     " + METHOD_LABEL
        box(slide, .78, 6.88, 11.1, .32, status, 10, color, True)
        box(slide, 12, 6.88, .6, .32, f"{len(deck.slides):02d}", 11, color, True)

    cover = page(NAVY)
    block(cover, .8, .82, .16, .27, MINT)
    box(cover, 1.15, .79, 10, .4, draft["name"].upper(), 15, MINT, True)
    box(cover, .8, 1.84, 11.7, 2.92, draft["title"], 38 if len(draft["title"]) <= 60 else 30, "FFFFFF", True)
    byline = "  /  ".join(v for v in (text(draft["author"]), draft["college"], draft["course"]) if v)
    box(cover, .8, 4.9, 11.4, 1.5, byline, 14, MINT)
    footer(cover, True)
    for s in [*draft["sections"], {"heading": "Sources and limits",
                                   "text": "\n".join([draft["source"], *draft["references"], draft["notice"]])}]:
        lines = lines_of(s["text"], 56)
        for start in range(0, len(lines), 8):
            slide = page(PAPER)
            heading = s["heading"] + ("  /  continued" if start else "")
            box(slide, .8, .52, 11.7, .86, heading, 30 if len(heading) <= 36 else 22, NAVY, True)
            if s.get("edited"):
                box(slide, .83, 1.32, 11.6, .3, TYPED if s.get("typed") else EDIT, 12, "9A4113", True)
            block(slide, .8, 1.9, .08, 4.23, TEAL)
            box(slide, 1.22, 1.87, 11.1, 4.62, "\n".join(lines[start:start+8]), 20, INK)
            footer(slide)
    return deck
