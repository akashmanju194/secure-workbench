"""Standalone private fixtures. All records are invented."""
import json
from pathlib import Path
from random import Random
from PIL import Image, ImageDraw, ImageFont
import numpy as np

BASE = Path(__file__).resolve().parent
specs = [
    ("K92", "Knockout drum", 19, 14.1, 5, ["tilted"]),
    ("B76", "Brine piping", 9, 6.2, 8, ["conflict"]),
    ("H53", "Feed preheater", 13, 9.7, 6, ["handwriting"]),
    ("A21", "Buffer vessel", 25, 18.9, 7, ["clean"]),
    ("W82", "Wash drum", 17, 12.3, 5, ["blank"]),
    ("R69", "Reflux vessel", 21, 16.2, 4, ["photo"]),
    ("C37", "Oil cooler", .75, .564, 6, ["clean", "inches"]),
    ("F22", "Feed piping", 11, None, 5, ["growth", "minimum_absent"]),
    ("S61", "Steam drum", 24, 19.3, 7, ["handwriting", "noise"]),
    ("T48", "Trim exchanger", 16, 12.8, 6, ["damaged"]),
]


def build(index, spec):
    tag, kind, wall, minimum, count, modes = spec
    rng = Random(876536219 + index * 947)
    inch = "inches" in modes
    scale = 1000 if inch else 100
    hand = "handwriting" in modes
    name = f"holdout_{index:02}"
    filename = name + (".jpg" if "photo" in modes else ".png")
    head = dict(organisation="Fictional Delta Yard", equipment_tag=tag, equipment_type=kind,
                material=rng.choice(["Alloy steel", "Mild steel", "316L stainless"]),
                unit="in" if inch else "mm", previous_date=f"2020-{rng.randrange(1,13):02}-23",
                current_date=f"202{rng.randint(2,5)}-{rng.randrange(1,13):02}-17",
                required_thickness=minimum)
    zones = (["Riser", "Bend 1", "Branch", "Bend 2", "Reducer", "Spool 3", "Spool 4", "Drop"]
             if "piping" in kind else
             ["Barrel N", "Barrel S", "Barrel E", "Barrel W", "End A", "End B", "Nozzle A"])
    rng.shuffle(zones)
    flags, rows = [], []

    def mark(reason, field, point=None):
        flags.append(dict(type=reason, field=field, point_id=point))

    if minimum is None:
        mark("required_thickness_missing", "required_thickness")
    for j in range(count):
        key = f"Q-{11+j}"
        now = round(wall * scale) - rng.randrange(70, 155)
        delta = rng.randrange(10, 49)
        if "growth" in modes and j == 0:
            delta = -8
            mark("thickness_grew", "current", key)
        prior = (now + delta) / scale
        if "conflict" in modes and j == 6:
            delta += 13
            mark("loss_mismatch", "printed_loss", key)
        if ("blank" in modes and j == 4) or ("damaged" in modes and j == 1):
            for field in ("previous", "printed_loss"):
                mark("missing" if "blank" in modes else "unreadable", field, key)
            prior = loss = None
        else:
            loss = delta / scale
        rows.append(dict(point_id=key, location=zones[j], nominal=wall, current=now/scale,
                         previous=prior, printed_loss=loss))
    page = Image.new("RGB", (1440, 525 + count*86), "#fafaf8")
    d = ImageDraw.Draw(page)
    family = "Trebuchet MS" if index % 2 else "Verdana"
    dark = "#29292b"

    def put(x, y, value, size, width, bold=False, pen=False, color=dark):
        face = "Bradley Hand Bold" if pen else family + (" Bold" if bold else "")
        font = ImageFont.truetype(f"/System/Library/Fonts/Supplemental/{face}.ttf", size)
        assert d.textlength(value, font=font) < width-6, value
        d.text((x+width/2, y), value, font=font, anchor="mm", fill=color)

    def fmt(v):
        if isinstance(v, str):
            return v
        return "" if v is None else f"{v:.3f}" if inch else f"{v:.2f}"

    d.rectangle((45, 40, 1395, 139), dark)
    put(45, 88, head["organisation"], 35, 510, True, color="white")
    put(555, 88, "UT   /   Wall survey", 34, 510, color="white")
    put(1065, 88, "INVENTED SAMPLE", 25, 330, True, color="white")
    boxes = [("Asset", tag), ("Equipment", kind), ("Metal", head["material"]),
             ("Units", head["unit"]), ("Earlier inspection", head["previous_date"]),
             ("Latest inspection", head["current_date"])]
    if minimum:
        boxes.append(("Minimum required", fmt(minimum)))
    for p, (label, val) in enumerate(boxes):
        width = 337 if p < 4 else 450
        left = 45 + (p if p < 4 else p-4)*width
        y = 178 if p < 4 else 290
        put(left, y, label.upper(), 21, width, True)
        put(left, y+43, val, 31, width)
    d.line((45, 257, 1395, 257), dark, 1)
    cols = [("point_id", "Ref", 160), ("nominal", "Nominal", 216),
            ("current", "Latest", 216), ("previous", "Earlier", 216),
            ("printed_loss", "Wall loss", 216), ("location", "Zone", 326)]
    if index % 2:
        cols = [cols[k] for k in (5, 0, 1, 3, 4, 2)]
    d.line((45, 395, 1395, 395), dark, 4)
    for j in range(count):
        if j % 2 == 0:
            d.rectangle((45, 459+j*86, 1395, 544+j*86), "#e8e8e6")
    x = 45
    for field, heading, width in cols:
        put(x, 427, heading, 29, width, True)
        for j, row in enumerate(rows):
            pen = hand and field not in ("point_id", "location")
            put(x, 502+j*86, fmt(row[field]), 48 if pen else 33, width,
                pen=pen, color="#142d6e" if pen else dark)
        x += width
    d.line((45, 459+count*86, 1395, 459+count*86), dark, 4)
    if hand:
        put(45, page.height-33, "SIMULATED HANDWRITING", 24, 1350, True)
    if "damaged" in modes:
        for radius, color in [(39, "#a58b69"), (33, "#b9a385")]:
            for t in range(80):
                x = rng.randint(680, 1020)
                d.ellipse((x-48, 588-radius, x+48, 588+radius), color)
    if "tilted" in modes:
        page = page.rotate(-4.2, Image.Resampling.BICUBIC, expand=True, fillcolor="#d8d7d4")
    if "noise" in modes:
        grain = np.random.default_rng(806519).normal(-6, 19, (page.height, page.width, 1))
        page = Image.fromarray(np.clip(np.asarray(page)+grain, 0, 255).astype("uint8"))
    if "photo" in modes:
        page = page.transform(page.size, Image.Transform.QUAD,
                              (-58, -17, -10, page.height+25, 1500, page.height+40, 1460, -42),
                              Image.Resampling.BILINEAR, fillcolor="#46413b")
        y, x = np.ogrid[:page.height, :page.width]
        shade = .68 + .31*np.exp(-((x-1000)**2+(y-200)**2)/550000)
        page = Image.fromarray((np.asarray(page)*shade[:,:,None]).astype("uint8"))
    page.save(BASE / filename, quality=81)
    return dict(id=name, file=filename, conditions=modes, simulated_handwriting=hand,
                header=head, readings=rows, expected_flags=flags)


if __name__ == "__main__":
    sheets = [build(i, spec) for i, spec in enumerate(specs, 1)]
    (BASE / "holdout_answers.json").write_text(json.dumps(
        dict(set="holdout", invented=True, sheets=sheets), indent=2)+"\n")
