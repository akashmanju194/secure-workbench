"""Render invented UT worksheets using local macOS fonts."""
import json
import random
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
FONTS = Path("/System/Library/Fonts/Supplemental")
# Tag, equipment, nominal, minimum, count, conditions
FORMS = [
    ("PV-401", "Pressure vessel", 16, 11.5, 6, ["clean"]),
    ("EX-127", "Heat exchanger", .625, .445, 5, ["clean", "inches"]),
    ("D-303", "Separator drum", 14, 10, 7, ["tilted"]),
    ("L-260", "Process piping", 8, 5.3, 5, ["photo"]),
    ("V-516", "Air receiver", 12, 8.6, 4, ["handwriting"]),
    ("E-089", "Heat exchanger", 18, 13.8, 6, ["handwriting", "noise"]),
    ("D-744", "Flash drum", 20, 15, 8, ["damaged"]),
    ("L-227", "Return piping", 10, 6.8, 6, ["blank"]),
    ("V-610", "Pressure vessel", 22, 17.2, 5, ["conflict"]),
    ("D-952", "Surge drum", 15, None, 7, ["growth", "minimum_absent"]),
]
FIELDS = ("point_id", "location", "nominal", "previous", "current", "printed_loss")
STYLES = [
    ("Arial", (0, 1, 2, 3, 4, 5), ("Point", "Location", "Nominal", "Previous", "Current", "Metal loss")),
    ("Georgia", (1, 0, 4, 3, 2, 5), ("ID", "Test area", "Nom.", "Prior", "Now", "Loss")),
    ("Courier New", (0, 1, 3, 4, 5, 2), ("TML", "Position", "Nominal", "Last", "Today", "Loss")),
]


def record(n, form, rng):
    tag, equipment, nominal, minimum, count, conditions = form
    ident = f"dev_{n:02}"
    scale = 1000 if n == 2 else 100
    header = dict(organisation="Example Works (invented sample)", equipment_tag=tag,
                  equipment_type=equipment, material="Stainless steel" if n % 3 == 2 else "Carbon steel",
                  unit="in" if n == 2 else "mm", previous_date=f"{2018+n%4}-{n:02}-12",
                  current_date=f"{2023+n%3}-{n+1:02}-08", required_thickness=minimum)
    locations = (["Inlet run", "Elbow A", "Mid span", "Tee branch", "Elbow B", "Outlet run"]
                 if "piping" in equipment else
                 ["Shell north", "Shell east", "Shell south", "Shell west", "Inlet neck",
                  "Outlet neck", "Upper shell", "Lower shell"])
    rows, flags = [], []

    def flag(kind, point, field):
        flags.append(dict(type=kind, point_id=point, field=field))

    for i in range(count):
        point = f"{tag[0]}{i+1:02}"
        previous = round(nominal * scale) - rng.randint(15, 95)
        loss = rng.randint(6, 39)
        if n == 10 and i == 4:
            loss = -12
            flag("thickness_grew", point, "current")
        row = dict(point_id=point, location=locations[i], nominal=nominal,
                   previous=previous / scale, current=(previous - loss) / scale,
                   printed_loss=loss / scale)
        if n == 9 and i == 1:
            row["printed_loss"] += .2
            row["printed_loss"] = round(row["printed_loss"], 2)
            flag("loss_mismatch", point, "printed_loss")
        if (n, i) in ((7, 3), (8, 2)):
            for field in ("current", "printed_loss"):
                row[field] = None
                flag("unreadable" if n == 7 else "missing", point, field)
        rows.append(row)
    if minimum is None:
        flag("required_thickness_missing", None, "required_thickness")
    return dict(id=ident, file=f"dev/{ident}.{'jpg' if n == 4 else 'png'}",
                conditions=conditions, simulated_handwriting="handwriting" in conditions,
                header=header, readings=rows, expected_flags=flags)


@lru_cache(None)
def font(name, size):
    return ImageFont.truetype(str(FONTS / (name + ".ttf")), size)


def render(n, sheet):
    style = (n - 1) % 3
    face, order, labels = STYLES[style]
    h = sheet["header"]
    rows = sheet["readings"]
    hand = sheet["simulated_handwriting"]
    page = Image.new("RGB", (1500, 510 + 94 * len(rows)), "#fffef9")
    draw = ImageDraw.Draw(page)
    ink = "#1c2834"

    def write(x, y, text, size=32, bold=False, pen=False, width=1380, center=False):
        name = "Bradley Hand Bold" if pen else face + (" Bold" if bold else "")
        f = font(name, size)
        assert draw.textlength(text, font=f) < width, text
        draw.text((x, y), text, font=f, anchor="mm" if center else "lm",
                  fill="#203c71" if pen else ink)

    def number(value):
        return "" if value is None else format(value, ".3f" if h["unit"] == "in" else ".2f")

    write(60, 55, h["organisation"], 31)
    write(1110, 55, "INVENTED SAMPLE", 26, True, width=340)
    write(60, 126, ["Ultrasonic thickness survey", "UT measurement record",
                    "WALL THICKNESS / UT"][style], 48, True)
    draw.line((60, 174, 1440, 174), ink, 4)
    items = [("Tag", h["equipment_tag"]), ("Type", h["equipment_type"]),
             ("Material", h["material"]), ("Unit", h["unit"]),
             ("Previous", h["previous_date"]), ("Current", h["current_date"])]
    if h["required_thickness"] is not None:
        items.append(("Required min.", number(h["required_thickness"])))
    positions = [(60, 222), (465, 222), (1010, 222), (60, 295),
                 (300, 295), (770, 295), (1180, 295)]
    if style == 2:
        positions = [(60, 222), (390, 222), (940, 222), (60, 295),
                     (240, 295), (680, 295), (1120, 295)]
    for (label, value), (x, y) in zip(items, positions):
        write(x, y, f"{label}: {value}", 26 if style == 2 or label == "Required min." else 30)
    top = 350
    bottom = top + 82 + 94 * len(rows)
    draw.rectangle((60, top, 1440, top + 82), "#dce2e5")
    x = 60
    for j in order:
        width = (150, 350, 220, 220, 220, 220)[j]
        if style != 1:
            draw.line((x, top, x, bottom), ink, 2)
        mid = x + width // 2
        write(mid, top + 41, labels[j], 30, True, width=width-10, center=True)
        for i, row in enumerate(rows):
            value = row[FIELDS[j]]
            pen = hand and j >= 2
            write(mid, top + 129 + 94*i, value if j < 2 else number(value),
                  46 if pen else 34, pen=pen, width=width-12, center=True)
        x += width
    if style != 1:
        draw.line((x, top, x, bottom), ink, 2)
    for y in [top, *range(top + 82, bottom + 1, 94)]:
        draw.line((60, y, 1440, y), ink, 2)
    if hand:
        write(60, bottom + 38, "Simulated handwriting", 27, True)
    if n == 7:
        rng = random.Random(701)
        for _ in range(140):
            x, y = rng.randint(1040, 1390), rng.randint(742, 780)
            draw.ellipse((x-40, y-24, x+40, y+24), "#b59871")
        draw.rounded_rectangle((1016, 725, 1418, 797), 22, "#b59871")
    if n == 3:
        page = page.rotate(3, Image.Resampling.BICUBIC, expand=True, fillcolor="#eeeae2")
    if n == 4:
        page = page.transform(page.size, Image.Transform.PERSPECTIVE,
                              (1.045, .018, -42, -.014, 1.055, -17, .000021, .000009),
                              Image.Resampling.BICUBIC, fillcolor="#695e54")
        y, x = np.ogrid[:page.height, :page.width]
        light = .99 - .29 * (x / page.width)**2 - .08 * y / page.height
        page = Image.fromarray((np.asarray(page) * light[..., None]).astype("uint8"))
    if n == 6:
        noise = np.random.default_rng(626).normal(0, 14, (page.height, page.width, 1))
        page = Image.fromarray(np.clip(np.asarray(page) + noise, 0, 255).astype("uint8"))
    page.save(ROOT / sheet["file"], quality=86)


def main():
    (ROOT / "dev").mkdir(exist_ok=True)
    rng = random.Random(44028)
    sheets = [record(n, form, rng) for n, form in enumerate(FORMS, 1)]
    for n, sheet in enumerate(sheets, 1):
        render(n, sheet)
    data = dict(set="dev", invented=True, sheets=sheets)
    (ROOT / "dev_answers.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
