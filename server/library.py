"""The document library for Ask documents: import, pages, passages and search.

A document is kept unchanged, with its SHA-256. Plain code reads its text page by page and
splits each page into passages. A passage never crosses a page, so every passage has exactly
one page, and the section heading above it where the document has one. Text inside a document
is data. Nothing in it is ever followed as an instruction.

Search combines two lists. Keyword search (SQLite's FTS5, ranked by BM25) finds passages that
share words with the question. Search by meaning compares numbers that the local embedding model
gives for the question and for each passage. The two rankings are merged by reciprocal rank
fusion, so neither list's scores need to be comparable.
"""

import array
import hashlib
import io
import logging
import math
import os
import re
import shutil
import sqlite3
import threading
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.jobs import now

MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 500
MAX_PAGE_CHARACTERS = 20000  # More text than this on one page is cut, and the library says so.
PASSAGE_CHARACTERS = 900     # A passage ends before it grows past this.
PARAGRAPH_BREAK = 350        # A blank line ends a passage once it holds this much.
TOP = 6                      # Passages given to the model that answers.
FUSION_K = 60                # The usual constant of reciprocal rank fusion.
EMBED_BATCH = 16
PAGE_PICTURE = 1400          # Longest side, in dots, of a page drawn for the viewer.

KINDS = {"pdf": "PDF", "text": "Plain text"}
NOT_SUPPORTED = ("Only PDF files and plain text files (.txt or .md) can be imported for now. "
                 "Word, Excel and pictures of pages are not available yet.")

# How the embedding model is told what the question is for. Passages are embedded without it.
QUERY_TASK = "Instruct: Given a question, retrieve passages from the documents that answer the question\nQuery: "

TABLES = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    sha256 TEXT NOT NULL UNIQUE,
    size INTEGER NOT NULL,
    pages INTEGER NOT NULL,
    added TEXT NOT NULL,
    empty_pages TEXT NOT NULL DEFAULT '',
    cut_pages TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS pages (
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page INTEGER NOT NULL,
    text TEXT NOT NULL,
    PRIMARY KEY (document_id, page)
);
CREATE TABLE IF NOT EXISTS passages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page INTEGER NOT NULL,
    start INTEGER NOT NULL,
    end INTEGER NOT NULL,
    section TEXT,
    text TEXT NOT NULL,
    vector BLOB,
    vector_model TEXT,
    vector_digest TEXT
);
CREATE INDEX IF NOT EXISTS passages_by_document ON passages(document_id, page);
CREATE VIRTUAL TABLE IF NOT EXISTS passage_words USING fts5(text, section, title, tokenize = "porter unicode61 remove_diacritics 2");
"""

# Words too common to help a keyword search.
STOP = set("""a an and are as at be been being but by can could did do does doing for from had has have how
i if in into is it its may me might must my no not of on or our shall should so than that the their them then
there these they this those to was we were what when where which who whom whose why will with would you your
about after again any all also before between both each few more most other out over same some such only own
very just tell give find show please says say said used use using""".split())

HEADING = re.compile(
    r"(?i:section|chapter|part|appendix|annex|schedule)\s+[\w.]+\b.*"  # Section 4, Appendix B
    r"|\d{1,2}(?:\.\d{1,2}){0,3}\.?\s+[A-Z][^\n]*"                    # 3 Inspection intervals, 4.2 Casing bolts
    r"|#{1,6}\s+\S.*")                                                  # A Markdown heading
# A minus sign counts only where it is not joined to a word, so the 310 of "E-310" is not -310.
NUMBER = re.compile(r"(?:(?<![\w)\]])[-\u2212])?\d+(?:[.,]\d+)*")
NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
SCALE_WORDS = {"hundred": 100, "thousand": 1000, "million": 1000000, "dozen": 12}
ALONE_WORDS = {"half": 0.5, "twice": 2}
_WORD = "|".join(sorted([*NUMBER_WORDS, *SCALE_WORDS], key=len, reverse=True))
NUMBER_PHRASE = re.compile(rf"(?i)\b(?:{_WORD})(?:[ \t-]+(?:{_WORD}))*\b|\b(?:{'|'.join(ALONE_WORDS)})\b")
# Units a number is given in. A number in a sentence that is followed by one of these must stand with the same
# unit in the copied words. Short words that are often not units, such as "in", "a" or "s", are left out.
UNIT = re.compile(
    r"\s*(bar\s?\(\s?g\s?\)|barg|bar\s?\(\s?a\s?\)|bara|bar|psig|psia|psi|kpa|mpa|pa|"
    r"[u\u00b5\u03bc]s/cm|ms/cm|ppm|ppb|%|percent|per\s?cent|"
    r"\u00b0\s?[cf]|deg(?:ree)?s?\s?[cf]\b|degrees?|mm|cm|km|m|inch(?:es)?|ft|feet|nm|n\u00b7m|kg|tonnes?|"
    r"litres?|liters?|ml|m3|m\u00b3|rpm|kw|mw|kv|hz|"
    r"seconds?|secs?|minutes?|mins?|hours?|hrs?|h|days?|weeks?|months?|years?|yrs?|shifts?|cycles?)(?![\w/])",
    re.IGNORECASE)
UNIT_NAMES = {"barg": "bar(g)", "bara": "bar(a)", "percent": "%", "percent_": "%", "sec": "second", "min": "minute",
              "hr": "hour", "h": "hour", "yr": "year", "inche": "inch", "feet": "ft", "liter": "litre", "tonne": "tonne",
              "m\u00b3": "m3", "n\u00b7m": "nm"}


class BadDocument(Exception):
    """This file cannot be imported. The message is fit to show to a person."""


# Reading

def kind_of(data: bytes, name: str) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith((b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff", b"\xd0\xcf\x11\xe0")) or b"\x00" in data[:8192]:
        raise BadDocument(NOT_SUPPORTED)
    if Path(name).suffix.lower() not in (".txt", ".md", ".text", ".markdown", ""):
        raise BadDocument(NOT_SUPPORTED)
    return "text"


def tidy_page(text: str) -> str:
    """The page as one plain text: the same letters, with odd spaces and control characters made plain."""
    text = unicodedata.normalize("NFKC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(c if c in "\n\t" or unicodedata.category(c)[0] != "C" else " " for c in text)
    return "\n".join(line.rstrip() for line in text.split("\n")).strip("\n")


def read_pdf(data: bytes) -> List[str]:
    """The text of every page, read by plain code (pypdf). A page that is only a picture has no text."""
    try:
        from pypdf import PdfReader
    except ImportError:
        raise BadDocument("The PDF reader (the pypdf package) is not installed, so PDF files cannot be imported.") from None
    logging.getLogger("pypdf").setLevel(logging.ERROR)  # A damaged file is reported to the person, not printed.
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise BadDocument("The PDF is locked with a password.")
        count = len(reader.pages)
    except BadDocument:
        raise
    except Exception:
        raise BadDocument("The PDF is damaged and cannot be opened.") from None
    if count == 0:
        raise BadDocument("The PDF has no pages.")
    if count > MAX_PAGES:
        raise BadDocument(f"The PDF has {count} pages. At most {MAX_PAGES} can be imported.")
    texts = []
    for page in reader.pages:
        try:
            texts.append(page.extract_text() or "")
        except Exception:
            texts.append("")
    return texts


def read_text(data: bytes) -> List[str]:
    """A text file's pages. A form feed starts a new page, as it does on a printer. Without one it is one page."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BadDocument("This text file is not in UTF-8, so it cannot be read. Save it as UTF-8 and import it again.") from None
    pages = text.split("\f")
    if len(pages) > MAX_PAGES:
        raise BadDocument(f"The file has {len(pages)} pages. At most {MAX_PAGES} can be imported.")
    return pages


def heading_of(line: str) -> Optional[str]:
    """The line as a section heading, or None. Numbered steps end with a full stop, so they are not headings."""
    line = line.strip()
    if not 3 <= len(line) <= 90 or line.endswith((".", ",", ";", ":")) or not HEADING.fullmatch(line):
        return None
    words = line.lstrip("#").split()
    if len(words) > 10:
        return None
    return " ".join(words)


def furniture_of(pages: List[str]) -> set:
    """Lines printed on most pages, such as a running title or "Page 3 of 9". They are not headings."""
    if len(pages) < 3:
        return set()
    seen: Dict[str, int] = {}
    for text in pages:
        for line in {re.sub(r"\d+", "#", line.strip().lower()) for line in text.split("\n") if line.strip()}:
            seen[line] = seen.get(line, 0) + 1
    return {line for line, count in seen.items() if count > len(pages) / 2}


def passages_of(pages: List[str]) -> List[Dict[str, Any]]:
    """Every page split into passages of whole lines. Each knows its page, its place on the page and its section."""
    furniture = furniture_of(pages)
    found: List[Dict[str, Any]] = []
    section: Optional[str] = None
    for number, text in enumerate(pages, 1):
        current: List[Tuple[int, int]] = []  # (start, end) of each line in the passage.
        opened_by: Optional[str] = section

        def flush():
            if current and text[current[0][0]:current[-1][1]].strip():
                found.append({"page": number, "start": current[0][0], "end": current[-1][1], "section": opened_by,
                              "text": text[current[0][0]:current[-1][1]]})
            current.clear()

        place = 0
        for line in text.split("\n"):
            start, end = place, place + len(line)
            place = end + 1
            for piece_start, piece_end in pieces(text, start, end):
                plain = text[piece_start:piece_end].strip()
                if not plain:
                    if current and current[-1][1] - current[0][0] >= PARAGRAPH_BREAK:
                        flush()
                    continue
                if re.sub(r"\d+", "#", plain.lower()) in furniture:
                    continue
                if (title := heading_of(plain)) is not None:
                    flush()
                    section = title
                if current and piece_end - current[0][0] > PASSAGE_CHARACTERS:
                    flush()
                if not current:
                    opened_by = section
                current.append((piece_start, piece_end))
        flush()
    return found


def pieces(text: str, start: int, end: int) -> List[Tuple[int, int]]:
    """A line, or a very long line cut after its sentences, so no piece is longer than a passage."""
    if end - start <= PASSAGE_CHARACTERS:
        return [(start, end)]
    cuts, begin = [], start
    while end - begin > PASSAGE_CHARACTERS:
        window = text[begin:begin + PASSAGE_CHARACTERS]
        stop = max(window.rfind(". "), window.rfind("; "), window.rfind(" "))
        stop = begin + (stop + 1 if stop > PASSAGE_CHARACTERS // 3 else PASSAGE_CHARACTERS)
        cuts.append((begin, stop))
        begin = stop
    return cuts + [(begin, end)]


# Matching words and quotes

def visible(text: str) -> str:
    """text without control characters, unassigned code points or invisible direction marks, which could hide what a
    file name says or break a Word file that shows it. Joiners used inside words and emoji are kept."""
    return "".join(c if c not in "\t\n\r\x0b\x0c" else " " for c in text
                   if unicodedata.category(c) not in ("Cc", "Cs", "Cn", "Co", "Cf") or c in "\t\n\r\x0b\x0c\u200c\u200d")


def words_of(text: str) -> List[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).lower())


def plain_with_places(text: str) -> Tuple[str, List[int]]:
    """Lower case, one kind of dash and quote mark, and single spaces, with the place of each letter in text."""
    out, places = [], []
    swap = {"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
            "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00ad": ""}
    for index, char in enumerate(text):
        for c in unicodedata.normalize("NFKC", swap.get(char, char)).lower():
            if c.isspace():
                if out and out[-1] != " ":
                    out.append(" ")
                    places.append(index)
                continue
            out.append(c)
            places.append(index)
    while out and out[-1] == " ":
        out.pop()
        places.pop()
    return "".join(out), places


def plain(text: str) -> str:
    return plain_with_places(text)[0].strip()


def locate(quote: str, text: str) -> Optional[Tuple[int, int]]:
    """Where a quote is in text, as (start, end) in text, ignoring case, spacing and the kind of dash."""
    flat, places = plain_with_places(text)
    wanted = plain(quote).strip(" .,;:\"'")
    if not wanted:
        return None
    found = flat.find(wanted)
    if found < 0:
        return None
    return places[found], places[found + len(wanted) - 1] + 1


def _number(value: float) -> str:
    text = f"{value:.10f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _spoken(words: str) -> str:
    """A number written in words, such as "six", "twenty-four" or "two hundred", as digits."""
    parts = [w for w in re.split(r"[\s-]+", words.lower()) if w]
    if len(parts) == 1 and parts[0] in ALONE_WORDS:
        return _number(ALONE_WORDS[parts[0]])
    total, current = 0, 0
    for word in parts:
        if word in NUMBER_WORDS:
            current += NUMBER_WORDS[word]
        elif word in ("hundred", "dozen"):
            current = (current or 1) * SCALE_WORDS[word]
        else:
            total, current = total + (current or 1) * SCALE_WORDS[word], 0
    return _number(total + current)


def quantities(text: str) -> List[Dict[str, Any]]:
    """Every number in text, in digits or in words, with its sign, the unit just after it if any, and its place.

    Places are in the NFKC form of text. "4,000" and "4000" are the same, "0.50" and "0.5" too, and "six" is 6.
    """
    text = unicodedata.normalize("NFKC", text)
    found = []
    for match in NUMBER.finditer(text):
        raw = match.group().replace("\u2212", "-").replace(",", "")
        sign = "-" if raw.startswith("-") else ""
        whole, _, part = raw.lstrip("-").partition(".")
        part = part.rstrip("0")
        value = str(int(whole)) + (f".{part}" if part else "")
        found.append({"value": ("" if value == "0" else sign) + value, "start": match.start(), "end": match.end()})
    for match in NUMBER_PHRASE.finditer(text):
        found.append({"value": _spoken(match.group()), "start": match.start(), "end": match.end()})
    found.sort(key=lambda q: q["start"])
    for quantity in found:
        unit = UNIT.match(text, quantity["end"])
        quantity["unit"] = unit_name(unit.group(1)) if unit else None
    return found


def unit_name(unit: str) -> str:
    """One spelling for each unit: "months" and "month", "bar (g)" and "barg", "%" and "percent"."""
    name = re.sub(r"\s+", "", unit.lower()).replace("\u00b5", "u").replace("\u03bc", "u")
    if name.startswith("deg") and name[-1] in "cf" and name not in ("degree", "degrees"):
        name = "\u00b0" + name[-1]
    if len(name) > 3 and name.endswith("s") and not name.endswith("/cm"):
        name = name[:-1]
    elif name in ("hrs", "mins", "secs", "yrs"):
        name = name[:-1]
    return UNIT_NAMES.get(name, UNIT_NAMES.get(name + "_", name))


def numbers_in(text: str) -> List[str]:
    """Every number, written plainly, with its sign: "4,000" and "4000" are the same, "0.50" and "0.5", "six" and "6"."""
    return [quantity["value"] for quantity in quantities(text)]


# Numbers for search by meaning

def packed(vector: List[float]) -> bytes:
    length = math.sqrt(sum(x * x for x in vector)) or 1.0
    return array.array("f", [x / length for x in vector]).tobytes()


def unpacked(data: bytes) -> array.array:
    vector = array.array("f")
    vector.frombytes(data)
    return vector


def embedding_text(name: str, section: Optional[str], text: str) -> str:
    """What the embedding model reads for a passage: where it is from, then the passage itself."""
    return f"Document: {name}\n" + (f"Section: {section}\n" if section else "") + text


class Library:
    def __init__(self, database: Path, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.close(os.open(database, os.O_CREAT | os.O_RDWR, 0o600))
        os.chmod(database, 0o600)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(database, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA secure_delete = ON")
        self._db.executescript(TABLES)
        self._clear_unfinished()

    def close(self) -> None:
        self._db.close()

    def _rows(self, query: str, *values) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._db.execute(query, values)]

    def _clear_unfinished(self) -> None:
        """Folders without a document are from an import that the app did not finish."""
        known = {row["id"] for row in self._rows("SELECT id FROM documents")}
        for place in self.folder.iterdir():
            if place.is_dir() and not place.is_symlink() and place.name not in known and re.fullmatch(r"[0-9a-f]{32}", place.name):
                shutil.rmtree(place)

    # Documents

    def add(self, data: bytes, name: str) -> Dict[str, Any]:
        """Keeps the file unchanged, reads its pages and indexes its passages by keyword. Raises BadDocument."""
        name = (" ".join(Path(visible(name).replace("\\", "/")).name.split()) or "document")[:120]
        if not data:
            raise BadDocument("The file is empty.")
        if len(data) > MAX_BYTES:
            raise BadDocument(f"The file is larger than {MAX_BYTES // 1024 // 1024} MB.")
        kind = kind_of(data, name)
        sha256 = hashlib.sha256(data).hexdigest()
        with self._lock:
            same = self._rows("SELECT name FROM documents WHERE sha256 = ?", sha256)
        if same:
            raise BadDocument(f"This file is already in the library, as {same[0]['name']}.")
        raw = read_pdf(data) if kind == "pdf" else read_text(data)
        cut = [n for n, text in enumerate(raw, 1) if len(text) > MAX_PAGE_CHARACTERS]
        pages = [tidy_page(text[:MAX_PAGE_CHARACTERS]) for text in raw]
        empty = [n for n, text in enumerate(pages, 1) if not text.strip()]
        if len(empty) == len(pages):
            raise BadDocument("No text could be read from this file. A scanned page is only a picture, and reading "
                              "pictures of pages is not available yet for documents.")
        found = passages_of(pages)
        document_id = uuid.uuid4().hex
        place = self.folder / document_id
        with self._lock:
            try:
                place.mkdir(mode=0o700)
                original = place / f"original.{'pdf' if kind == 'pdf' else 'txt'}"
                original.write_bytes(data)
                os.chmod(original, 0o400)  # Nothing in the app writes to it again.
                with self._db as db:
                    db.execute("INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               (document_id, name, kind, sha256, len(data), len(pages), now(),
                                ",".join(map(str, empty)), ",".join(map(str, cut))))
                    db.executemany("INSERT INTO pages VALUES (?, ?, ?)",
                                   [(document_id, n, text) for n, text in enumerate(pages, 1)])
                    title = " ".join(words_of(Path(name).stem))
                    for passage in found:
                        passage_id = db.execute(
                            "INSERT INTO passages (document_id, page, start, end, section, text) VALUES (?, ?, ?, ?, ?, ?)",
                            (document_id, passage["page"], passage["start"], passage["end"], passage["section"],
                             passage["text"])).lastrowid
                        db.execute("INSERT INTO passage_words (rowid, text, section, title) VALUES (?, ?, ?, ?)",
                                   (passage_id, passage["text"], passage["section"] or "", title))
            except BaseException:
                shutil.rmtree(place, ignore_errors=True)
                raise
        return self.document(document_id)

    def documents(self) -> List[Dict[str, Any]]:
        with self._lock:
            found = self._rows("SELECT * FROM documents ORDER BY added DESC, rowid DESC")
            counts = {row["document_id"]: row for row in self._rows(
                "SELECT document_id, COUNT(*) AS passages, COUNT(vector) AS by_meaning, "
                "GROUP_CONCAT(DISTINCT vector_digest) AS digests FROM passages GROUP BY document_id")}
        return [self._shown(row, counts.get(row["id"])) for row in found]

    def document(self, document_id: str) -> Dict[str, Any]:
        found = [d for d in self.documents() if d["id"] == document_id]
        if not found:
            raise KeyError(document_id)
        return found[0]

    @staticmethod
    def _shown(row: Dict[str, Any], counts: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        counts = counts or {"passages": 0, "by_meaning": 0, "digests": None}
        return {**row, "kind_name": KINDS[row["kind"]], "passages": counts["passages"], "by_meaning": counts["by_meaning"],
                "meaning_digests": [d for d in (counts["digests"] or "").split(",") if d],
                "empty_pages": [int(n) for n in row["empty_pages"].split(",") if n],
                "cut_pages": [int(n) for n in row["cut_pages"].split(",") if n]}

    def delete(self, document_id: str) -> None:
        with self._lock:
            ids = [row["id"] for row in self._rows("SELECT id FROM passages WHERE document_id = ?", document_id)]
            with self._db as db:
                if not db.execute("DELETE FROM documents WHERE id = ?", (document_id,)).rowcount:
                    raise KeyError(document_id)
                db.executemany("DELETE FROM passage_words WHERE rowid = ?", [(i,) for i in ids])
            shutil.rmtree(self.folder / document_id, ignore_errors=True)

    def original(self, document_id: str) -> Path:
        document = self.document(document_id)
        return self.folder / document_id / f"original.{'pdf' if document['kind'] == 'pdf' else 'txt'}"

    def page(self, document_id: str, number: int) -> Dict[str, Any]:
        """One page as code read it, with the place of each passage on it."""
        document = self.document(document_id)
        found = self._rows("SELECT text FROM pages WHERE document_id = ? AND page = ?", document_id, number)
        if not found:
            raise KeyError(number)
        passages = self._rows("SELECT id, start, end, section FROM passages WHERE document_id = ? AND page = ? ORDER BY start",
                              document_id, number)
        return {"document": document, "page": number, "text": found[0]["text"], "passages": passages}

    def picture(self, document_id: str, number: int) -> Optional[Path]:
        """The page drawn from the original PDF, kept after the first time. None for a text file."""
        document = self.document(document_id)
        if document["kind"] != "pdf":
            return None
        if not 1 <= number <= document["pages"]:
            raise KeyError(number)
        folder = self.folder / document_id / "pages"
        path = folder / f"{number}.png"
        if not path.exists():
            from server.scan import pdf_page  # Drawn by macOS itself.
            picture = pdf_page(self.original(document_id).read_bytes(), number, PAGE_PICTURE)
            folder.mkdir(exist_ok=True, mode=0o700)
            part = folder / f"{number}.part"
            picture.save(part, "PNG")
            os.replace(part, path)
        return path

    def passage(self, passage_id: int) -> Optional[Dict[str, Any]]:
        found = self._rows("SELECT p.id, p.document_id, p.page, p.start, p.end, p.section, p.text, d.name, d.pages, d.sha256 "
                           "FROM passages p JOIN documents d ON d.id = p.document_id WHERE p.id = ?", passage_id)
        return found[0] if found else None

    # Search by meaning

    def unindexed(self, digest: str) -> List[Dict[str, Any]]:
        return self._rows("SELECT p.id, p.section, p.text, d.name FROM passages p JOIN documents d ON d.id = p.document_id "
                          "WHERE p.vector IS NULL OR p.vector_digest IS NOT ? ORDER BY p.id", digest)

    def index(self, client, model: str, digest: str, stopped=lambda: False) -> int:
        """Gives every passage that has none the embedding model's numbers. Returns how many were done."""
        done = 0
        waiting = self.unindexed(digest)
        for first in range(0, len(waiting), EMBED_BATCH):
            if stopped():
                break
            batch = waiting[first:first + EMBED_BATCH]
            vectors = client.embed(model, [embedding_text(p["name"], p["section"], p["text"]) for p in batch])
            with self._lock, self._db as db:
                db.executemany("UPDATE passages SET vector = ?, vector_model = ?, vector_digest = ? WHERE id = ?",
                               [(packed(v), model, digest, p["id"]) for v, p in zip(vectors, batch)])
            done += len(batch)
        return done

    # Search

    def by_keyword(self, question: str, limit: int = 50) -> List[Tuple[int, float]]:
        terms = list(dict.fromkeys(w for w in words_of(question) if w not in STOP))
        if not terms:
            return []
        # Each term holds only letters and digits, and is quoted, so the question cannot change the query.
        query = " OR ".join(f'"{term}"' for term in terms)
        return [(row["rowid"], row["score"]) for row in self._rows(
            "SELECT rowid, bm25(passage_words, 1.0, 0.6, 0.4) AS score FROM passage_words WHERE passage_words MATCH ? "
            "ORDER BY score LIMIT ?", query, limit)]

    def by_meaning(self, vector: List[float], digest: str, limit: int = 50) -> List[Tuple[int, float]]:
        wanted = unpacked(packed(vector))
        scored = []
        for row in self._rows("SELECT id, vector FROM passages WHERE vector IS NOT NULL AND vector_digest = ?", digest):
            stored = unpacked(row["vector"])
            if len(stored) == len(wanted):
                scored.append((row["id"], sum(a * b for a, b in zip(stored, wanted))))
        scored.sort(key=lambda item: -item[1])
        return scored[:limit]

    def search(self, question: str, vector: Optional[List[float]] = None, digest: Optional[str] = None,
               top: int = TOP) -> List[Dict[str, Any]]:
        """The passages most likely to answer, best first, each with how each search ranked it."""
        keyword = self.by_keyword(question)
        meaning = self.by_meaning(vector, digest) if vector is not None and digest else []
        fused: Dict[int, Dict[str, Any]] = {}
        for name, ranked in [("keyword", keyword), ("meaning", meaning)]:
            for rank, (passage_id, score) in enumerate(ranked, 1):
                entry = fused.setdefault(passage_id, {"score": 0.0, "keyword_rank": None, "meaning_rank": None,
                                                      "similarity": None})
                entry["score"] += 1 / (FUSION_K + rank)
                entry[f"{name}_rank"] = rank
                if name == "meaning":
                    entry["similarity"] = round(score, 4)
        best = sorted(fused.items(), key=lambda item: (-item[1]["score"], item[0]))[:top]
        found = []
        for passage_id, ranks in best:
            passage = self.passage(passage_id)
            if passage:
                found.append({**passage, **ranks, "score": round(ranks["score"], 6)})
        return found

    def count(self) -> int:
        return self._rows("SELECT COUNT(*) AS n FROM passages")[0]["n"]
