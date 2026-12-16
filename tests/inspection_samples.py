"""An invented sheet, and stand-in readers that see it. Used by tests only."""

import copy
import io
import json

from PIL import Image

HEADER = {"organisation": "Example Works (invented)", "equipment_tag": "V-301", "equipment_type": "Separator drum",
          "material": "Carbon steel", "unit": "mm", "previous_date": "2021-03-12", "current_date": "2025-03-10",
          "required_thickness": "6.0"}
NAMES = ["point_id", "location", "nominal", "previous", "current", "printed_loss"]
ROWS = [["P1", "Top head", "12.0", "11.6", "11.2", "0.4"], ["P2", "Shell north", "12.0", "11.4", "10.7", "0.7"],
        ["P3", "Shell south", "12.0", "11.5", "10.9", "0.6"], ["P4", "Bottom head", "12.0", "11.3", "10.4", "0.9"]]
DRAFT = {"background": "The {equipment} was inspected on {current_date}. The readings are compared with those of {previous_date}.",
         "findings": "The note uses {points}. The lowest current reading is {lowest_reading} and the required minimum is "
                     "{required_thickness}. The fastest corrosion rate is {fastest_rate}. The shortest calculated remaining life is "
                     "{shortest_life}.",
         "request": "Approval is sought to accept the readings and the calculation for the {equipment} as a record. A qualified "
                    "engineer should review the calculation method before anyone relies on it."}


def sheet(rows=ROWS, **header):
    return {"header": {**HEADER, **header}, "rows": [dict(zip(NAMES, row)) for row in copy.deepcopy(rows)]}


def png(size=(600, 400)):
    out = io.BytesIO()
    Image.new("RGB", size, "white").save(out, "PNG")
    return out.getvalue()


class Readers:
    """Answers as GLM-OCR and Gemma would. Change text, form or drafts to make a reader see something else."""

    def __init__(self):
        self.text, self.form, self.extra, self.drafts, self.prompts = sheet(), sheet(), "", [DRAFT], []

    def __call__(self, body):
        prompt = body["messages"][0]["content"]
        self.prompts.append(body)
        show = lambda value: "" if value is None else value
        if prompt == "OCR:":
            h = self.text["header"]
            lines = ["THICKNESS INSPECTION REPORT", show(h["organisation"]), f"Equipment: {show(h['equipment_tag'])}, {show(h['equipment_type'])}",
                     f"Material: {show(h['material'])} Unit: {show(h['unit'])}", f"Previous inspection: {show(h['previous_date'])}",
                     f"Current inspection: {show(h['current_date'])}", f"Required minimum: {show(h['required_thickness'])}"]
            return "\n".join(lines) + "\n" + self.extra
        if prompt == "Table Recognition:":
            cells = lambda tag, values: "<tr>" + "".join(f"<{tag}>{show(v)}</{tag}>" for v in values) + "</tr>"
            return ("<table>" + cells("th", ["Point", "Location", "Nominal", "Previous", "Current", "Loss"])
                    + "".join(cells("td", row.values()) for row in self.text["rows"]) + "</table>")
        if body["messages"][0].get("images"):
            form = {"header": {k: show(v) for k, v in self.form["header"].items()}, "other_text": self.extra,
                    "rows": [{k: show(v) for k, v in row.items()} for row in self.form["rows"]]}
            return json.dumps(form)
        draft = self.drafts.pop(0) if len(self.drafts) > 1 else self.drafts[0]
        return draft if isinstance(draft, str) else json.dumps(draft)
