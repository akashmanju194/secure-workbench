"""Turns an uploaded PNG, JPG or PDF into one picture. The original file is never changed."""

import ctypes
import io
import sys
from typing import Any, Dict, Optional

from PIL import Image, ImageOps

MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 50_000_000
LONGEST_SIDE = 2000  # Larger pictures take longer to read and gain nothing.
KINDS = {b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpg", b"%PDF-": "pdf"}


class BadScan(Exception):
    """This file cannot be used. The message is fit to show to a person."""


def kind_of(data: bytes) -> str:
    """png, jpg or pdf, decided by what is in the file and not by its name."""
    for start, kind in KINDS.items():
        if data.startswith(start):
            return kind
    raise BadScan("This file is not a PNG, a JPG or a PDF.")


def picture_of(data: bytes) -> Dict[str, Any]:
    """The scan as {"kind", "png", "width", "height"}, upright and no larger than needed."""
    if not data:
        raise BadScan("The file is empty.")
    if len(data) > MAX_BYTES:
        raise BadScan(f"The file is larger than {MAX_BYTES // 1024 // 1024} MB.")
    kind = kind_of(data)
    if kind == "pdf":
        picture = pdf_page(data)
    else:
        try:
            picture = Image.open(io.BytesIO(data), formats=["PNG", "JPEG"])
            if picture.width * picture.height > MAX_PIXELS:
                raise BadScan(f"The picture has more than {MAX_PIXELS // 1_000_000} million dots.")
            if kind == "png" and getattr(picture, "n_frames", 1) > 1:
                raise BadScan("This PNG holds more than one picture. Save the page as a single picture.")
            picture.load()
        except BadScan:
            raise
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise BadScan("The picture is damaged and cannot be opened.") from None
        picture = ImageOps.exif_transpose(picture)  # A phone notes which way up it was held.
    if "A" in picture.getbands() or "transparency" in picture.info:
        picture = picture.convert("RGBA")
        picture = Image.alpha_composite(Image.new("RGBA", picture.size, "white"), picture)
    picture = picture.convert("RGB")
    picture.thumbnail((LONGEST_SIDE, LONGEST_SIDE), Image.Resampling.LANCZOS)
    if min(picture.size) < 200:
        raise BadScan("The picture is too small to read.")
    clean = Image.new("RGB", picture.size)  # Carries none of the original's hidden details, such as where it was taken.
    clean.paste(picture)
    out = io.BytesIO()
    clean.save(out, "PNG")
    return {"kind": kind, "png": out.getvalue(), "width": clean.width, "height": clean.height}


# PDF, drawn by macOS itself, so no extra package is needed.

class Rect(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in ("x", "y", "width", "height")]


def pdf_page(data: bytes, number: Optional[int] = None, longest: int = LONGEST_SIDE) -> Image.Image:
    """The only page of a PDF, as a picture. With a number, that page (from 1) of a PDF of any length."""
    if sys.platform != "darwin":
        raise BadScan("PDF files can only be opened on a Mac for now. Use a PNG or JPG instead.")
    system = "/System/Library/Frameworks/{0}.framework/{0}"
    cf, cg = ctypes.CDLL(system.format("CoreFoundation")), ctypes.CDLL(system.format("CoreGraphics"))
    pointer, size = ctypes.c_void_p, ctypes.c_size_t

    def call(library, name, result, types, *values):
        function = getattr(library, name)
        function.restype, function.argtypes = result, types
        return function(*values)

    held = []  # What must be given back, newest first.
    try:
        raw = call(cf, "CFDataCreate", pointer, [pointer, ctypes.c_char_p, ctypes.c_long], None, data, len(data))
        held.append((cf, "CFRelease", raw))
        source = call(cg, "CGDataProviderCreateWithCFData", pointer, [pointer], raw)
        held.append((cg, "CGDataProviderRelease", source))
        document = call(cg, "CGPDFDocumentCreateWithProvider", pointer, [pointer], source)
        if not document:
            raise BadScan("The PDF is damaged and cannot be opened.")
        held.append((cg, "CGPDFDocumentRelease", document))
        if not call(cg, "CGPDFDocumentIsUnlocked", ctypes.c_bool, [pointer], document):
            raise BadScan("The PDF is locked with a password.")
        pages = call(cg, "CGPDFDocumentGetNumberOfPages", size, [pointer], document)
        if number is None and pages != 1:
            raise BadScan(f"The PDF has {pages} pages. Only a report of one page can be read for now.")
        if number is not None and not 1 <= number <= pages:
            raise BadScan(f"The PDF has no page {number}. It has {pages}.")
        page = call(cg, "CGPDFDocumentGetPage", pointer, [pointer, size], document, number or 1)
        if not page:
            raise BadScan("The PDF's page cannot be opened.")
        box = call(cg, "CGPDFPageGetBoxRect", Rect, [pointer, ctypes.c_int], page, 1)  # 1 is the crop box.
        turn = call(cg, "CGPDFPageGetRotationAngle", ctypes.c_int, [pointer], page) % 360
        wide, high = (box.height, box.width) if turn in (90, 270) else (box.width, box.height)
        if not (1 <= wide <= 20000 and 1 <= high <= 20000):
            raise BadScan("The PDF's page has no usable size.")
        scale = longest / max(wide, high)
        width, height = max(1, round(wide * scale)), max(1, round(high * scale))
        pixels = ctypes.create_string_buffer(b"\xff" * (width * height * 4), width * height * 4)
        colours = call(cg, "CGColorSpaceCreateDeviceRGB", pointer, [])
        held.append((cg, "CGColorSpaceRelease", colours))
        canvas = call(cg, "CGBitmapContextCreate", pointer, [pointer, size, size, size, size, pointer, ctypes.c_uint32],
                      pixels, width, height, 8, width * 4, colours, 5)  # 5 is RGB with an unused fourth byte.
        if not canvas:
            raise BadScan("The PDF's page could not be drawn.")
        held.append((cg, "CGContextRelease", canvas))
        # Turns the page upright and moves its corner to the corner of the picture.
        a, b, c, d, x, y = {0: (1, 0, 0, 1, -box.x, -box.y), 90: (0, -1, 1, 0, -box.y, box.x + box.width),
                            180: (-1, 0, 0, -1, box.x + box.width, box.y + box.height),
                            270: (0, 1, -1, 0, box.y + box.height, -box.x)}[turn if turn in (90, 180, 270) else 0]

        class Move(ctypes.Structure):
            _fields_ = [(name, ctypes.c_double) for name in "abcdxy"]

        call(cg, "CGContextScaleCTM", None, [pointer, ctypes.c_double, ctypes.c_double], canvas, width / wide, height / high)
        call(cg, "CGContextConcatCTM", None, [pointer, Move], canvas, Move(a, b, c, d, x, y))
        call(cg, "CGContextDrawPDFPage", None, [pointer, pointer], canvas, page)
        return Image.frombytes("RGBX", (width, height), pixels.raw).convert("RGB")
    finally:
        for library, name, thing in reversed(held):
            if thing:
                call(library, name, None, [pointer], thing)
