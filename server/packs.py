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
from server.library import UNIT, unit_name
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


ROLE_LABEL = re.compile(r"^\s*(?:objective|method|findings|conclusion)\s*:\s*", re.IGNORECASE)
DIGITS = re.compile(r"(?<![\w.,-])\d+(?:[.,]\d+)*(?![\w.,]*\d)")
WORD = re.compile(r"[^\W\d_]{4,}")
COMMON = set("""about after again also before being between both could does each from have into made more most must
only other over same should some such than that their them then there these they this those through under were what
when where which while will with would your invented""".split())
# What a quantity in this unit is, for a question such as "Sample A reached what temperature?"
QUANTITY = {"°c": "what temperature", "°f": "what temperature", "degree": "what temperature",
            "litre": "what volume", "ml": "what volume", "m3": "what volume", "mm": "what length", "cm": "what length",
            "m": "what length", "km": "what distance", "inch": "what length", "ft": "what length",
            "bar": "what pressure", "bar(g)": "what pressure", "bar(a)": "what pressure", "psi": "what pressure",
            "psig": "what pressure", "kpa": "what pressure", "mpa": "what pressure", "pa": "what pressure",
            "nm": "what torque", "kg": "what mass", "tonne": "what mass", "%": "what percentage", "rpm": "what speed",
            "kw": "what power", "mw": "what power", "us/cm": "what conductivity", "ms/cm": "what conductivity",
            "ppm": "what concentration", "ppb": "what concentration", "second": "how long", "minute": "how long",
            "hour": "how long", "day": "how long", "week": "how long", "month": "how long", "year": "how long",
            "shift": "how long"}


def quiz_line(fact):
    """A fact as a quiz uses it: without a citation mark or an Objective, Method, Findings or Conclusion label."""
    return ROLE_LABEL.sub("", re.sub(r" \[\d+\]$", "", fact)).strip()


def blanks(line):
    """Every gap a card could leave in line, best first: (kind, start, end, text, words).

    kind is ("unit", unit) for a number with its unit, ("year",), ("number",) or ("term",). A number with a unit is
    preferred, then a bare number, then a year, then the longest uncommon word after the first.
    """
    found = []
    for match in DIGITS.finditer(line):
        if match.start() and line[match.start() - 1] == "-" and match.start() > 1 and line[match.start() - 2].isalpha():
            continue  # The number of a tag, such as V-301.
        unit = UNIT.match(line, match.end())
        if unit:
            end = unit.end(1)
            found.append(((0, ("unit", unit_name(unit.group(1)))), match.start(), end, line[match.start():end]))
        elif re.fullmatch(r"(19|20)\d\d", match.group()):
            found.append(((2, ("year",)), match.start(), match.end(), match.group()))
        else:
            found.append(((1, ("number",)), match.start(), match.end(), match.group()))
    first = re.match(r"\W*\w+", line)
    words = [m for m in WORD.finditer(line) if m.group().lower() not in COMMON and (not first or m.start() >= first.end())]
    if words:
        term = max(words, key=lambda m: len(m.group()))
        found.append(((3, ("term",)), term.start(), term.end(), term.group()))
    found.sort(key=lambda b: (b[0][0], -b[1]))
    return [(kind, start, end, value) for (_, kind), start, end, value in found]


def form(word):
    """A rough word form, so a term's other choices look like it: plural, -ed, -ing or other."""
    word = word.lower()
    return "ed" if word.endswith("ed") else "ing" if word.endswith("ing") else "s" if word.endswith("s") else "other"


def comparable(value):
    return " ".join(value.casefold().split()).strip(" .")


def prompt_for(line, kind, start, end):
    """A whole question for the question bank: from a label, or from the words before the number."""
    before, after = line[:start].rstrip(), line[end:].strip().rstrip(".!?")
    label, colon, rest = line.partition(":")
    if colon and not after and len(label) < start and 1 <= len(label.split()) <= 6 and not re.search(r"\d", label):
        name = label.strip()
        name = name if name[:2].isupper() else name[:1].lower() + name[1:]
        return f"What is the {name}?" if not name.lower().startswith(("the ", "a ", "an ")) else f"What is {name}?"
    ask = {"unit": QUANTITY.get(kind[-1], "what amount"), "year": "what year", "number": "what number"}.get(kind[0])
    if kind[0] == "number" and re.match(r"\s+[^\W\d_]{3,}", line[end:]):
        ask, after = "how many", line[end:].strip().rstrip(".!?")
    if ask and len(before.split()) >= 2:
        if kind[0] == "year" and before.lower().endswith(" in"):
            before = before[:-3]
            ask = "in what year"
        question = " ".join(part for part in (before, ask, after) if part)
        return question[:1].upper() + question[1:] + "?"
    return f"Which {'number' if kind[0] != 'term' else 'word'} completes this statement: “{line[:start]}____{line[end:]}”?"


def same_choice(value):
    """Compare source options without changing how their original wording is displayed."""
    # All candidate options are already restricted to the same unit or word form.
    # Keep the written unit out of the comparison so 0.8 litre and 0.80 litres agree.
    number = DIGITS.match(value)
    if number:
        from decimal import Decimal, InvalidOperation
        try:
            return Decimal(number[0].replace(",", ""))
        except InvalidOperation:
            pass
    return comparable(value)


def make_quiz(facts):
    """Cloze cards made by code from the source, never by a model.

    Each card leaves one gap, a number with its unit where there is one. Its other choices are gaps of the same kind
    from elsewhere in the source: numbers with the same unit, years, bare numbers, or other terms. A card is checked
    before it is kept: put back into the gap, exactly one choice, the answer, gives a sentence of the source. A
    choice that also gives a source sentence is dropped. With no choice left, the card asks for a written answer.
    The answer's place among the choices comes from a hash of the question, so it does not follow a pattern.
    """
    lines = [quiz_line(fact) for fact in facts]
    sentences = {comparable(line) for line in lines if line}
    # Numbers may be drawn from anywhere in the source. A term is drawn only from another card's answer, of the
    # same form (plural, -ed, -ing or other), so that it reads as a possible answer.
    options = [(kind, value) for line in lines if len(line) <= 540 for kind, _, _, value in blanks(line)
               if kind[0] != "term"]
    options += [(("term", form(gaps[0][3])), gaps[0][3]) for line in lines
                if len(line) <= 540 and len(line.split()) >= 4 and (gaps := blanks(line)) and gaps[0][0][0] == "term"]
    cards = []
    for fact, line in zip(facts, lines):
        if len(line) > 540 or len(line.split()) < 2:
            continue
        gaps = blanks(line)
        if not gaps:
            continue
        kind, start, end, solution = gaps[0]
        if kind[0] == "term":
            if len(line.split()) < 4:
                continue  # A title or a fragment such as "Invented lab notes." makes no useful card.
            kind = ("term", form(solution))
        question = line[:start] + "____" + line[end:]
        if comparable(line[:start] + solution + line[end:]) not in sentences:
            continue  # Never happens, but a card whose answer does not rebuild its sentence is never kept.
        if any(c["question"].casefold() == question.casefold() for c in cards):
            continue
        others = []
        for other_kind, value in options:
            if other_kind != kind or same_choice(value) == same_choice(solution):
                continue
            if any(same_choice(value) == same_choice(o) for o in others):
                continue
            if comparable(question.replace("____", value)) in sentences:
                continue  # This choice would also be true of the source, so the card would have two answers.
            others.append(value)
            if len(others) == 3:
                break
        if others:
            at = int(hashlib.sha256(question.encode("utf-8")).hexdigest(), 16) % (len(others) + 1)
            choices = others[:at] + [solution] + others[at:]
        if not others or [c for c in choices if comparable(question.replace("____", c)) in sentences] != [solution]:
            at, choices = None, []
        prompt = prompt_for(line, kind, start, end)
        if any(comparable(c["prompt"]) == comparable(prompt) for c in cards):
            prompt = f"Which value completes “{question}”?"
        cards.append({"question": question, "solution": solution, "kind": kind[0], "choices": choices, "answer": at,
                      "prompt": prompt, "fact": fact})
        if len(cards) == 12:
            break
    if not cards:
        raise HTTPException(422, "Enter at least one short sentence with two or more words for the quiz.")
    return cards


def outline(pack, source):
    # Facts as a reader sees them, without the labels that only sort the notes into sections.
    facts = [ROLE_LABEL.sub("", fact) for fact in source["facts"]]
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
                                        or ("Write the missing term." if c["kind"] == "term" else "Write the missing value."))
            for i, c in enumerate(cards, 1))
        parts["answers"] = "\n".join(f"{i}. " + (labels[c["answer"]] + " — " if c["choices"] else "") + c["solution"]
                                    + "    /    " + ROLE_LABEL.sub("", c["fact"]) for i, c in enumerate(cards, 1))
    return [{"heading": h, "text": parts[role]} for h, role in pack["template"]], cards


def source_digest(source):
    # Include the references and notices, so removal of a cited document is visible.
    return hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def placeholder(value):
    return is_missing(value) or " ".join(value.strip(" .…").casefold().split()) == TO_BE_FILLED.casefold()


def install_packs(app, record, inspections, questions, folder, automated, skills=ROOT):
    """skills is the folder of skill packs, one folder each. Tests may give another, so that a new skill is
    added through the same discovery as the app's own, with no change to this engine."""
    packs = discover(Path(skills))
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
