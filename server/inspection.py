"""The inspection job: a scan, a typed sheet or a gauge's CSV becomes a checked note, in fixed steps.

upload, read, check, confirm, calculate, draft, check the draft, approve, make the files.
A scan is read by two models. A typed sheet or a CSV is read by plain code (server/typed.py), and a
person may first have to say what each column holds. Every step after reading is the same.
A person confirms the readings and approves the note. Every step is in the job record
and is never changed afterwards, so where a job stands is worked out from its steps.
"""

import hashlib
import json
import os
import shutil
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from server import note, reader, typed
from server.chat import Busy
from server.corrosion import CannotCalculate, day
from server.jobs import JobRecord, NotFound
from server.ollama import OllamaClient, OllamaError
from server.readings import EARLIEST, HEADER, LOSS_DIFFERS, MAX_TEXT, NO_CROSS_CHECK, ROW, measurement, check, clean, instructions_in, is_reason, limits, loss_fits, make_flag, merge, same, tidy
from server.router import NoModel, choose
from server.scan import picture_of
from server.tools.inspection_files import make_files

ATTEMPTS = 3  # One draft, sent back at most twice.
# Facts that are never on the sheet and never guessed. A person may fill them in.
EXTRAS = {"department": "Department", "ref_no": "Reference file number", "cost": "Cost and shutdown impact",
          "prepared_by": "Prepared by", "reviewed_by": "Reviewed by", "approved_by": "Approved by"}


class Refused(Exception):
    """A person's request cannot be done. The message says why, and problems lists each reason.

    view is the job as it stands now, when the refusal itself was recorded in it.
    """

    def __init__(self, message: str, problems: Optional[List[str]] = None, view: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.problems, self.view = problems or [], view


def doubt_key(doubt: Dict[str, Any]) -> str:
    """A typed sheet's doubt has its own key, which changes with its values. A scan's is its place."""
    return doubt.get("key") or f"doubtful:{'' if doubt['row'] is None else doubt['row']}:{doubt['field']}"


class Inspections:
    def __init__(self, client: OllamaClient, record: JobRecord, models: Callable[[], List[Dict[str, Any]]],
                 turn: threading.Lock, folder: Path, automated: bool = False):
        self.client, self.record, self.models, self.turn, self.folder = client, record, models, turn, folder
        self.automated = automated  # A test with no person in it. Each answer is recorded as automatic.
        self._lock = threading.RLock()
        self._active: Optional[str] = None   # The job whose step is running now.
        self._stream = None
        self._stopped = False
        self._settled = False  # The running work has recorded its result, so it is too late to stop it.
        self._clear_unfinished()

    # What a person can do

    def create(self, data: bytes, name: str) -> str:
        """Keeps the original file unchanged and begins to read it. Raises BadScan if it cannot be used."""
        whole = Path(name.replace("\\", "/")).name
        name = (tidy(whole) or "scan")[:MAX_TEXT]
        if typed.is_typed(data):
            return self._create_typed(data, whole, name)
        self._take_turn()
        job_id = None
        try:
            picture = picture_of(data)  # Inside the turn, because a large picture needs a lot of memory.
            with self._lock:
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

    def _create_typed(self, data: bytes, whole: str, name: str) -> str:
        """A typed sheet or a CSV. Plain code reads it at once, so no model and no turn are needed. Raises BadSheet."""
        found = typed.read(data, whole)  # Before anything is kept, so a refused file leaves nothing behind.
        with self._lock:
            job_id = self.record.add_job("inspection", name)
            try:
                step = self.record.start_step(job_id, "upload", input=name)
                place = self.folder / job_id
                place.mkdir(parents=True, mode=0o700)
                original = place / f"original.{found['kind']}"
                original.write_bytes(data)
                os.chmod(original, 0o400)  # Nothing in the app writes to it again.
                self.record.add_file(step, "input", original)
                self.record.end_step(step, "done", details={"source": "typed", "kind": found["kind"], "file_name": tidy(whole)[:255]})
                step = self.record.start_step(job_id, "read")
                self.record.end_step(step, "done", details={
                    "reader": typed.READER[found["kind"]], "kind": found["kind"], "columns": found["columns"], "certain": found["certain"],
                    "mapping": found.get("mapping"), "notes": found["notes"], "sheet": found["sheet"]})
                if found["sheet"] is not None:  # Otherwise a person says what each column holds first.
                    self._check_typed(job_id, found)
            except BaseException:
                self.record.delete_job(job_id)
                self._remove_folder(job_id)
                raise
        return job_id

    def map_columns(self, job_id: str, mapping: Dict[str, str], version: Optional[int]) -> Dict[str, Any]:
        """A person says what each column of a CSV holds, or that it is not used. Nothing is guessed."""
        with self._lock:
            now = self._current(job_id, version)
            if now["phase"] != "map":
                raise Refused("The columns cannot be chosen at this step.")
            try:
                chosen = {int(n): field for n, field in mapping.items()}
            except (TypeError, ValueError):
                raise Refused("Say what every column holds, or that it is not used.") from None
            data = (self.folder / job_id / f"original.{now['file_kind']}").read_bytes()
            try:
                found = typed.read_csv(data, chosen)
            except typed.BadSheet as problem:
                raise Refused(str(problem)) from None
            columns = {c["column"]: c["heading"] for c in now["columns"]}
            step = self.record.start_step(job_id, "map", input=json.dumps(
                [{"column": n, "heading": columns.get(n), "field": field} for n, field in sorted(chosen.items())], ensure_ascii=False))
            self.record.end_step(step, "done", details={"mapping": found["mapping"], "automated": self.automated})
            self._check_typed(job_id, found)
        return self.view(job_id)

    def _check_typed(self, job_id: str, found: Dict[str, Any]) -> None:
        """The same checks as for a scan, on what plain code read."""
        step = self.record.start_step(job_id, "check")
        try:
            sheet = clean(found["sheet"], keep=len(found["sheet"]["rows"]))  # Every row stays, even an empty one, to be flagged.
            limit = limits()
            flags = self._bound(check(sheet, limit), sheet)
            if orders := list(dict.fromkeys(instructions_in("\n".join(found["texts"])))):
                flags.insert(0, make_flag("instruction_in_scan", None, None, None, "The file holds text that looks like an instruction to the app. "
                                          "It was not followed. Compare every value with your file. The text: " + " / ".join(orders)[:600], False))
            self.record.end_step(step, "done", details={"sheet": sheet, "doubts": self._loss_doubts(sheet), "flags": flags, "notes": found["notes"], "limits": limit,
                                                        "readers": []})
        except Exception:
            self.record.end_step(step, "failed", error="The app had an unexpected problem while checking the readings.")
            raise

    @staticmethod
    def _loss_doubts(sheet: Dict[str, Any]) -> List[Dict[str, Any]]:
        """The scan's cross-check on a typed sheet: a reading with no loss beside it, or a loss that does not add up,
        is doubtful until a person says they compared it with the file. Two readers do not apply here."""
        doubts = []
        for n, row in enumerate(sheet["rows"]):
            unsure = NO_CROSS_CHECK if measurement(row["printed_loss"])[0] is None else LOSS_DIFFERS if loss_fits(row) is False else None
            # The key holds the point and the values, so a tick given before a change never counts for the new value.
            # The location and the equipment tag are in it too, so a tick on one of two twin rows never passes to the other.
            about = lambda field: hashlib.sha256(json.dumps([row["point_id"], row.get("location"), sheet["header"].get("equipment_tag"), row[field],
                                                             row["printed_loss"], sheet["header"]["unit"]]).encode()).hexdigest()[:12]
            doubts += [{"row": n, "field": field, "seen": [row[field]], "why": unsure, "key": f"doubtful:{n}:{field}:{about(field)}"}
                       for field in ["previous", "current"] if unsure and row[field] is not None]
        return doubts

    @staticmethod
    def _bound(flags: List[Dict[str, Any]], sheet: Dict[str, Any]) -> List[Dict[str, Any]]:
        """A typed sheet's row flags, each keyed to its row's location and the equipment tag as well.
        Rows can be deleted on a typed sheet, so two rows with the same point and values could swap places.
        An answer about one must never count for the other, or for the same row once it is moved or the tag changes."""
        for flag in flags:
            if flag["row"] is not None and flag["row"] < len(sheet["rows"]):
                place = json.dumps([sheet["rows"][flag["row"]].get("location"), sheet["header"].get("equipment_tag")])
                flag["key"] += ":" + hashlib.sha256(place.encode()).hexdigest()[:12]
        return flags

    @staticmethod
    def _moved(key: str, places: Dict[int, int]) -> Optional[str]:
        """An answer's key with its row renumbered after rows were deleted, or None if its row was deleted."""
        kind, row, rest = (key.split(":", 2) + ["", ""])[:3]
        if row == "":
            return key
        try:
            return f"{kind}:{places[int(row)]}:{rest}" if int(row) in places else None
        except ValueError:
            return None

    def confirm(self, job_id: str, answer: Dict[str, Any]) -> Dict[str, Any]:
        """Records a person's corrections and answers. Goes on only when nothing is left open.

        answer holds the whole sheet, start_date, left_out {row: reason}, accepted {key of a flag: reason},
        checked [keys of doubtful values compared with the scan] and the version of the job that was on screen.
        For a typed sheet it may also hold deleted [rows]. Each row is still sent, and the deletion is recorded with its values.
        """
        with self._lock:
            now = self._current(job_id, answer.get("version"))
            if now["phase"] not in ("confirm", "approve", "ask", "rejected"):
                raise Refused("The readings cannot be changed at this step.")
            before, sent = now["sheet"], self._sheet_from(answer)
            rows = list(sent["rows"])
            deleted = self._deleted(now, answer, len(rows))
            while len(rows) > len(before["rows"]) and not any(tidy(v) for v in rows[-1].values()):
                rows.pop()  # An empty row added at the end and never filled in.
                deleted.discard(len(rows))
            sheet = clean({"header": sent["header"], "rows": rows}, keep=len(rows))
            if len(rows) < len(before["rows"]):
                raise Refused("A row cannot be removed. Leave the point out instead, with a reason." if now["source"] != "typed"
                              else "Every row must be sent. Mark a row as deleted instead.")
            start = tidy(answer.get("start_date"))
            left_out = {str(n): tidy(reason) or "" for n, reason in (answer.get("left_out") or {}).items()}
            if any(n not in map(str, range(len(rows))) for n in left_out):
                raise Refused("That point does not exist.")
            changes = self._changes(before, sheet, start, now["start_date"])
            sent_left_out, places = left_out, {n: n for n in range(len(rows))}
            if deleted:
                if any(int(n) in deleted for n in left_out):
                    raise Refused("A row cannot be both deleted and left out. Choose one.")
                # Edits to a row before it was deleted stay in the record, then the row with what it held at the end.
                changes += [{"row": n, "point": sheet["rows"][n]["point_id"], "field": "row", "old": sheet["rows"][n], "new": None, "deleted": True}
                            for n in sorted(deleted) if n < len(before["rows"])]
                kept = [n for n in range(len(rows)) if n not in deleted]
                places = {old: new for new, old in enumerate(kept)}
                sheet = {"header": sheet["header"], "rows": [sheet["rows"][n] for n in kept]}
                left_out = {str(places[int(n)]): reason for n, reason in left_out.items()}
            limit = limits()
            flags = self._flags(now, sheet, start, left_out, limit)
            # A typed sheet's doubts follow its rows as they are now. A scan's stay as the readers left them.
            doubts = self._loss_doubts(sheet) if now["source"] == "typed" else now["doubts"]
            # An answer counts only for a flag that is raised now, with these same values, on the same row.
            # An answer about a deleted row is dropped, so it can never pass to the row that takes its place.
            keys, doubtful = {f["key"] for f in flags}, {doubt_key(d) for d in doubts}
            given = {moved: v for k, v in (answer.get("accepted") or {}).items() if (moved := self._moved(str(k), places))}
            accepted = {k: (tidy(v) or "")[:300] for k, v in given.items() if k in keys}
            checked = [moved for k in dict.fromkeys(answer.get("checked") or []) if (moved := self._moved(str(k), places)) in doubtful]
            still = self._open_questions({**now, "doubts": doubts}, sheet, flags, left_out, accepted, checked)
            for change in changes:
                change["suggested_by"] = self._suggested_by(now, change, sheet["header"]["unit"])
            self._take_turn()
            working = False
            try:
                step = self.record.start_step(job_id, "confirm", input=json.dumps(
                    {"changes": changes, "left_out": sent_left_out, "accepted": accepted, "checked": checked,
                     **({"deleted": sorted(deleted)} if deleted else {})}, ensure_ascii=False))  # Rows numbered as the person saw them.
                self.record.end_step(step, "stopped" if still else "done", details={
                    "sheet": sheet, "start_date": start, "left_out": left_out, "accepted": accepted, "checked": checked,
                    **({"doubts": doubts} if now["source"] == "typed" else {}),
                    "flags": flags, "open": still, "limits": limit, "automated": self.automated},
                    error=None if not still else "One thing still needs an answer." if len(still) == 1
                    else f"{len(still)} things still need an answer.")
                if not still:
                    step = self.record.start_step(job_id, "calculate")
                    try:
                        results = note.calculate(sheet, start, [int(n) for n in left_out])
                    except CannotCalculate as problem:
                        self.record.end_step(step, "failed", error=str(problem))
                    else:
                        self.record.end_step(step, "done", details={"results": results})
                        self._start(job_id, self._draft)
                        working = True
            finally:
                if not working:
                    self._give_turn()
        return self.view(job_id)

    def again(self, job_id: str, version: Optional[int]) -> Dict[str, Any]:
        """Repeats the step that failed: the reading, or the draft."""
        with self._lock:
            now = self._current(job_id, version)
            if now["source"] == "typed" and now["phase"] == "read_failed":
                raise Refused("A typed sheet is read by plain code, so reading it again gives the same result. Upload the file again.")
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

    def save_words(self, job_id: str, words: Dict[str, str], version: Optional[int]) -> Dict[str, Any]:
        """Records a person's own words and checks every number in them."""
        with self._lock:
            now = self._current(job_id, version)
            if now["phase"] not in ("approve", "ask"):
                raise Refused("The note cannot be edited at this step.")
            self._record_words(job_id, now, words)
        return self.view(job_id)

    def decide(self, job_id: str, decision: str, words: Dict[str, str], extras: Dict[str, str], reason: str,
               version: Optional[int]) -> Dict[str, Any]:
        """Approves or rejects the note. Only an approval makes files."""
        with self._lock:
            now = self._current(job_id, version)
            if now["phase"] not in ("approve", "ask"):
                raise Refused("There is no note waiting for a decision.")
            if decision == "reject":
                step = self.record.start_step(job_id, "reject", input=tidy(reason) or "")
                self.record.end_step(step, "done", details={"automated": self.automated})
                return self.view(job_id)
            if decision != "approve":
                raise Refused("The decision must be approve or reject.")
            extras = {name: (tidy(extras.get(name)) or "")[:300] for name in EXTRAS}
            # The check runs again on exactly the words being approved, edited or not.
            words, problems = self._record_words(job_id, now, words)
            problems += [f"{EXTRAS[name]}: \"{claim.group()}\" refers to a standard or code. None is loaded, so none may be cited."
                         for name, value in extras.items() if (claim := note.STANDARDS.search(value))]
            if problems:
                raise Refused("The note was not approved, because some of it cannot be traced.", problems, self.view(job_id))
            step = self.record.start_step(job_id, "approve", input=json.dumps(extras, ensure_ascii=False))
            self.record.end_step(step, "done", details={"words": words, "extras": extras, "automated": self.automated})
            step = self.record.start_step(job_id, "files")
            # Files have their own folder until every one is made. If the app closes first, the folder goes at the next start.
            place = self._files_folder(job_id, step)
            try:
                place.mkdir(mode=0o700)
                for path in make_files(place, self.record.job(job_id), self.view(job_id), words, extras, step):
                    self.record.add_file(step, "output", path)
                self.record.end_step(step, "done")
            except Exception as problem:
                shutil.rmtree(place, ignore_errors=True)
                self.record.end_step(step, "failed", error=f"The files could not be made: {problem}")
        return self.view(job_id)

    def stop(self, job_id: str) -> bool:
        with self._lock:
            if self._active != job_id or self._settled:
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
        if self.view(job_id)["source"] == "typed":
            raise NotFound("A typed sheet has no scan to show.")
        return self.folder / job_id / "view.png"

    def file(self, job_id: str, file_id: int) -> Path:
        """A file made by an approved job."""
        for step in self._job(job_id)["steps"]:
            for found in step["files"]:
                if found["id"] == file_id and found["direction"] == "output" and step["state"] == "done":
                    return Path(found["path"])
        raise NotFound("That file does not exist.")

    def _files_folder(self, job_id: str, step: int) -> Path:
        return self.folder / job_id / f"files_{step}"

    def _clear_unfinished(self) -> None:
        """Removes files whose step never finished, so that no approved note is left without an approval."""
        for job in self.record.list_jobs("inspection"):
            for step in self.record.job(job["id"])["steps"]:
                if step["name"] == "files" and step["state"] != "done":
                    shutil.rmtree(self._files_folder(job["id"], step["id"]), ignore_errors=True)

    # Where a job stands

    def _job(self, job_id: str) -> Dict[str, Any]:
        job = self.record.job(job_id)
        if job["kind"] != "inspection":
            raise NotFound("That job does not exist.")
        return job

    def _current(self, job_id: str, version: Optional[int]) -> Dict[str, Any]:
        """The job as it stands. Refused if the person's page showed an earlier state of it."""
        now = self.view(job_id)
        if version != now["version"]:
            raise Refused("This job has changed since your page showed it, perhaps in another tab. Open the job again and look at it first.")
        return now

    def view(self, job_id: str) -> Dict[str, Any]:
        """Everything the page needs, worked out from the recorded steps."""
        with self._lock:
            job, busy = self._job(job_id), self._active == job_id
            now: Dict[str, Any] = {
                "id": job_id, "title": job["title"], "busy": busy, "version": job["steps"][-1]["id"] if job["steps"] else 0, "phase": "read_failed", "message": None, "sheet": None,
                "doubts": [], "flags": [], "open": [], "notes": [], "start_date": None, "left_out": {}, "accepted": {},
                "checked": [], "results": None, "words": None, "problems": [], "extras": {}, "files": [],
                "read_sheet": None, "limits": None, "readers": [], "automated": False, "confirmed_by_test": False, "approved_by_test": False,
                "rejected_by_test": False, "automating": self.automated,  # automating: whether the next answer, still to come, is automatic.
                "source": "scan", "file_kind": None, "file_name": job["title"], "columns": None, "mapping": None, "certain": None}
            for step in job["steps"]:
                done, details = step["state"] == "done", step["details"]
                name = step["name"]
                now["automated"] = now["automated"] or bool(details.get("automated"))
                if name == "upload":
                    now.update(source=details.get("source", "scan"), file_kind=details.get("kind"), file_name=details.get("file_name") or job["title"])
                elif name == "read":
                    now.update(phase="read_failed", message=None if done else step["error"])
                    if done and details.get("reader") in typed.READER.values():
                        now.update(columns=details["columns"], mapping=details["mapping"], certain=details["certain"])
                        if details["sheet"] is None:
                            now["phase"] = "map"
                elif name == "map":
                    now.update(mapping=details.get("mapping"), phase="read_failed")
                elif name == "check":
                    now.update(phase="confirm" if done else "read_failed", message=step["error"])
                    if done:
                        now.update({k: details[k] for k in ("sheet", "doubts", "notes")}, start_date=None, left_out={},
                                   accepted={}, checked=[], results=None, words=None, read_sheet=details["sheet"],
                                   flags=self._keyed(details["flags"]), limits=details.get("limits"), readers=details.get("readers", []))
                        now["open"] = [f["key"] for f in now["flags"]] + [doubt_key(d) for d in details["doubts"]]
                elif name == "confirm":
                    now["confirmed_by_test"] = bool(details.get("automated"))
                    now.update(phase="confirm", message=step["error"] or "The app stopped before it could calculate. Confirm the readings again.",
                               results=None, words=None, problems=[])
                    if "sheet" in details:
                        now.update({k: details[k] for k in ("sheet", "start_date", "left_out", "accepted", "checked", "flags", "open", "limits", "doubts")
                                    if k in details})
                        now["flags"] = self._keyed(now["flags"])
                elif name == "calculate":
                    now.update(phase="ask" if done else "confirm", message=step["error"], results=details.get("results"))
                elif name == "draft":
                    now.update(phase="ask", message=step["error"], words=None)
                elif name in ("check draft", "edit"):
                    if name == "edit" or done:
                        now["words"] = details.get("words")
                    now.update(phase="approve" if done else "ask", problems=details.get("problems", []), message=step["error"])
                elif name == "reject":
                    now.update(phase="rejected", message=None, rejected_by_test=bool(details.get("automated")))
                elif name == "approve":
                    now.update(extras=details.get("extras", {}), approved_by_test=bool(details.get("automated")))
                elif name == "files":
                    now.update(phase="done" if done else "approve", message=step["error"], files=step["files"] if done else [])
            if now["phase"] not in ("done", "rejected"):  # A finished job stays what it was. In any other, the next answer is automatic.
                now["automated"] = now["automated"] or self.automated
            if busy:
                now["phase"] = "reading" if now["sheet"] is None or not any(s["name"] == "confirm" for s in job["steps"]) else "drafting"
            now["steps"] = [{"name": s["name"], "state": s["state"], "started": s["started"], "finished": s["finished"],
                             "error": s["error"], "model": s["model_name"], "automated": bool(s["details"].get("automated"))} for s in job["steps"]]
            if now["results"] and now["phase"] in ("approve", "ask"):
                now["phrases"] = note.phrases(now["sheet"], now["results"], [int(n) for n in now["left_out"]], now["start_date"])
            if now["results"]:
                unit = now["sheet"]["header"]["unit"]
                now["table"] = [{"point": r["point_id"], "location": r["location"], "previous": r["previous"], "current": r["current"],
                                 "loss": r["loss"], "short_term": note.rate_text(r["short_term"], unit),
                                 "long_term": note.rate_text(r["long_term"], unit), "basis": note.BASIS[r["basis"]],
                                 "life": note.life_text(r["remaining_years"])} for r in now["results"]]
            now["upload"] = next((f for s in job["steps"] if s["name"] == "upload" for f in s["files"]), None)
            return now

    @staticmethod
    def _keyed(flags: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Flags recorded by an early version have no key, so one is made. An answer given then must be given again."""
        return [f if "key" in f else make_flag(f["type"], f["row"], f["point_id"], f["field"], f["text"], f["fix"]) for f in flags]

    # Checks on what a person sent

    @staticmethod
    def _sheet_from(answer: Dict[str, Any]) -> Dict[str, Any]:
        sheet = answer.get("sheet")
        if (not isinstance(sheet, dict) or not isinstance(sheet.get("header"), dict) or not isinstance(sheet.get("rows"), list)
                or any(not isinstance(row, dict) for row in sheet["rows"])):
            raise Refused("The readings were not sent in full.")
        return sheet

    @staticmethod
    def _deleted(now, answer, count: int) -> set:
        """The rows a person deleted. Only a typed sheet's rows may be deleted: a scan's row is left out, with a reason."""
        deleted = answer.get("deleted") or []
        if not deleted:
            return set()
        if now["source"] != "typed":
            raise Refused("A row cannot be removed. Leave the point out instead, with a reason.")
        if not isinstance(deleted, list) or any(isinstance(n, bool) or not isinstance(n, int) or not 0 <= n < count for n in deleted):
            raise Refused("That row does not exist.")
        return set(deleted)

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

    @staticmethod
    def _suggested_by(now, change, unit: Optional[str]) -> Optional[str]:
        """The one reader that saw the value a person typed or accepted for a field that was left empty."""
        # The same tidying as for the confirmed value, where "6.0 mm" is "6.0" once the sheet is in mm.
        plain = lambda text: clean({"header": {"unit": unit, change["field"]: text}})["header"][change["field"]]
        for doubt in now["doubts"]:
            if change["row"] is None and doubt["row"] is None and doubt["field"] == change["field"] and doubt.get("suggestion") \
                    and change["new"] and same(change["field"], plain(doubt["suggestion"]), change["new"]):
                seen = next(n for n, value in enumerate(doubt["seen"]) if value is not None)
                return now["readers"][seen] if seen < len(now["readers"]) else "one reader"
        return None

    @staticmethod
    def _flags(now, sheet, start, left_out, limit) -> List[Dict[str, Any]]:
        """Every flag on the sheet as a person sent it."""
        skip = {int(n) for n in left_out}
        flags = [f for f in now["flags"] if f["type"] == "instruction_in_scan"] + check(sheet, limit, left_out=skip)
        for n, reason in left_out.items():
            if not is_reason(reason):
                flags.append(make_flag("reason_missing", int(n), sheet["rows"][int(n)]["point_id"], "point_id", "Say why this point is left out.", True))
        if len(skip) == len(sheet["rows"]):
            flags.append(make_flag("no_readings", None, None, "point_id", "Every point is left out, so there is nothing to calculate.", True))
        seen, unit = now["read_sheet"]["header"]["unit"], sheet["header"]["unit"]
        if seen in ("mm", "in") and unit in ("mm", "in") and seen != unit:
            flags.append(make_flag("unit_changed", None, None, "unit", f"The app read the unit as {seen}, and it is now {unit}. "
                                   f"Every number on the sheet now counts as {unit}. None was converted.", False))
        if now["source"] == "typed":
            Inspections._bound([f for f in flags if f["type"] != "instruction_in_scan"], sheet)
        if start is not None:
            try:
                right = EARLIEST <= day(start, "first date") < day(sheet["header"]["previous_date"], "previous date")
            except CannotCalculate:
                right = False
            if not right:
                flags.append(make_flag("wrong_date", None, None, "start_date", "The date of the nominal thickness must be a real date, YYYY-MM-DD, "
                                       f"from {EARLIEST.year} on and before the previous inspection.", True))
        return flags

    @staticmethod
    def _open_questions(now, sheet, flags, left_out, accepted, checked) -> List[str]:
        """The flags and doubtful values that a person has not answered."""
        still = []
        for flag in flags:
            reason = accepted.get(flag["key"])
            # An empty cell only needs a tick. Anything stranger needs a reason in words.
            answered = not flag["fix"] and reason is not None and (flag["type"] == "missing" or is_reason(reason))
            if not answered:
                still.append(flag["key"])
        for doubt in now["doubts"]:
            row, field = doubt["row"], doubt["field"]
            if str(row) in left_out or doubt_key(doubt) in checked:
                continue
            if now["source"] == "typed":  # Every value is the person's own. Only the tick says it was compared with the file.
                still.append(doubt_key(doubt))
                continue
            if doubt["why"] == LOSS_DIFFERS and sheet["rows"][row]["printed_loss"] == now["read_sheet"]["rows"][row]["printed_loss"] \
                    and loss_fits(sheet["rows"][row]):
                continue  # A person corrected the other reading, and now the loss on the sheet agrees.
            at = lambda place: place["header"][field] if row is None else place["rows"][row][field]
            if at(sheet) == at(now["read_sheet"]):  # Otherwise a person typed this value, so it is theirs.
                still.append(doubt_key(doubt))
        return still

    def _record_words(self, job_id, now, words):
        words = {name: tidy(words.get(name)) or "" for name in note.SECTIONS}
        problems = note.number_problems(words, now["sheet"], now["results"], [int(n) for n in now["left_out"]], now["start_date"])
        if self.automated and (said := note.claims(" ".join(words.values()))):  # An automated run never says that somebody did something.
            problems.append(f"\"{said[0]}\": the app records who confirmed or approved what.")
        step = self.record.start_step(job_id, "edit", input=json.dumps({"old": now["words"], "new": words}, ensure_ascii=False))
        self.record.end_step(step, "failed" if problems else "done", details={"words": words, "problems": problems,
                             "automated": self.automated, "changed": words != now["words"]}, error="Some of the note cannot be traced." if problems else None)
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

        self._stopped, self._settled, self._stream, self._active = False, False, None, job_id
        threading.Thread(target=run, daemon=True).start()

    def _settle(self, step: int, details: Dict[str, Any]) -> None:
        """Records the result of the running work, unless a person stopped it first."""
        with self._lock:
            if self._stopped:
                self.record.end_step(step, "stopped", error="You stopped this step.")
            else:
                self.record.end_step(step, "done", details=details)
                self._settled = True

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
            limit = limits()
            flags = check(both["sheet"], limit)
            text = "\n".join([result["other_text"] for _, result in found] + [result["raw"] for _, result in found]
                             + [v for _, result in found for place in [result["sheet"]["header"], *result["sheet"]["rows"]]
                                for v in place.values() if v])
            if orders := list(dict.fromkeys(instructions_in(text))):
                flags.insert(0, make_flag("instruction_in_scan", None, None, None, "The scan holds text that looks like an instruction to the app. "
                                          "It was not followed. Compare every value with the scan. The text: " + " / ".join(orders)[:600], False))
            self._settle(step, {**both, "flags": flags, "notes": notes, "limits": limit, "readers": [name for name, _ in found]})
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
            shown = problems
            if words and (shown := note.number_problems(words, now["sheet"], now["results"], left_out, now["start_date"])):
                # These reasons may quote names from the scan, so the model is told only that the check failed.
                problems = [note.FAILED_NUMBERS]
            if not shown:
                self._settle(step, {"words": words, "problems": [], "attempt": attempt})
                return
            self.record.end_step(step, "failed", details={"problems": shown, "attempt": attempt}, error=(
                f"The draft failed its check {ATTEMPTS} times, so the app stopped. Try again, or write the note yourself."
                if attempt == ATTEMPTS else "The draft failed its check and was sent back."))
            if self._stopped:
                return

    def _remove_folder(self, job_id: str) -> None:
        shutil.rmtree(self.folder / job_id, ignore_errors=True)
