"""The inspection job: a scan becomes a checked note, in fixed steps.

upload, read, check, confirm, calculate, draft, check the draft, approve, make the files.
A person confirms the readings and approves the note. Every step is in the job record
and is never changed afterwards, so where a job stands is worked out from its steps.
"""

import json
import os
import shutil
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from server import note, reader
from server.chat import Busy
from server.corrosion import CannotCalculate, day
from server.jobs import JobRecord, NotFound
from server.ollama import OllamaClient, OllamaError
from server.readings import HEADER, MAX_TEXT, NUMBERS, ROW, check, clean, instructions_in, limits, merge, same, tidy
from server.router import NoModel, choose
from server.scan import picture_of
from server.tools.inspection_files import make_files

ATTEMPTS = 3  # One draft, sent back at most twice.
# Facts that are never on the sheet and never guessed. A person may fill them in.
EXTRAS = {"department": "Department", "ref_no": "Reference file number", "cost": "Cost and shutdown impact",
          "prepared_by": "Prepared by", "reviewed_by": "Reviewed by", "approved_by": "Approved by"}


class Refused(Exception):
    """A person's request cannot be done. The message says why, and problems lists each reason."""

    def __init__(self, message: str, problems: Optional[List[str]] = None):
        super().__init__(message)
        self.problems = problems or []


def key(flag: Dict[str, Any]) -> str:
    return f"{flag['type']}:{'' if flag['row'] is None else flag['row']}:{flag['field']}"


def doubt_key(doubt: Dict[str, Any]) -> str:
    return f"doubtful:{'' if doubt['row'] is None else doubt['row']}:{doubt['field']}"


class Inspections:
    def __init__(self, client: OllamaClient, record: JobRecord, models: Callable[[], List[Dict[str, Any]]],
                 turn: threading.Lock, folder: Path):
        self.client, self.record, self.models, self.turn, self.folder = client, record, models, turn, folder
        self._lock = threading.RLock()
        self._active: Optional[str] = None   # The job whose step is running now.
        self._stream = None
        self._stopped = False

    # What a person can do

    def create(self, data: bytes, name: str) -> str:
        """Keeps the original file unchanged and begins to read it. Raises BadScan if it cannot be used."""
        picture = picture_of(data)
        name = (tidy(Path(name.replace("\\", "/")).name) or "scan")[:MAX_TEXT]
        with self._lock:
            self._take_turn()
            job_id = None
            try:
                job_id = self.record.add_job("inspection", name)
                step = self.record.start_step(job_id, "upload", input=name)
                place = self.folder / job_id
                place.mkdir(parents=True, mode=0o700)
                original = place / f"original.{picture['kind']}"
                original.write_bytes(data)
                os.chmod(original, 0o400)  # Nothing in the app writes to it again.
                (place / "view.png").write_bytes(picture["png"])
                self.record.add_file(step, "input", original)
                self.record.end_step(step, "done", details={"width": picture["width"], "height": picture["height"]})
                self._start(job_id, self._read)
            except BaseException:
                self._give_turn()
                if job_id:
                    self.record.delete_job(job_id)
                    self._remove_folder(job_id)
                raise
        return job_id

    def confirm(self, job_id: str, answer: Dict[str, Any]) -> Dict[str, Any]:
        """Records a person's corrections and answers. Goes on only when nothing is left open.

        answer holds the whole sheet, start_date, left_out {row: reason}, accepted {flag: reason}
        and checked [doubtful values compared with the scan].
        """
        with self._lock:
            now = self.view(job_id)
            if now["phase"] not in ("confirm", "approve", "ask", "rejected"):
                raise Refused("The readings cannot be changed at this step.")
            before, sheet = now["sheet"], clean(self._sheet_from(answer))
            if len(sheet["rows"]) < len(before["rows"]):
                raise Refused("A row cannot be removed. Leave the point out instead, with a reason.")
            start = tidy(answer.get("start_date"))
            rows = range(len(sheet["rows"]))
            left_out = {str(n): tidy(reason) or "" for n, reason in (answer.get("left_out") or {}).items()}
            if any(n not in map(str, rows) for n in left_out):
                raise Refused("That point does not exist.")
            accepted = {str(k): tidy(v) or "" for k, v in (answer.get("accepted") or {}).items()}
            checked = [str(k) for k in answer.get("checked") or []]
            changes = self._changes(before, sheet, start, now["start_date"])
            state = self._open_questions(now, sheet, start, left_out, accepted, checked)
            self._take_turn()
            try:
                step = self.record.start_step(job_id, "confirm", input=json.dumps(
                    {"changes": changes, "left_out": left_out, "accepted": accepted, "checked": checked}, ensure_ascii=False))
                details = {"sheet": sheet, "start_date": start, "left_out": left_out, "accepted": accepted,
                           "checked": checked, "flags": state["flags"], "open": state["open"]}
                if state["open"]:
                    left = len(state["open"])
                    self.record.end_step(step, "stopped", details=details, error=(
                        "One thing still needs an answer." if left == 1 else f"{left} things still need an answer."))
                    self._give_turn()
                    return self.view(job_id)
                self.record.end_step(step, "done", details=details)
                step = self.record.start_step(job_id, "calculate")
                try:
                    results = note.calculate(sheet, start, [int(n) for n in left_out])
                except CannotCalculate as problem:
                    self.record.end_step(step, "failed", error=str(problem))
                    self._give_turn()
                    return self.view(job_id)
                self.record.end_step(step, "done", details={"results": results})
                self._start(job_id, self._draft)
            except BaseException:
                self._give_turn()
                raise
        return self.view(job_id)

    def again(self, job_id: str) -> Dict[str, Any]:
        """Repeats the step that failed: the reading, or the draft."""
        with self._lock:
            now = self.view(job_id)
            work = {"read_failed": self._read, "ask": self._draft, "rejected": self._draft}.get(now["phase"])
            if not work:
                raise Refused("There is nothing to try again at this step.")
            self._take_turn()
            try:
                self._start(job_id, work)
            except BaseException:
                self._give_turn()
                raise
        return self.view(job_id)

    def save_words(self, job_id: str, words: Dict[str, str]) -> Dict[str, Any]:
        """Records a person's own words and checks every number in them."""
        with self._lock:
            now = self.view(job_id)
            if now["phase"] not in ("approve", "ask"):
                raise Refused("The note cannot be edited at this step.")
            self._record_words(job_id, now, words)
        return self.view(job_id)

    def decide(self, job_id: str, decision: str, words: Dict[str, str], extras: Dict[str, str], reason: str = "") -> Dict[str, Any]:
        """Approves or rejects the note. Only an approval makes files."""
        with self._lock:
            now = self.view(job_id)
            if now["phase"] != "approve" and not (now["phase"] == "ask" and decision == "approve"):
                raise Refused("There is no note waiting for a decision.")
            if decision == "reject":
                step = self.record.start_step(job_id, "reject", input=tidy(reason) or "")
                self.record.end_step(step, "done")
                return self.view(job_id)
            if decision != "approve":
                raise Refused("The decision must be approve or reject.")
            extras = {name: (tidy(extras.get(name)) or "")[:300] for name in EXTRAS}
            # The check runs again on exactly the words being approved, edited or not.
            words, problems = self._record_words(job_id, now, words)
            if problems:
                raise Refused("The note was not approved, because some of it cannot be traced.", problems)
            step = self.record.start_step(job_id, "approve", input=json.dumps(extras, ensure_ascii=False))
            self.record.end_step(step, "done", details={"words": words, "extras": extras})
            step = self.record.start_step(job_id, "files")
            try:
                for path in make_files(self.folder / job_id, self.record.job(job_id), self.view(job_id), words, extras, step):
                    self.record.add_file(step, "output", path)
                self.record.end_step(step, "done")
            except Exception as problem:
                self.record.end_step(step, "failed", error=f"The files could not be made: {problem}")
        return self.view(job_id)

    def stop(self, job_id: str) -> bool:
        with self._lock:
            if self._active != job_id:
                return False
            self._stopped = True
            if self._stream:
                self._stream.stop()
            return True

    def delete(self, job_id: str) -> None:
        with self._lock:
            if self._active == job_id:
                raise Busy("Stop the running step before deleting this job.")
            self._job(job_id)
            self.record.delete_job(job_id)
            self._remove_folder(job_id)

    def list(self) -> List[Dict[str, Any]]:
        return self.record.list_jobs("inspection")

    def picture(self, job_id: str) -> Path:
        self._job(job_id)
        return self.folder / job_id / "view.png"

    def file(self, job_id: str, file_id: int) -> Path:
        """A file made by an approved job."""
        for step in self._job(job_id)["steps"]:
            for found in step["files"]:
                if found["id"] == file_id and found["direction"] == "output" and step["state"] == "done":
                    return Path(found["path"])
        raise NotFound("That file does not exist.")

    # Where a job stands

    def _job(self, job_id: str) -> Dict[str, Any]:
        job = self.record.job(job_id)
        if job["kind"] != "inspection":
            raise NotFound("That job does not exist.")
        return job

    def view(self, job_id: str) -> Dict[str, Any]:
        """Everything the page needs, worked out from the recorded steps."""
        with self._lock:
            job, busy = self._job(job_id), self._active == job_id
            now: Dict[str, Any] = {
                "id": job_id, "title": job["title"], "busy": busy, "phase": "read_failed", "message": None, "sheet": None,
                "doubts": [], "flags": [], "open": [], "notes": [], "start_date": None, "left_out": {}, "accepted": {},
                "checked": [], "results": None, "words": None, "problems": [], "extras": {}, "files": []}
            for step in job["steps"]:
                done, details = step["state"] == "done", step["details"]
                name = step["name"]
                if name == "read":
                    now.update(phase="read_failed", message=None if done else step["error"])
                elif name == "check":
                    now.update(phase="confirm" if done else "read_failed", message=step["error"])
                    if done:
                        now.update({k: details[k] for k in ("sheet", "doubts", "flags", "notes")}, start_date=None, left_out={},
                                   accepted={}, checked=[])
                        now["open"] = [key(f) for f in details["flags"]] + [doubt_key(d) for d in details["doubts"]]
                elif name == "confirm":
                    now.update(phase="ask" if done else "confirm", message=step["error"], results=None, words=None, problems=[])
                    if "sheet" in details:
                        now.update({k: details[k] for k in ("sheet", "start_date", "left_out", "accepted", "checked", "flags", "open")})
                elif name == "calculate":
                    now.update(phase="ask" if done else "confirm", message=step["error"], results=details.get("results"))
                elif name == "draft":
                    now.update(phase="ask", message=step["error"], words=None)
                elif name in ("check draft", "edit"):
                    if name == "edit" or done:
                        now["words"] = details.get("words")
                    now.update(phase="approve" if done else "ask", problems=details.get("problems", []), message=step["error"])
                elif name == "reject":
                    now.update(phase="rejected", message=None)
                elif name == "approve":
                    now.update(extras=details.get("extras", {}))
                elif name == "files":
                    now.update(phase="done" if done else "approve", message=step["error"], files=step["files"] if done else [])
            if busy:
                now["phase"] = "reading" if now["sheet"] is None or not any(s["name"] == "confirm" for s in job["steps"]) else "drafting"
            now["steps"] = [{"name": s["name"], "state": s["state"], "started": s["started"], "finished": s["finished"],
                             "error": s["error"], "model": s["model_name"]} for s in job["steps"]]
            if now["results"]:
                unit = now["sheet"]["header"]["unit"]
                now["table"] = [{"point": r["point_id"], "location": r["location"], "previous": r["previous"], "current": r["current"],
                                 "loss": r["loss"], "short_term": note.rate_text(r["short_term"], unit),
                                 "long_term": note.rate_text(r["long_term"], unit), "basis": note.BASIS[r["basis"]],
                                 "life": note.life_text(r["remaining_years"])} for r in now["results"]]
            now["upload"] = next((f for s in job["steps"] if s["name"] == "upload" for f in s["files"]), None)
            return now

    # Checks on what a person sent

    @staticmethod
    def _sheet_from(answer: Dict[str, Any]) -> Dict[str, Any]:
        sheet = answer.get("sheet")
        if (not isinstance(sheet, dict) or not isinstance(sheet.get("header"), dict) or not isinstance(sheet.get("rows"), list)
                or any(not isinstance(row, dict) for row in sheet["rows"])):
            raise Refused("The readings were not sent in full.")
        return sheet

    @staticmethod
    def _changes(before, sheet, start, old_start) -> List[Dict[str, Any]]:
        """Every value a person changed, with the old one beside the new one."""
        changes = [{"row": None, "point": None, "field": f, "old": before["header"][f], "new": sheet["header"][f]}
                   for f in HEADER if before["header"][f] != sheet["header"][f]]
        empty = dict.fromkeys(ROW)
        for n, row in enumerate(sheet["rows"]):
            old = before["rows"][n] if n < len(before["rows"]) else empty
            changes += [{"row": n, "point": row["point_id"], "field": f, "old": old[f], "new": row[f]} for f in ROW if old[f] != row[f]]
        if start != old_start:
            changes.append({"row": None, "point": None, "field": "start_date", "old": old_start, "new": start})
        return changes

    def _open_questions(self, now, sheet, start, left_out, accepted, checked) -> Dict[str, Any]:
        """The flags on this sheet, and which of them and of the doubtful values a person has not answered."""
        skip = {int(n) for n in left_out}
        flags = check(sheet, limits(), left_out=skip)
        flags += [f for f in now["flags"] if f["type"] == "instruction_in_scan"]
        for n, reason in left_out.items():
            if len(reason) < 3:
                flags.append({"type": "reason_missing", "row": int(n), "point_id": sheet["rows"][int(n)]["point_id"], "field": "point_id",
                              "text": "Say why this point is left out.", "fix": True})
        if len(skip) == len(sheet["rows"]):
            flags.append({"type": "no_readings", "row": None, "point_id": None, "field": "point_id",
                          "text": "Every point is left out, so there is nothing to calculate.", "fix": True})
        if start is not None:
            try:
                first, previous = day(start, "first date"), sheet["header"]["previous_date"]
                wrong = first >= day(previous, "previous date") or first.year < 1900
            except CannotCalculate:
                wrong = True
            if wrong:
                flags.append({"type": "wrong_date", "row": None, "point_id": None, "field": "start_date",
                              "text": "The date of the nominal thickness must be a real date, YYYY-MM-DD, before the previous inspection.",
                              "fix": True})
        still = []
        for flag in flags:
            reason = accepted.get(key(flag))
            # An empty cell only needs a tick. Anything stranger needs a reason in words.
            answered = not flag["fix"] and reason is not None and (flag["type"] == "missing" or len(reason) >= 3)
            if not answered:
                still.append(key(flag))
        for doubt in now["doubts"]:
            row, field = doubt["row"], doubt["field"]
            if row in skip or doubt_key(doubt) in checked:
                continue
            shown = now["sheet"]["header"][field] if row is None else now["sheet"]["rows"][row][field]
            value = sheet["header"][field] if row is None else sheet["rows"][row][field]
            if shown == value:
                still.append(doubt_key(doubt))
            else:
                checked.append(doubt_key(doubt))  # A person typed this value, so it is theirs.
        return {"flags": flags, "open": still}

    def _record_words(self, job_id, now, words):
        words = {name: " ".join(str(words.get(name) or "").split()) for name in note.SECTIONS}
        problems = note.number_problems(words, now["sheet"], now["results"], [int(n) for n in now["left_out"]], now["start_date"])
        step = self.record.start_step(job_id, "edit", input=json.dumps({"old": now["words"], "new": words}, ensure_ascii=False))
        self.record.end_step(step, "failed" if problems else "done", details={"words": words, "problems": problems,
                             "changed": words != now["words"]}, error="Some of the note cannot be traced." if problems else None)
        return words, problems

    # Work done in the background

    def _take_turn(self) -> None:
        if not self.turn.acquire(blocking=False):
            raise Busy("The app is busy with another reply or inspection. Wait for it to finish, or stop it.")

    def _give_turn(self) -> None:
        self._active = None
        self.turn.release()

    def _start(self, job_id: str, work: Callable[[str], None]) -> None:
        """Runs work in the background. The caller holds the turn, and the work gives it back."""
        def run():
            try:
                work(job_id)
            finally:
                with self._lock:
                    self._stream = None
                    self._give_turn()

        self._stopped, self._stream, self._active = False, None, job_id
        threading.Thread(target=run, daemon=True).start()

    def _watch(self, stream) -> None:
        """Notes the reply being written, so that stop() can end it."""
        with self._lock:
            self._stream = stream
            if self._stopped:
                stream.stop()

    def _model_for(self, need: str) -> Dict[str, str]:
        choice = choose(need, self.models(), self.client.installed())
        return {"name": choice["model"]["name"], "id": choice["model"]["id"], "digest": choice["digest"],
                "reason": choice["reason"], "runtime_version": f"Ollama {self.client.version()}"}

    def _read(self, job_id: str) -> None:
        """Two readers, one after the other, then the checks."""
        png = (self.folder / job_id / "view.png").read_bytes()
        found, notes = [], []
        for need, read in [("read_scans", reader.read_text), ("read_forms", reader.read_form)]:
            if self._stopped:
                break
            step = None
            try:
                model = self._model_for(need)
                step = self.record.start_step(job_id, "read", model=model, details={"options": reader.OPTIONS})
                self.client.unload_others(model["id"])
                result = read(self.client, model["id"], png, self._watch)
                self.record.end_step(step, "done", result=result["raw"], details={"sheet": result["sheet"], "stats": result["stats"]})
                found.insert(0, (model["name"], result))  # Gemma reads last and scores best, so its value is the one shown.
            except (OllamaError, NoModel, reader.CannotRead) as problem:
                step = step or self.record.start_step(job_id, "read")
                self.record.end_step(step, "stopped" if self._stopped else "failed", error=str(problem))
                notes.append(f"Only one reader could be used, so every value is doubtful. {problem}")
            except Exception as problem:
                if step:
                    self.record.end_step(step, "failed", error="The app had an unexpected problem while reading this scan.")
                raise problem
        if self._stopped or not any(result["sheet"]["rows"] or any(result["sheet"]["header"].values()) for _, result in found):
            if not self._stopped and found:
                self.record.end_step(self.record.start_step(job_id, "check"), "failed", error="No readings were found on this scan.")
            return
        step = self.record.start_step(job_id, "check")
        try:
            both = merge(found[0][1]["sheet"], found[1][1]["sheet"] if len(found) == 2 else None)
            flags = check(both["sheet"], limits())
            text = "\n".join([result["other_text"] for _, result in found] + [result["raw"] for _, result in found]
                             + [v for _, result in found for place in [result["sheet"]["header"], *result["sheet"]["rows"]]
                                for v in place.values() if v])
            if orders := list(dict.fromkeys(instructions_in(text))):
                flags.insert(0, {"type": "instruction_in_scan", "row": None, "point_id": None, "field": None, "fix": False,
                                 "text": "The scan holds text that looks like an instruction to the app. It was not followed. "
                                         "Compare every value with the scan. The text: " + " / ".join(orders)[:600]})
            self.record.end_step(step, "done", details={**both, "flags": flags, "notes": notes, "readers": [name for name, _ in found]})
        except Exception:
            self.record.end_step(step, "failed", error="The app had an unexpected problem while checking the readings.")
            raise

    def _draft(self, job_id: str) -> None:
        """A draft, checked by code, and sent back at most twice."""
        with self._lock:
            now = self.view(job_id)
        left_out = [int(n) for n in now["left_out"]]
        found = note.gaps(now["sheet"], now["results"], left_out)
        problems: List[str] = []
        for attempt in range(1, ATTEMPTS + 1):
            step = None
            try:
                model = self._model_for("write")
                step = self.record.start_step(job_id, "draft", model=model, input=note.prompt(found, problems),
                                              details={"attempt": attempt, "options": note.OPTIONS})
                self.client.unload_others(model["id"])
                reply = note.write(self.client, model["id"], found, problems, self._watch)
                self.record.end_step(step, "done", result=reply["text"], details={"stats": reply["stats"]})
            except (OllamaError, NoModel) as problem:
                step = step or self.record.start_step(job_id, "draft")
                self.record.end_step(step, "stopped" if self._stopped else "failed", error=str(problem))
                return
            except Exception:
                if step:
                    self.record.end_step(step, "failed", error="The app had an unexpected problem while writing the draft.")
                raise
            step = self.record.start_step(job_id, "check draft")
            draft = note.parse(reply["text"])
            problems = note.draft_problems(draft, found)
            words = None if problems else note.fill(draft, found)
            if words:
                problems = note.number_problems(words, now["sheet"], now["results"], left_out, now["start_date"])
            if not problems:
                self.record.end_step(step, "done", details={"words": words, "problems": [], "attempt": attempt})
                return
            self.record.end_step(step, "failed", details={"problems": problems, "attempt": attempt}, error=(
                f"The draft failed its check {ATTEMPTS} times, so the app stopped. Try again, or write the note yourself."
                if attempt == ATTEMPTS else "The draft failed its check and was sent back."))

    def _remove_folder(self, job_id: str) -> None:
        shutil.rmtree(self.folder / job_id, ignore_errors=True)
