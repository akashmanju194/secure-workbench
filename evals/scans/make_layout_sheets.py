"""Draws nine invented sheets, each in a layout of its own, with fixed seeds.

    python3 evals/scans/make_layout_sheets.py

They are development sheets. They exist so that the reading of the heading is not fitted
to the two designs of the dev and holdout_1 sheets. Uses Pillow, NumPy and the fonts of macOS.
"""

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from random import Random

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
FONTS = Path("/System/Library/Fonts/Supplemental")
INK, PEN = "#1d2126", "#1f3a78"
FIELDS = ("point_id", "location", "nominal", "previous", "current", "printed_loss")
ORG = "Sample Works (invented)"
# Tag, type, material, unit, nominal, minimum, previous date, current date, points, conditions
SHEETS = [
    ("layout_01", "VX-118", "Knock-out drum", "Carbon steel", "mm", 16, 11.2, "2020-03-12", "2024-05-09", 5, ["cells_beside"]),
    ("layout_02", "HE-204", "Heat exchanger shell", "Alloy steel", "in", .75, .51, "2019-04-02", "2023-08-30", 5, ["list_beside", "inches"]),
    ("layout_03", "T-31", "Storage tank", "Mild steel", "mm", 12, 8.4, "2018-11-05", "2022-10-21", 6, ["caption_above", "tilted"]),
    ("layout_04", "R-77", "Reactor jacket", "Stainless steel", "mm", 14, 9.5, "2021-06-18", "2025-02-27", 4, ["underlined_form", "handwriting", "photo"]),
    ("layout_05", "P-560", "Cooling water piping", "Carbon steel", "mm", 9, 5.8, "2020-01-25", "2024-01-17", 6, ["facts_below_table"]),
    ("layout_06", "V-902", "Air receiver", "Carbon steel", "mm", 20, 14.6, "2019-07-22", "2023-09-14", 6, ["dates_in_columns"]),
    ("layout_07", "D-415", "Surge drum", "Low alloy steel", "mm", 18, 12.9, "2021-02-16", "2025-03-19", 5, ["colon_above", "noise", "mixed_units"]),
    ("layout_08", "C-63", "Column overhead line", "Stainless steel", "in", .5, .28, "2018-12-14", "2022-12-15", 5, ["row_of_labels", "inches", "sudden_drop"]),
    ("layout_09", "B-29", "Boiler feed line", "Carbon steel", "in", .625, .4, "2020-09-28", "2024-10-30", 5, ["beside_no_border", "inches", "handwriting"]),
]
PLACES = ["Top", "Bottom", "North side", "South side", "Inlet nozzle", "Outlet nozzle", "Seam 1", "Seam 2"]


@lru_cache(None)
def font(name, size):
    return ImageFont.truetype(str(FONTS / f"{name}.ttf"), size)


def record(spec):
    ident, tag, kind, material, unit, nominal, minimum, before, after, count, conditions = spec
    rng, scale = Random(ident), 1000 if unit == "in" else 100
    rows, flags = [], []
    places = rng.sample(PLACES, count)
    for n in range(count):
        previous = round(nominal * scale) - rng.randint(12, 60)
        loss = rng.randint(8, 45)
        if "sudden_drop" in conditions and n == 2:
            loss = round(previous * .3)
            flags.append({"type": "sudden_drop", "point_id": f"{n + 1}A", "row": n + 1, "field": "current"})
        rows.append({"point_id": f"{n + 1}A" if unit == "in" else f"{tag[0]}-{n + 1}", "location": places[n], "nominal": nominal,
                     "previous": previous / scale, "current": (previous - loss) / scale, "printed_loss": loss / scale})
    if "mixed_units" in conditions:
        flags.append({"type": "mixed_units", "point_id": rows[3]["point_id"], "row": 4, "field": "current"})
    return {"id": ident, "file": f"layouts/{ident}.{'jpg' if 'photo' in conditions else 'png'}", "conditions": conditions,
            "simulated_handwriting": "handwriting" in conditions,
            "header": {"organisation": ORG, "equipment_tag": tag, "equipment_type": kind, "material": material, "unit": unit,
                       "previous_date": before, "current_date": after, "required_thickness": minimum},
            "readings": rows, "expected_flags": flags}


class Page:
    def __init__(self, width, height, face, hand=False):
        self.image = Image.new("RGB", (width, height), "#fdfdfa")
        self.draw, self.face, self.hand = ImageDraw.Draw(self.image), face, hand

    def put(self, x, y, value, size=30, bold=False, pen=False, anchor="lm", room=None):
        if pen and self.hand:
            size += 8
        drawn = font("Bradley Hand Bold" if pen and self.hand else self.face + (" Bold" if bold else ""), size)
        assert self.draw.textlength(value, font=drawn) < (room or self.image.width - 60), value
        self.draw.text((x, y), value, font=drawn, anchor=anchor, fill=PEN if pen and self.hand else INK)

    def line(self, *points, width=2):
        self.draw.line(points, INK, width)

    def table(self, left, top, columns, cells, row=62, head=62, grid=True):
        """columns is [(heading lines, width)]. cells is a list of rows of text."""
        x = left
        bottom = top + head + row * len(cells)
        for n, (heading, width) in enumerate(columns):
            for k, text in enumerate(heading):
                self.put(x + width / 2, top + head * (k + .5) / len(heading), text, 26, True, anchor="mm", room=width)
            for r, line in enumerate(cells):
                self.put(x + width / 2, top + head + row * (r + .5), line[n], 30, pen=n > 1, anchor="mm", room=width)
            if grid:
                self.line(x, top, x, bottom)
            x += width
        if grid:
            self.line(x, top, x, bottom)
        for y in [top, *range(top + head, bottom + 1, row)] if grid else [top, top + head, bottom]:
            self.line(left, y, x, y)
        return bottom


def draw(sheet):
    h, rows = sheet["header"], sheet["readings"]
    unit, tag, kind, material = h["unit"], h["equipment_tag"], h["equipment_type"], h["material"]
    before, after = date.fromisoformat(h["previous_date"]), date.fromisoformat(h["current_date"])
    show = lambda value: f"{value:.3f}" if unit == "in" else f"{value:.2f}"
    cells = lambda order: [[row[f] if f in FIELDS[:2] else show(row[f]) for f in order] for row in rows]
    minimum, number = show(h["required_thickness"]), int(sheet["id"][-2:])

    if number == 1:  # Label and value in cells side by side, four to a row.
        page = Page(1500, 1010, "Arial")
        page.put(60, 60, ORG, 34, True)
        page.put(1440, 60, "INVENTED SAMPLE", 24, anchor="rm")
        page.put(750, 125, "ULTRASONIC THICKNESS REPORT", 40, True, anchor="mm")
        facts = [("Equipment No.", tag, "Description", kind), ("Material of construction", material, "Units of measurement", unit),
                 ("Date of last inspection", f"{before:%d %b %Y}", "Date of this inspection", f"{after:%d %b %Y}"),
                 ("Min. allowable thickness", f"{minimum} {unit}", "Drawing", "None")]
        for r, line in enumerate(facts):
            y = 180 + 66 * r
            page.line(60, y, 1440, y)
            for x, text, bold in zip((75, 430, 770, 1135), line, (True, False) * 2):
                page.put(x, y + 33, text, 27, bold)
        page.line(60, 444, 1440, 444)
        for x in (60, 415, 755, 1120, 1440):
            page.line(x, 180, x, 444)
        page.table(60, 510, [([t], w) for t, w in [("TML", 150), ("Location", 330), ("Nominal (mm)", 230), ("Last (mm)", 220), ("Present (mm)", 230), ("Loss (mm)", 220)]],
                   cells(FIELDS))
    elif number == 2:  # A list in two columns, with no colon and no lines.
        page = Page(1400, 1180, "Georgia")
        page.put(700, 70, "Wall Thickness Measurement", 44, True, anchor="mm")
        page.put(700, 120, "invented sample, not a real record", 24, anchor="mm")
        facts = [("Company", ORG), ("Equipment ID", tag), ("Equipment type", kind), ("Material", material), ("Dimensions", "inches"),
                 ("Previous survey", f"{before:%B} {before.day}, {before.year}"), ("Present survey", f"{after:%B} {after.day}, {after.year}"),
                 ("Minimum thickness", minimum)]
        for r, (name, value) in enumerate(facts):
            page.put(120, 195 + 52 * r, name, 28, True)
            page.put(560, 195 + 52 * r, value, 28)
        page.table(70, 650, [([t], w) for t, w in [("Point no.", 180), ("Present", 200), ("Prior", 200), ("Design", 200), ("Reduction", 200), ("Position", 280)]],
                   cells(("point_id", "current", "previous", "nominal", "printed_loss", "location")), grid=False)
    elif number == 3:  # Small captions above the values, centred.
        page = Page(1500, 1060, "Verdana")
        page.put(60, 55, ORG.upper(), 30, True)
        page.put(1440, 55, "INVENTED SAMPLE", 24, anchor="rm")
        facts = [("TAG NUMBER", tag), ("SERVICE", kind), ("MATERIAL", material), ("UNIT", unit),
                 ("PRIOR INSPECTION", f"{before:%Y/%m/%d}"), ("THIS INSPECTION", f"{after:%Y/%m/%d}"), ("REQUIRED THICKNESS", minimum)]
        for n, (name, value) in enumerate(facts):
            width = 345 if n < 4 else 460
            x, y = 60 + (n if n < 4 else n - 4) * width, 105 if n < 4 else 215
            page.draw.rectangle((x, y, x + width, y + 110), outline=INK, width=2)
            page.put(x + width / 2, y + 28, name, 20, anchor="mm", room=width)
            page.put(x + width / 2, y + 75, value, 30, True, anchor="mm", room=width)
        page.table(60, 390, [([t], w) for t, w in [("Test area", 330), ("Pt.", 140), ("Nom.", 220), ("Now", 230), ("Before", 230), ("Wastage", 230)]],
                   cells(("location", "point_id", "nominal", "current", "previous", "printed_loss")))
    elif number == 4:  # A printed form filled in by hand, with a line under each value.
        page = Page(1500, 1090, "Arial", True)
        page.put(60, 60, "THICKNESS INSPECTION FORM", 38, True)
        page.put(1440, 60, "Invented sample. Simulated handwriting.", 22, anchor="rm")
        facts = [((60, "Plant"), (330, ORG)), ((60, "Equipment tag no."), (330, tag)), ((760, "Equipment type"), (1010, kind)),
                 ((60, "Material"), (330, material)), ((760, "Readings in"), (1010, unit)), ((60, "Previous inspection"), (330, f"{before:%d.%m.%Y}")),
                 ((760, "Current inspection"), (1030, f"{after:%d.%m.%Y}")), ((60, "Required min."), (330, f"{minimum} {unit}"))]
        for ((x, name), (at, value)), y in zip(facts, (130, 200, 200, 270, 270, 340, 340, 410)):
            page.put(x, y, name, 28)
            page.put(at, y - 4, value, 32, pen=True)
            page.line(at - 10, y + 22, at + 390 if at < 900 else 1440, y + 22, width=1)
        page.table(60, 480, [([t], w) for t, w in [("Point", 150), ("Location", 350), ("Original", 220), ("Previous", 220), ("Measured", 220), ("Difference", 220)]],
                   cells(FIELDS), row=86)
    elif number == 5:  # The readings first and the facts below them. The unit is in a sentence.
        page = Page(1440, 1120, "Trebuchet MS")
        page.put(60, 60, f"{ORG}   |   Inspection of {kind.lower()}", 32, True)
        page.put(60, 110, "Invented sample", 24)
        bottom = page.table(60, 160, [([t], w) for t, w in [("Spot", 140), ("Place", 320), ("Original", 215), ("Earlier", 215), ("Latest", 215), ("Metal loss", 215)]],
                            cells(FIELDS))
        page.put(60, bottom + 50, "All thicknesses are in millimetres.", 28)
        for r, text in enumerate([f"Line no.: {tag}    Type: {kind}    Material: {material}",
                                  f"Earlier inspection: {before.day} {before:%B %Y}    Latest inspection: {after.day} {after:%B %Y}",
                                  f"Minimum required wall: {minimum} mm"]):
            page.put(60, bottom + 110 + 56 * r, text, 28)
    elif number == 6:  # The dates and the unit stand in the headings of the columns, in two lines.
        page = Page(1500, 1010, "Arial")
        page.put(60, 60, "UT SURVEY SHEET", 40, True)
        page.put(1440, 60, "INVENTED SAMPLE", 24, anchor="rm")
        page.put(60, 125, f"Owner: {ORG}", 28)
        page.put(60, 180, f"Asset no.: {tag}", 28)
        page.put(760, 180, f"Asset type: {kind}", 28)
        page.put(60, 235, f"Material: {material}", 28)
        page.put(760, 235, f"Retirement thickness: {minimum} mm", 28)
        page.table(60, 300, [(["CML"], 130), (["Location"], 300), (["Nominal", "(mm)"], 220), (["Previous (mm)", f"{before:%d-%b-%Y}"], 270),
                             (["Current (mm)", f"{after:%d-%b-%Y}"], 270), (["Loss", "(mm)"], 190)], cells(FIELDS), head=90)
    elif number == 7:  # A label with a colon, and the value on the line below it.
        page = Page(1440, 1050, "Georgia")
        page.put(60, 60, ORG, 34, True)
        page.put(1380, 60, "INVENTED SAMPLE", 24, anchor="rm")
        facts = [("Tag:", tag), ("Equipment:", kind), ("Material:", material), ("Unit:", unit), ("Last inspected:", f"{before:%d %B %Y}"),
                 ("Inspected:", f"{after:%d %B %Y}"), ("Minimum:", minimum)]
        for n, (name, value) in enumerate(facts):
            x, y = 60 + (n % 4) * 345, 130 + 115 * (n // 4)
            page.put(x, y, name, 24, True)
            page.put(x, y + 42, value, 30)
        lines = cells(("point_id", "location", "previous", "current", "printed_loss", "nominal"))
        lines[3][3] = f"{rows[3]['current'] / 25.4:.3f} in"
        rows[3]["current"] = lines[3][3]
        page.table(60, 400, [([t], w) for t, w in [("No.", 130), ("Area", 310), ("Last", 220), ("This visit", 220), ("Loss", 220), ("Nominal", 220)]], lines)
    elif number == 8:  # A table with a row of labels and a row of values below it.
        page = Page(1560, 960, "Arial")
        page.put(60, 55, ORG, 32, True)
        page.put(1500, 55, "INVENTED SAMPLE", 24, anchor="rm")
        page.put(60, 110, "Pipe wall thickness record", 36, True)
        page.table(60, 160, [([t], w) for t, w in [("Tag no.", 130), ("Type", 320), ("Material", 230), ("Unit", 90), ("Previous date", 240), ("Current date", 240), ("Min. req.", 190)]],
                   [[tag, kind, material, unit, f"{before:%d-%m-%Y}", f"{after:%d-%m-%Y}", minimum]])
        page.table(60, 360, [([t], w) for t, w in [("Point", 150), ("Location", 330), ("Nominal", 230), ("Previous reading", 270), ("Current reading", 270), ("Loss", 190)]], cells(FIELDS))
    else:  # Labels beside values, two pairs to a line, with no lines and no colons, filled in by hand.
        page = Page(1500, 1100, "Trebuchet MS", True)
        page.put(60, 60, "Thickness readings", 40, True)
        page.put(1440, 60, "Invented sample. Simulated handwriting.", 22, anchor="rm")
        facts = [((60, 150, "Client"), (260, ORG)), ((60, 220, "Equip. no."), (260, tag)), ((760, 220, "Equip. type"), (1010, kind)), ((60, 290, "Matl."), (260, material)),
                 ((760, 290, "Units"), (1010, "inch")), ((60, 360, "Previous"), (260, f"{before:%b %d, %Y}")), ((760, 360, "Current"), (1010, f"{after:%b %d, %Y}")),
                 ((60, 430, "T min"), (260, minimum))]
        for (x, y, name), (at, value) in facts:
            page.put(x, y, name, 28, True)
            page.put(at, y, value, 32, pen=True)
        page.table(60, 500, [([t], w) for t, w in [("ID", 130), ("Location", 350), ("Previous", 225), ("Current", 225), ("Thinning", 225), ("Nominal", 225)]],
                   cells(("point_id", "location", "previous", "current", "printed_loss", "nominal")), row=86)
    image = page.image
    if "tilted" in sheet["conditions"]:
        image = image.rotate(2.6, Image.Resampling.BICUBIC, expand=True, fillcolor="#d9d7d0")
    if "noise" in sheet["conditions"]:
        grain = np.random.default_rng(70).normal(0, 13, (image.height, image.width, 1))
        image = Image.fromarray(np.clip(np.asarray(image) + grain, 0, 255).astype("uint8"))
    if "photo" in sheet["conditions"]:
        w, t = image.size
        image = image.transform((w, t), Image.Transform.QUAD, (-40, -30, -25, t + 35, w + 45, t + 20, w + 25, -45), Image.Resampling.BICUBIC, fillcolor="#4b443c")
        y, x = np.ogrid[:t, :w]
        image = Image.fromarray((np.asarray(image) * (.97 - .25 * (x / w) ** 2 - .1 * y / t)[..., None]).astype("uint8"))
    image.save(ROOT / sheet["file"], quality=88)


def main():
    (ROOT / "layouts").mkdir(exist_ok=True)
    sheets = [record(spec) for spec in SHEETS]
    for sheet in sheets:
        draw(sheet)
    (ROOT / "layout_answers.json").write_text(json.dumps({"set": "layouts", "invented": True, "sheets": sheets}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
