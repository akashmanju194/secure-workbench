"""Local, declarative document packs. A saved preview precedes every export."""

import hashlib
import json
import re
import threading
import unicodedata
from pathlib import Path

from fastapi import HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from server.jobs import NotFound
from server.library import quantities
from server.pack_files import render, lines_of
from server.tools.checks import METHOD_LABEL, TO_BE_FILLED, is_missing, text
from server.tools.inspection_files import flag_answers, left_out_text

ROOT = Path(__file__).resolve().parents[1] / "skills"
MIME = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
ROLES = {"summary", "objective", "method", "findings", "conclusion", "highlights", "discussion",
         "questions", "quiz", "answers"}


def discover(root=ROOT):
    """No scripts, imports, user-supplied paths or executable templates."""
    packs = {}
    for path in sorted(root.glob("*/pack.json")):
        slug = path.parent.name
        if path.is_symlink() or path.parent.is_symlink() or not re.fullmatch("[a-z][a-z0-9-]{0,49}", slug):
            raise ValueError(f"Invalid skill folder {slug!r}")
        pack = json.loads(path.read_text(encoding="utf-8"))
        template = pack.get("template")
        if (pack.get("format") not in MIME or not isinstance(template, list) or not 1 <= len(template) <= 12
                or not all(isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str)
                           and 1 <= len(pair[0].strip()) <= 50 and pair[1] in ROLES for pair in template)
                or len({h for h, _ in template}) != len(template) or pack.get("check") not in {h for h, _ in template}
                or not all(isinstance(pack.get(k), str) and pack[k].strip() for k in ("name", "detail", "example"))):
            raise ValueError(f"Check the pack definition for {slug}.")
        packs[slug] = {**pack, "id": slug}
    return packs


class Metadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="", max_length=100)
    author: str = Field(default="", max_length=100)
    college: str = Field(default="", max_length=100)
    course: str = Field(default="", max_length=100)


class RequestPack(Metadata):
    pack: str = Field(max_length=50)
    source_id: str | None = Field(default=None, max_length=64)
    notes: str = Field(default="", max_length=12000)


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")
    heading: str = Field(max_length=50)
    text: str = Field(max_length=24000)


class Approval(Metadata):
    approved: StrictBool
    sections: list[Section] = Field(min_length=1, max_length=12)


def clean(value):
    """Keep line breaks and visible Unicode but refuse invalid Office XML."""
    value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if any((unicodedata.category(c) in ("Cc", "Cs") and c not in "\n\t") or c in "\ufffe\uffff" for c in value):
        raise HTTPException(422, "Remove control characters from the text.")
    return value


def metadata(body):
    return {field: " ".join(clean(getattr(body, field)).split()) for field in Metadata.model_fields}


def facts_from_notes(notes):
    """One fact per line or sentence. Keep the rest even when some fields have labels."""
    lines = [line.strip() for line in notes.splitlines() if not is_missing(line)]
    facts = [s for line in lines for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line)]
    if not facts:
        raise HTTPException(422, "Choose a finished job or enter notes.")
    fields, findings = {}, []
    for line in lines:
        tag, sep, content = line.partition(":")
        if sep and content.strip() and tag.lower().strip() in {"objective", "method", "conclusion", "findings"}:
            key = tag.lower().strip()
            if key == "findings":
                findings.append(content.strip())
            else:
                fields.setdefault(key, []).append(content.strip())
        else:
            findings.append(line)
    named = {k: "\n".join(v) for k, v in fields.items()}
    if named and findings:
        named["summary"] = "\n".join([*fields.get("objective", [])[:1], findings[0], *fields.get("conclusion", [])[:1]])
    return {"source": "Entered notes", "references": ["Notes supplied for this export. Their content is unverified."],
            "facts": facts, "findings": "\n".join(findings or lines), "title": "", "notice": "Notes are unverified.",
            **named}


def facts_from_inspection(view):
    if view["phase"] != "done" or not view["results"]:
        raise HTTPException(422, "Finish the inspection before making a pack.")
    header = view["sheet"]["header"]
    unit = header["unit"]
    facts = [f"At {row['point']}, thickness changed from {row['previous']} to {row['current']} {unit}. "
             f"The recorded loss was {row['loss']} {unit}." for row in view["table"]]
    highlights = facts[:6]
    extra = flag_answers(view)
    if view["left_out"]:
        extra.append("Excluded points — " + left_out_text(view))
    if extra:
        # Keep visible warnings in the deck even when the inspection has many rows.
        highlights = (extra + facts)[:6]
        facts += extra
    basis = f"Inspection of {header['equipment_tag']} on {header['current_date']}"
    notice = [METHOD_LABEL + "."]
    if view["automated"]:
        notice.append("The source inspection included an automated test.")
    if extra:
        notice.append("The source has flags or exclusions. Check the full evidence log.")
    return {"source": basis, "title": basis[:100], "objective": view["words"]["background"],
            "method": (f"Compare readings from {header['previous_date']} and {header['current_date']}. "
                       f"The recorded minimum thickness is {header['required_thickness']} {unit}."),
            "findings": "\n".join(facts), "conclusion": view["words"]["request"], "facts": facts,
            "summary": view["words"]["findings"], "highlights": "\n".join(highlights),
            "discussion": view["words"]["request"], "notice": " ".join(notice),
            "references": [view["file_name"], f"Inspection job {view['id']}", f"SHA-256 {view['upload']['sha256']}"]}


def facts_from_question(view):
    if view["outcome"] != "answered" or not view["sources"]:
        raise HTTPException(422, "Choose a question with a supported answer.")
    facts = [f"{s['text']} [{s['source']}]" for s in view["sentences"]]
    references = [f"[{p['number']}] {p['name']}, page {p['page']}" + (f", {p['section']}" if p.get("section") else "")
                  + ("" if p["still_there"] else " (source removed, saved answer only)") for p in view["sources"]]
    notice = "Check the saved answer against its citations. Its meaning has not been independently verified."
    if view["warnings"]:
        notice += " The original answer has warnings. Review them in Ask documents."
    return {"source": "Saved answer", "title": view["question"][:100], "objective": view["question"],
            "method": "The saved answer cites these extracts.\n" + "\n".join(
                f"“{s['quote']}” [{s['source']}]" for s in view["sentences"]),
            "highlights": "\n".join(f"“{s['quote']}” [{s['source']}]" for s in view["sentences"]),
            "findings": "\n".join(facts), "facts": facts, "notice": notice,
            "references": references + [f"Question job {view['id']}"]}


def make_quiz(facts):
    """Cloze cards. All options come from the source, never made-up alternative quantities."""
    cards = []
    for fact in facts:
        if len(fact) > 540:
            continue
        line = re.sub(r" \[\d+\]$", "", fact)
        words = list(re.finditer(r"\b[\w]+(?:[.,-][\w]+)*\b", line))
        if len(words) < 2:
            continue
        numeric = [m for m in words if re.fullmatch(r"\d+(?:[.,]\d+)*", m[0])]
        target = numeric[-1] if numeric else max(words[1:], key=lambda m: len(m[0]))
        question = line[:target.start()] + "____" + line[target.end():]
        if any(c["question"].casefold() == question.casefold() for c in cards):
            continue
        # The written question bank asks for a rule or observation, the quiz tests a single term.
        subject = line[:target.start()].strip()
        match = re.match(r"(.{2,65}?) (?:is|are|has|have|must|should|holds|uses|takes|requires|can|will) ", line)
        if match:
            subject = match[1]
        elif len(subject.split()) < 2 or len(subject) > 60:
            subject = " ".join(line.split()[:4]).rstrip(".,")
        cards.append({"question": question, "solution": target[0],
                      "prompt": f"What does the source say about “{subject}”?", "fact": fact})
        if len(cards) == 12:
            break
    if not cards:
        raise HTTPException(422, "Enter at least one short sentence with two or more words for the quiz.")
    for n, card in enumerate(cards):
        others = list(dict.fromkeys(c["solution"] for c in cards if c["solution"].casefold() != card["solution"].casefold()))
        options = others[:3]
        at = (n + 1) % (len(options) + 1)
        options.insert(at, card["solution"])
        card.update(choices=options if others else [], answer=at)
    return cards


def outline(pack, source):
    facts = source["facts"]
    parts = {"summary": "\n".join(facts[:2]), "objective": TO_BE_FILLED, "method": TO_BE_FILLED,
             "conclusion": TO_BE_FILLED, "highlights": "\n".join(facts[:6]),
             "discussion": "Which statements need confirmation?\nWhat evidence would change the conclusion?",
             **source}
    if "summary" not in source and "highlights" not in source and len(facts) >= 3:
        parts["highlights"] = "\n".join(facts[2:8])
    cards = []
    if any(role in ("quiz", "questions", "answers") for _, role in pack["template"]):
        cards = make_quiz(facts)
        labels = "ABCD"
        parts["questions"] = "\n".join(f"{i}. {c['prompt']}" for i, c in enumerate(cards, 1))
        parts["quiz"] = "\n".join(
            f"{i}. {c['question']}\n" + ("    ".join(f"{labels[j]}) {w}" for j, w in enumerate(c["choices"]))
                                        or "Write the missing term.")
            for i, c in enumerate(cards, 1))
        parts["answers"] = "\n".join(f"{i}. " + (labels[c["answer"]] + " — " if c["choices"] else "") + c["solution"]
                                    + "    /    " + c["fact"] for i, c in enumerate(cards, 1))
    return [{"heading": h, "text": parts[role]} for h, role in pack["template"]], cards


def source_digest(source):
    # Include the references and notices, so removal of a cited document is visible.
    return hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def placeholder(value):
    return is_missing(value) or " ".join(value.strip(" .…").casefold().split()) == TO_BE_FILLED.casefold()


def install_packs(app, record, inspections, questions, folder, automated):
    packs = discover()
    lock = threading.Lock()

    def item(job_id):
        return saved(record.job(job_id))

    def saved(job):
        job_id = job["id"]
        if job["kind"] != "pack" or not job["steps"] or job["steps"][0]["state"] != "done":
            raise NotFound("That pack does not exist.")
        draft = job["steps"][0]["details"]["draft"]
        done = job["steps"][-1]["name"] == "export" and job["steps"][-1]["state"] == "done"
        if done:
            draft.update(job["steps"][-1]["details"]["document"])
        return {**draft, "updated": job["updated"], "download": f"/api/packs/{job_id}/file" if done else None}

    def brief(draft):
        return {key: draft[key] for key in ("id", "title", "pack", "format", "updated", "download", "automated")}

    def source_data(job_id):
        kind = record.job(job_id)["kind"]
        if kind == "inspection":
            return facts_from_inspection(inspections.view(job_id))
        if kind == "question":
            return facts_from_question(questions.view(job_id))
        raise HTTPException(422, "Choose an inspection or a document answer.")

    @app.get("/api/packs")
    def catalogue():
        sources = []
        for kind in ("inspection", "question"):
            for row in record.list_jobs(kind):
                try:
                    steps = record.job(row["id"])["steps"]
                except NotFound:
                    continue
                if not steps or steps[-1]["state"] != "done":
                    continue
                last = steps[-1]
                if kind == "inspection" and last["name"] != "files":
                    continue
                if kind == "question" and (last["name"] != "answer" or not last["details"].get("found")
                                           or last["details"].get("problems")):
                    continue
                sources.append({key: row[key] for key in ("id", "title", "kind")})
        with lock:
            jobs = []
            for row in record.list_jobs("pack"):
                job = record.job(row["id"])
                if job["steps"] and job["steps"][0]["state"] == "done":
                    jobs.append(brief(saved(job)))
        return {"packs": [{k: p[k] for k in ("id", "name", "detail", "format")} for p in packs.values()],
                "sources": sources, "jobs": jobs, "automated": automated}

    @app.post("/api/packs/preview")
    def preview(body: RequestPack):
        pack = packs.get(body.pack)
        if not pack:
            raise HTTPException(422, "Choose a skill from the list.")
        if body.source_id and body.notes.strip():
            raise HTTPException(422, "Choose either a saved job or entered notes.")
        source = source_data(body.source_id) if body.source_id else facts_from_notes(clean(body.notes))
        sections, cards = outline(pack, source)
        fields = metadata(body)
        fields["title"] = fields["title"] or source["title"] or pack["name"]
        draft = {**fields, "sections": sections, "quiz": cards, "pack": body.pack, "format": pack["format"],
                 "name": pack["name"], "source": source["source"], "source_id": body.source_id,
                 "references": source["references"], "notice": source["notice"], "automated": automated,
                 "locked": sorted(locked_headings(pack))}
        if any(role == "highlights" for _, role in pack["template"]) and len(source["facts"]) > 6:
            draft["notice"] += " These slides show selected facts. Check the complete source for the rest."
        if any(len(s["text"]) > 24000 for s in sections):
            raise HTTPException(422, "The source is too long for this template. Use a shorter extract.")
        with lock:
            job_id = record.add_job("pack", draft["title"])
            draft["id"] = job_id
            step = record.start_step(job_id, "preview", input=body.source_id or body.notes)
            record.end_step(step, "done", details={"draft": draft, "check": pack["check"],
                                                   "source_digest": source_digest(source) if body.source_id else None,
                                                   "locked": sorted(locked_headings(pack))})
            return item(job_id)

    @app.get("/api/packs/{job_id}")
    def open_pack(job_id: str):
        with lock:
            return item(job_id)

    @app.post("/api/packs/{job_id}/approve")
    def approve(job_id: str, body: Approval):
        if not body.approved:
            raise HTTPException(422, "Review and approve the draft before exporting.")
        with lock:
            draft = item(job_id)
            if draft["download"]:
                raise HTTPException(409, "This pack has already been exported.")
            fields = metadata(body)
            if placeholder(fields["title"]):
                raise HTTPException(422, "Give this export a title.")
            original = draft["sections"]
            if [s.heading for s in body.sections] != [s["heading"] for s in original]:
                raise HTTPException(422, "Keep the headings and their order from the preview.")
            details = record.job(job_id)["steps"][0]["details"]
            if draft["source_id"]:
                try:
                    current = source_data(draft["source_id"])
                except (NotFound, HTTPException):
                    raise HTTPException(409, "The source is no longer available. Choose a current source and preview again.") from None
                if details.get("source_digest") != source_digest(current):
                    raise HTTPException(409, "The source or its references changed. Create a new preview before exporting.")
            check = details["check"]
            locked = set(details.get("locked", locked_headings(packs.get(draft["pack"]))))
            sections = []
            for old, new in zip(original, body.sections):
                value = clean(new.text)
                if new.heading == check and placeholder(value):
                    raise HTTPException(422, f"Fill in {check} first.")
                if new.heading in locked and value != old["text"].strip():
                    raise HTTPException(422, f"{new.heading} is made from the source together with "
                                             f"{', '.join(sorted(locked - {new.heading}))}, so it cannot be edited alone. "
                                             "Change the notes and make a new preview.")
                # Only text that came from the source is locked. A section that started as "To be filled" may get
                # new numbers, and the export marks them as typed, not from the source.
                typed = old["text"].strip() == TO_BE_FILLED and value != TO_BE_FILLED
                if draft["source_id"] and not typed and numeric_parts(value) != numeric_parts(old["text"]):
                    raise HTTPException(422, f"Keep the source numbers in {new.heading} unchanged. Correct the source first.")
                sections.append({"heading": new.heading, "text": text(value), "edited": old["text"] != value,
                                 "typed": typed and bool(numeric_parts(value))})
            if draft["format"] == "pptx" and sum(len(lines_of(s["text"], 56)) for s in sections) > 120:
                raise HTTPException(422, "This briefing is too long. Shorten the text to about 15 slides.")
            document = {**fields, "sections": sections, "automated": bool(automated or draft["automated"])}
            step = record.start_step(job_id, "export", details={"document": document})
            path = folder / f"{job_id}-{step}.{draft['format']}"
            try:
                folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                data = render({**draft, **document})
                with path.open("xb") as output:
                    output.write(data)
                record.add_file(step, "output", path)
            except Exception:
                record.end_step(step, "failed", error="The export could not be saved.")
                raise HTTPException(500, "The file could not be made. Check the text and available disk space.") from None
            record.end_step(step, "done")
            return brief(item(job_id))

    @app.get("/api/packs/{job_id}/file")
    def download(job_id: str):
        with lock:
            draft = item(job_id)
            if not draft["download"]:
                raise HTTPException(409, "Review and approve the preview first.")
            step = record.job(job_id)["steps"][-1]
            path = folder / f"{job_id}-{step['id']}.{draft['format']}"
            if not path.is_file() or path.is_symlink():
                raise NotFound("The export is missing.")
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != step["files"][0]["sha256"]:
                raise HTTPException(409, "This file has changed since export.")
            return Response(data, media_type=MIME[draft["format"]], headers={
                "Content-Disposition": f'attachment; filename="{draft["pack"]}-{job_id[:8]}.{draft["format"]}"'})

    @app.delete("/api/packs/{job_id}")
    def delete(job_id: str):
        with lock:
            draft = item(job_id)
            for step in record.job(job_id)["steps"]:
                if step["name"] == "export":
                    (folder / f"{job_id}-{step['id']}.{draft['format']}").unlink(missing_ok=True)
            record.delete_job(job_id)
            return {"deleted": job_id}


def locked_headings(pack):
    """The practice quiz, its answer key and the practice on the page are made from the same cards, so neither
    section can be edited alone. Change the notes and make a new preview instead."""
    if not pack:
        return set()
    roles = {role: heading for heading, role in pack["template"]}
    return {roles[r] for r in ("quiz", "answers") if r in roles} if "quiz" in roles else set()


def numeric_parts(value):
    # Preserve original spelling and signs. Include the unit, including units
    # that also occur as ordinary words (such as "in" in an inch-based sheet).
    text = unicodedata.normalize("NFKC", value)
    result = []
    for q in quantities(text):
        unit = q["unit"]
        if not unit:
            other = re.match(r"\s*(in|s|L|°[CF])\b", text[q["end"]:])
            unit = other[1] if other else None
        result.append((text[q["start"]:q["end"]], unit))
    return result
