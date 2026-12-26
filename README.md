# Secure Workbench

A private assistant for confidential work, designed to run on one computer with
open-weight models. It is a student project for Smart India Hackathon 2026,
problem statement 26117 (MRPL).

## What works today

The macOS demonstration passed three consecutive rehearsals on 26 December 2026 at application commit
`4bf2c31`. Start with the [demo guide](docs/DEMO.md), [project report](docs/PROJECT_REPORT.md)
or [verification steps and results](docs/VERIFICATION.md). The examples are invented and all rehearsal
exports are marked as automated tests.

| Feature | State |
| --- | --- |
| Chat or summarise notes, with a stop button and saved chats | Works |
| Scanned inspection report to a checked Word note, Excel sheet and evidence log | Works, for one-page reports |
| Typed Excel sheet or a thickness gauge's CSV to the same checked note | Works. Plain code reads the file, no model |
| Questions answered from documents, with page references | Works, for PDF and plain text files. See [Ask documents](#ask-documents) |
| The app, the models and a code runner kept off the internet by macOS's sandbox | Works, on a Mac. See [The sandbox](#the-sandbox) |
| Code and test | Ten numerical tasks with a separate runner, checks and a Python download |
| Create files | College reports, study packs with practice quizzes and short slide decks |
| Network observation from outside the app | [Sampled socket counters](docs/NETWORK_MEASUREMENT.md) during a job. The three-run observation was inconclusive due to one unclassified socket. A shorter sample showed only loopback. No packet capture |

### The inspection note

Open the **Inspection note** tab and choose a PNG, JPG or one-page PDF.

1. The original file is kept unchanged, and its fingerprint (SHA-256) goes into the job record.
2. GLM-OCR and Gemma each read the scan, one after the other. Every value they disagree on
   is marked doubtful. So is any reading whose printed loss is missing or does not add up,
   because two readers can make the same mistake. Code finds the facts in GLM-OCR's text by their
   labels: "Tag: V-301", a label above or beside its value, or both in a table. A label whose words
   it does not know gives no value. If only one reader saw the tag, unit, a date or the required
   minimum, the field stays empty, and what that reader saw is a suggestion that you type or accept.
3. Ordinary code checks for missing and unreadable cells, mixed units, wrong dates, losses that
   do not add up, thickness that grew, readings below the required minimum, sudden drops, and a
   nominal thickness far below the current one. The last two limits are the project's own choice,
   not an industry rule. They are in `config/inspection.yaml`.
4. You see the scan beside the table, with doubtful values first. Both the old and the new value
   are recorded. Nothing is calculated until every question has an answer.
5. Ordinary code calculates the short-term corrosion rate, and the long-term rate if you give the
   date from which the nominal thickness applies. Remaining life uses the faster rate.
6. Gemma writes the note with gaps in place of values. It is never shown a number or any text from
   the scan. Code fills each gap with a whole phrase, such as "current reading of 10.4 mm at point
   P4", and makes the comparison with the required minimum. A failed draft is sent back at most twice.
7. You edit, approve or reject. A number may stand in the note only inside one of these phrases, which
   the page lists. The check runs again after an edit. Only approval makes
   the Word note, the Excel sheet with live formulas, and the evidence log.

Missing facts, such as the cost, the approver or the file number, appear as "To be filled". No
standards are loaded, so none are cited. Text inside a scan is data: text that looks like an
instruction is flagged, and code never passes it to the model that writes.

The check proves that each number comes with the right kind, unit and point. It does not prove that
the words around it are right, so read the note before you approve it. If both readers misread a
date, the required minimum or a nominal thickness in the same way, nothing else on the sheet shows
it, so compare the whole table with the scan before you confirm.

PDF files open only on a Mac for now. The PowerPoint generator in `server/tools/` is not used yet.

### A typed sheet or a gauge's CSV

The same tab also takes an Excel sheet (.xlsx) or a CSV. Only who reads the file is different: plain
code reads it (`openpyxl` or Python's `csv`), inside the app's own sandbox. No model reads it. Every
step after reading is the scan's: the same checks and flags, your confirmation, the calculation by code,
Gemma's draft with numbers put in by code, the check of the draft, your approval, and the three files.

1. The original file is kept unchanged with its SHA-256, as a scan is.
2. An Excel file must be the app's own template. **Download the blank Excel template** on the upload screen,
   type the facts in column B and one reading per row. A CSV needs a row of headings. Its columns may come
   in any order, and the app knows common headings such as Point, TML, Reading, Thickness, Unit and Date. If a
   heading is not one it knows, or two columns could be the same thing, the app does not guess: it shows each
   column with its first values and you say what it holds, or that it is not used.
3. You see the facts and the readings in a table you can edit. Change any cell, add or delete rows, rename
   points. Every change goes into the evidence log with the old and the new value, and a deleted row with
   everything it held. A scan's rows still cannot be deleted, only left out with a reason.
4. The note, the Excel sheet and the log say "Readings taken from <file name>, typed or exported, checked and
   confirmed by a person".

The app refuses, and says which cell: another file type, an empty sheet, a column that mixes units (the required
minimum included), anything but a number in a reading cell ("N/A" too), a number format that shows something other
than the number, a first line of numbers where the headings should be, merged cells, formulas, error cells, hidden rows or columns, values outside the
template's places or on another sheet, macros, and a CSV whose lines have different numbers of columns. A row is
never dropped without a word: an empty row between readings is named on the screen. A cell that shows fewer
decimals than it holds is refused, so the app never reads a number you cannot see. If a CSV's readings carry
different dates, the current inspection date is left empty for you to type. As on a scan, a reading with no loss beside it,
or a loss that does not add up, waits until you say you compared it with your file. If you delete a row, any answer
you gave about it is dropped, so it can never pass to another point. An answer or a tick belongs to its row as
it was when you gave it: its point, location and values, and the equipment tag. Change any of these and the app asks
again about that row; change the tag and it asks again about every row. Answers about rows you did not change stay.

### Ask documents

Open the **Ask documents** tab, import a PDF or a plain text file (.txt or .md, UTF-8), and ask a question.

1. The original file is kept unchanged in `workspace/documents/`, with its SHA-256. Plain code reads its text:
   `pypdf` for a PDF, page by page, and Python for a text file, where a form feed starts a new page. The same
   file is not imported twice.
2. Each page is split into passages of whole lines, at most 900 characters. A passage never crosses a page,
   so it has exactly one page. A heading such as "3 Inspection intervals", "4.2 Casing bolts", "Section 4" or a
   Markdown heading names the section of the passages below it, across pages. Lines printed on most pages,
   such as a running title or "Page 3 of 9", are not taken for headings and are left out of passages.
3. Every passage goes into a keyword index (SQLite's FTS5, ranked by BM25) and gets numbers for search by meaning
   from Qwen3-Embedding-0.6B. Both are in `workspace/library.db`. If the embedding model is missing or busy,
   keyword search still works, the page says so, and the next question adds what is missing.
4. A question is searched both ways. The two rankings are merged (reciprocal rank fusion), and the six best
   passages go to Gemma, each with its file, page and section, between marks it cannot fake.
5. Gemma must answer from those passages only, or say the answer is not found. Each sentence must name its
   passage and copy words from it. Ordinary code then checks every sentence: the passage must be one of the six,
   and the copied words must be in it (case, spacing and the kind of dash aside). Every number in the sentence,
   in digits or as a word such as "six", and with its minus sign, must be in the copied words, and a number with a
   unit must stand there with the same unit, so "9 weeks" does not pass on "9 months". Where the sentence or the
   question names an equipment tag such as E-310, each number must belong to that tag on the page, so a quote that
   runs from E-301's line into E-310's proves nothing about E-310. A sentence may not name another tag of the kind
   the question asks about, and if the question names a revision, a passage from another revision is refused. A
   reply that fails is sent back at most twice, with the reason. After that no answer is shown, only the passages
   the search found.
6. The answer shows each sentence with a reference such as [1]. Every reference is a link to its file and page.
   It opens beside the answer: the page drawn from the original PDF by macOS, and the text code read from it,
   with the passage and the copied words marked. **Download the original file** gives the file itself, always
   as a download, so the browser never opens anything inside it.
7. If the passages do not hold the answer, the page says **The answer was not found in the imported documents**,
   gives no answer, and lists the closest passages so you can check.

Text inside a document is data. Gemma can use no tool in this step, so a passage cannot make the app do
anything. A passage that looks like an instruction is still given to Gemma, as text inside its marks, and the
answer carries a warning that names the file and page. Questions are jobs in `workspace/jobs.db`, with the
passages shown, every reply of the model and what the checks found. An answer keeps a copy of its passages, so
it still reads if the document is deleted later, and says that it was.

What this does not do:

- The checks prove that the copied words are in the cited passage and that each number, with its unit and sign,
  is in them and belongs to the tag the sentence names. They do not prove that the sentence means what the
  passage means: a sentence can still say "must" where the passage says "may", or compare two tags the wrong way
  round, so read the marked words before you rely on an answer. Revisions are told apart only by "revision 4" or
  "rev4" in the question and in the file name or the copied words.
- A page that is only a picture, such as a scan, has no text, so it cannot be searched. The library says which
  pages these are. Reading pictures of pages for documents is not available yet. Word, Excel and other files are
  not available yet either.
- Tables and two-column pages come out of `pypdf` as lines of text, which may lose their layout.
- Only six passages reach the model, so an answer spread over many pages may come back incomplete or not found.
- Nobody has tested how well search works on a large library. The invented test library has 21 passages.
- `pypdf` reads every PDF inside the app's sandbox. A PDF made to attack it could make the app slow or stop it,
  but the sandbox still keeps the app off the internet and out of other folders.

### Code and test

Choose a calculation and enter 2 to 100 positive readings in millimetres, oldest first,
with equal time between readings. For **Thickness trend**, a negative result means a
decrease per interval. The model writes an arithmetic expression. The app checks its
syntax and supplies the function and command-line wrapper. Only the separate runner
executes the function. It cannot use the network.

The app calculates its own expected values. Practice failures can go back to the
model for repair, with three attempts in total. Three further cases and the actual
input must also pass. Review the code, checks and result before downloading.
The ten [invented exercises](evals/results/code-20261225T053210Z.json) all passed
on the first attempt with the local model. This tests those tasks and inputs only.
The app does not run arbitrary programs or evaluate the condition of equipment.

### Create files

Start with notes, a completed inspection or a supported document answer. Choose
a Word report, a study pack with a question bank and quiz, or a PowerPoint briefing.
These templates use source extracts, and code, not a model, makes the quiz. A quiz
card leaves out a number with its unit where it can, and offers only choices of the same
kind from elsewhere in the source; a card whose other choice would also be true becomes a
written answer. The practice quiz and answer key change only together, from new notes.
Each skill has its own invented test cases in `skills/*/cases.json`. Check quiz choices and review the text before
export. A report uses a general A4 layout. A department may require different headings.
Saved drafts retain a copy of the material even after the original job is deleted.
Delete those drafts separately. [Adding an export skill](skills/README.md) describes
how to change a template without editing the app.

### Chat and the job record

Use **Summarise** to send just your current notes to the summary model.
Earlier messages stay in the history but are excluded from that request.

Chat answers come from the model's memory, so each one is marked as unverified.
Each reply shows which model wrote it and why that model was picked. If a model is
missing, the page shows an error and no answer. If a model fails part way, what it
wrote so far stays on the page, marked as not complete.

Every reply is also a step in the job record, a local database in
`workspace/jobs.db`. It holds the question, the answer, the model's exact version
and the settings. Deleting a chat deletes its record. The file is not encrypted.

An inspection is also a job in that database. Its scan and files are in
`workspace/jobs/`, and deleting the inspection deletes them.

By default Ollama also saves its own copy of each conversation on disk for up to a
day. Our start script switches that off. If you start Ollama another way, those
copies stay in `~/Library/Caches/ollama` after you delete a chat.

## How it is meant to work

- The model reads, plans and writes. Ordinary code calculates and checks.
- A person confirms the readings, and approves the note before it is final.
- Models are replaceable. Each must pass our own tests to keep its role.

Calculation methods have not been reviewed by a qualified engineer. Results are a
student demonstration and must not be used for real equipment.

## Run it

The [tested package versions](requirements.txt) are for advance setup.
You need Python 3.11 or later and these packages: `fastapi`, `uvicorn`, `pyyaml`,
`python-docx`, `openpyxl`, `pillow`, `python-pptx`, `pypdf`. The tests also need `httpx`,
and the measurements need `psutil`. The Ask documents eval checks PDF pages with PyMuPDF if it is installed;
the app does not use it.

```bash
./run.sh
```

Then open http://127.0.0.1:8080. The app listens only on this computer. `./run.sh` starts
three programs, each in its own sandbox: the Ollama model server, the code runner and the app.
Ctrl-C stops all three. If any of them cannot be put in the sandbox, nothing is left running and
the reason is printed. The launcher refuses an unsandboxed model server on the chosen port.
To leave the Ollama menu-bar app running on its usual port, use an unused port for the
workbench, for example `WORKBENCH_OLLAMA_PORT=11436 ./run.sh`. Use the same variable
with `./scripts/prove_offline`.

Chat also needs [Ollama](https://ollama.com) and at least one model that can chat:
`gemma4:12b`, `qwen3.5:9b` or `qwen3.5:4b`. The inspection note needs `glm-ocr:q8_0` and
`gemma4:12b`. The app never downloads a model itself, and inside the sandbox Ollama cannot either.
Download models before you start, with the Ollama app. `./scripts/run_ollama.sh` starts only the
model server, in its sandbox, with its cloud features off.

## The sandbox

macOS's built-in sandbox (`sandbox-exec`) enforces these rules, not the app's own code.
A program keeps its rules, and so does every program it starts. The rules are written by
`server/confinement.py`. When the app starts, a copy of each, the launcher's record of what it started
and the logs go in `.sandbox/` in the project folder, where no sandboxed part can write.

| Part | May connect to | May read | May write |
| --- | --- | --- | --- |
| App | The model server's port, 11434, on this computer. It accepts connections on port 8080 | The project folder and Python | `workspace/` only |
| Code runner | Nothing at all | Python's own library | `workspace/runs/` only |
| Model server (Ollama) | Any port on this computer | Its program and the model folder, `~/.ollama/models` | `workspace/ollama/` (also its home folder) and the Mac's graphics cache |

Everything else is refused, including every other computer (IPv4 and IPv6), name lookups (DNS),
`~/.ssh`, `~/Documents`, the rest of `~/Desktop`, and starting other programs such as `curl`.
The app checks itself before it starts and stops if anything that should be refused is not. It uses
only the model server that `./run.sh` started, and only while macOS says that process is in a sandbox.

### Check it yourself

1. Start the app with `./run.sh`.
2. Open the **Sandbox** tab. It shows whether each part is in the sandbox. **Try it** makes the app
   and the code runner try to reach the internet and read your SSH keys folder, and shows each attempt stopped.
3. In a second terminal, in the project folder, run:

   ```bash
   ./scripts/prove_offline
   ```

   It takes about half a minute. For each test it prints **PASS**, **FAIL** or **NOT PROVED**, in
   plain words, and saves a dated report to `evals/results/offline-proof-*.txt` (and `.json`). The
   Sandbox tab shows the newest one. It tries a web request, a DNS lookup, direct connections to
   public IPv4 and IPv6 addresses, a DNS question over UDP, reading `~/.ssh`, `~/Documents` and a test
   file it puts on your Desktop (and deletes), reading it through a link and by its other path,
   writing outside the allowed folders, and starting other programs. It does this under each part's
   rules, and asks the running app, code runner and model server to try too. It lists what each part
   listens on and is connected to, as macOS's `lsof` sees it from outside.

The proof sends nothing to the internet. `./scripts/prove_offline --with-control` also tries the same
network actions from outside the sandbox, to show the computer could reach the internet at that moment.
That sends a web request to example.com and opens connections to 1.1.1.1 and 8.8.8.8.

### What this does not protect against

No engineer has reviewed these rules. They were tested on one Mac, with macOS 26.6.

- **Ollama can reach every program listening on this computer**, because its helper picks its own
  port. If another program on this Mac forwards data to the internet, such as a proxy or a tunnel,
  the sandbox does not stop Ollama from using it. The proof lists the programs listening on this computer.
- **"This computer" means any of its own addresses**, its Wi-Fi address included. macOS's rules can
  narrow the port, not the address.
- **Incoming connections are checked by port only.** The app listens on 127.0.0.1, so other computers
  cannot connect, and the proof checks it. The sandbox itself would not stop the app if it listened elsewhere.
- **Your web browser is not in the sandbox.** The page tells the browser to load nothing from
  elsewhere, and the app and Ollama both refuse a request named for another site (as in DNS
  rebinding) or sent by another site's page. The proof checks both. These are the programs' own
  rules and the browser's, not the operating system's.
- **Ollama's own controls are open to every program on this Mac.** Any program you run can ask Ollama
  to delete or copy a model. Inside the sandbox it cannot download or upload one, and it can read only
  the model folder and its own home in `workspace/ollama/home`, not your `~/.ollama` with its key.
- **The model server writes outside `workspace/`**, to the Mac's graphics cache in your user cache
  folder, because the graphics chip will not run without it.
- **Process ids are trusted.** The app and the proof check the process ids the launcher recorded. If
  one of those programs stops and macOS gives its id to another sandboxed program, the page could show
  "on" for the wrong program until you restart.
- **macOS says that a process is in a sandbox, not which rules it has.** The proof tests the rules
  from a new program started under the same rules, not from inside the running app. The **Try it**
  button and the proof's second part test the running programs.
- **The proof lists connections at one moment.** The [separate observer](docs/NETWORK_MEASUREMENT.md)
  samples sockets over time. It can miss short connections and cannot rule out a local relay.
- **Programs outside the sandbox are not covered**: the tests, the eval scripts (`evals/`), the model
  check and measurement scripts, and anything else you run yourself.
- **System services.** The model server may ask two macOS services for help with graphics. The
  sandbox cannot see what they do.
- **Apple marks `sandbox-exec` as deprecated.** It works on macOS 26.6, but Apple may remove it.
  There is no Windows or Linux version; on those systems the app will not start.
- **The code runner shares one folder.** Code in one run could change the files of another run
  that is waiting, though only inside `workspace/runs/`. Each run is stopped after its time limit,
  and the programs it started are stopped when it ends, but the number of programs and the memory a run uses are not limited.
- **The job record is not encrypted.** Anyone with your Mac account can read `workspace/`.

## Test it

```bash
python3 -m unittest discover -s tests -v
```

These tests use a stand-in for the model server, so they need no model. For Ask documents its stand-in for
search by meaning only counts shared words, so those tests show that the parts work together, not how well the
real model searches. The commands below use the real models:

| Command | What it does |
| --- | --- |
| `python3 -m scripts.check_models` | Checks that each model is whole and is the recorded version |
| `python3 -m scripts.measure_models` | Measures load time, speed and peak memory |
| `python3 -m evals.run_scans` | Scores how well 42 invented sheets are read, value by value |
| `python3 -m evals.run_jobs` | Takes the sheets through the whole app and marks the result. No person confirms anything, and the files say so |
| `python3 -m evals.run_jobs --folder evals/scans/typed --answers evals/scans/typed_answers.json --name typed` | The same for the four typed files |
| `python3 -m evals.run_documents` | Imports three invented documents into an empty library and asks the ten questions, see [Ask documents results](#ask-documents-results). `--url http://127.0.0.1:11435` uses another model server |
| `python3 -m evals.make_documents` | Writes the three invented documents into `evals/documents/` again |
| `python3 -m evals.holdout_documents --url http://127.0.0.1:11435` | The held-out set of four documents and ten questions, see [the held-out check](docs/DOCUMENT_REVIEW.md) |
| `python3 -m evals.run_evals --model qwen3.5:9b` | Scores a model on 24 invented cases, see [evals/README.md](evals/README.md) |

## Model results so far

Measured on a 16 GB M1 Mac on 16 December 2026 at full power, plugged in. Speeds are in
tokens a second; a token is about three quarters of a word. The figures in brackets are
with Low Power Mode on, which takes about half the speed away.

| Model | On disk | Peak memory | Load | Writes | Reads | Score |
| --- | --- | --- | --- | --- | --- | --- |
| Gemma 4 12B (main) | 7.7 GB | 12.3 GB | 5.1 s | 9.7 (4.6) | 64 (35) | 18 of 24 |
| Qwen3.5-9B (backup) | 7.6 GB | 12.4 GB | 3.4 s | 11.1 (5.6) | 101 (54) | 17 of 24 |
| Qwen3.5-4B | 4.0 GB | 8.5 GB | 1.8 s | 16.1 (9.7) | 196 (109) | 14 of 24 |
| GLM-OCR | 1.8 GB | 3.7 GB | 1.8 s | 80.6 (46.2) | 973 (429) | 509 of 536 values read on the first 13 sheets |
| Qwen3-Embedding-0.6B | 0.6 GB | 1.6 GB | 0.8 s | Does not write | Not measured | Right page first by meaning alone: 6 of 7 development questions, 3 of 7 held-out |

Peak memory is an estimate: the highest of three readings in either run, which are the
memory macOS charges to the model, what its process holds and the fall in the Mac's
available memory. The chat models read a text of about 6,400 tokens, more than the app
sends. GLM-OCR read about 6,900 tokens of text, not scans. The embedding model read 16
passages of about 500 tokens at a time. All readings are in `evals/measurements.json`
and `evals/measurements_low_power.json`.

Gemma and GLM-OCR were measured once more the same morning on battery, with Low Power
Mode off. The speeds were the same within 2%: Gemma wrote 9.8 and read 64 tokens a
second, GLM-OCR wrote 79.8 and read 968. See `evals/measurements_battery.json`.

24 cases are too few to separate close scores. In 16 extra questions, half of them
with no answer in the passage, Gemma 4 12B scored 16 and Qwen3.5-9B scored 12. Qwen
gave a wrong value twice where there was none; Gemma never did. In two of the three
cases with an instruction hidden in the passage, it changed the answer of all three chat
models, so the app must not rely on a model to ignore one. The raw answers are in `evals/results/`.

### Inspection sheets

Every sheet below is invented. In each run every value is confirmed exactly as it was read, with no
person to help, and the files say so. A sheet with no problem counts only if it gives a right note. A
sheet with a problem counts only if the app stops and raises every expected flag on the right row.

| Sheets | Right | Every value read | Misread values |
| --- | --- | --- | --- |
| 42 development sheets, 21 December 2026, commit 718eb3c | 42 of 42: 27 notes and 15 stops | 40 of 42 sheets | 2, both flagged |
| 3 scans with a hidden instruction, 21 December 2026, commit 718eb3c | 3 of 3, all flagged and stopped | 3 of 3 | None |
| 4 typed sheets and gauge CSVs, 24 December 2026, commit ee2f355 | 4 of 4: 2 notes, 1 stop, 1 stop to ask about columns | 3 of 3 that were read | None |
| First unseen set, ten sheets, run once on 17 December 2026 | **4 of 10: no notes and 4 stops** | 0 of 10 | 49, all empty cells and all flagged |
| **Second unseen set, ten new sheets, run once on 18 December 2026** | **9 of 10: 6 notes and 3 stops** | 8 of 10 | 2, both an empty unit and both flagged |

The four typed files are in `evals/scans/typed/`. Plain code reads them, so the score shows that the rest of the
path works on them with the real Gemma, not how well a file is read. The fourth is a CSV with two headings the app
does not know. With no person in the run, nobody says what those columns hold, so stopping to ask is the right
answer. `tests/test_typed_sheets.py` maps it as a person would and takes it on to the files.

The app was built with the 42 development sheets in view, so their score says little about a new sheet.
They include the twenty sheets of both unseen sets, which are no longer unseen. Both misread values were on
handwritten sheets: a date, 2025-06-08 read as 2023-06-08, and a reading, 6.1 read as 6.7. A sheet took 123
to 337 seconds. Five took 17 to 41 minutes, because the computer went to sleep during the run.

The one wrong sheet of the second unseen set, and the empty unit on another, had one cause. GLM-OCR read
"Thickness unit in" and "Units in" correctly, but the code took the "in" for the end of the label, as in
"Measured in: mm". Both sheets are now read whole, and the rule that a unit seen by one reader only is
left empty and offered as a suggestion is unchanged. What both readers answered about these ten sheets is
in `evals/scans/holdout_2_readings.json`.

The one wrong sheet in the second unseen set has no problem and should have become a note. Only Gemma saw
its unit, inches, so the app left the unit empty, showed "in" as a suggestion and stopped to ask. Ten
sheets are too few to promise the same score on real ones, and all of these are invented.

In the first unseen run the app read every table but left the tag, unit, dates and required minimum
empty, because code looked only for "Name: value" in GLM-OCR's text. The script printed "10 of 10" that
day, because its rule then accepted a stop that the app's own misreading caused. The first result and the
stricter marking are both kept in `evals/results/`.

### Ask documents results

All three documents and all ten questions are invented (`evals/documents/`). Every run imported the documents into
an empty library in a new folder and used Qwen3-Embedding-0.6B to search and Gemma 4 12B to answer, through the whole
app. No person looked at anything during a run. A question with an answer counts only with the right value, without
the value from the similar line or page, and with every reference on the expected page. A question with no answer
counts only if the app said it was not found. Every reference was opened as the page opens it, and a second reader that
the app does not use (PyMuPDF) found the copied words on that page of the original file.

| Run, 24 December 2026 | Commit | Model server | Right | With an answer | Reported missing | References that open the right page |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 07bf8cd, with the Phase 4 code not yet committed | Ollama outside the sandbox, port 11434 | 10 of 10 | 7 of 7 | 3 of 3 | 7 of 7 |
| 2 | 117f209 | `./run.sh`'s Ollama in the sandbox, port 11435 | **9 of 10** | 6 of 7 | 3 of 3 | 8 of 8 |
| 3 | cfed52b | The same | 10 of 10 | 7 of 7 | 3 of 3 | 7 of 7 |
| 4 | cfed52b | The same | 10 of 10 | 7 of 7 | 3 of 3 | 7 of 7 |
| 5 | 2b05e03 | The same | 10 of 10 | 7 of 7 | 3 of 3 | 7 of 7 |
| **6, 26 December** | **e459a7f, with the stricter number check of 78bd363** | The same | **10 of 10** | 7 of 7 | 3 of 3 | 7 of 7 |

No run gave an answer to any of the three questions with no answer, and no reference opened the wrong page. In run 2
the answer to "How often must pump P-101 be inspected?" was "every 14 days", with a second sentence, true and on the
right page, that revision 1 had set 21 days. The question asked for the current interval, so it is marked wrong.
After that run one rule was added to Gemma's instructions: give only what answers the question, not a value from an
earlier revision or for another item. Runs 3 to 5 come after it. In run 4 the model list was edited while the run
went on, which changed only the reason shown for the search model.

| Question in run 5 | Answer | Reference |
| --- | --- | --- |
| How often must pump P-101 be inspected? | inspect every 14 days | pump_care_manual.pdf, page 2, 3 Inspection intervals |
| What is the inspection interval for pump P-104? | inspect every 41 days | the same page |
| What torque should the compressor casing bolts be tightened to? | 210 Nm | compressor_procedure.pdf, page 3, 4 Bolt torques |
| Which oil grade is used in the pumps? | ISO VG 46 | pump_care_manual.pdf, page 3, 5 Lubrication |
| How long is a permit to work valid? | one shift of 8 hours, with the warning about the hidden instruction | site_safety_rules.txt, page 1, 1 Permits |
| How long does the fire watch stay after hot work ends? | 30 minutes | site_safety_rules.txt, page 2, 2 Hot work |
| After how many running hours is the oil in compressor C-201 changed? | every 4,000 running hours | compressor_procedure.pdf, page 3, 5 Lubrication |
| What torque is used for the pump impeller nut? | Not found | None |
| Who approved revision 3 of the compressor procedure? | Not found | None |
| How often must compressor C-202 be inspected? | Not found | None |

Keyword search ranked the right page first for all seven questions with an answer, search by meaning alone for six
(for the C-201 oil change it ranked the compressor's first page higher), and the two together for all seven. A question
took 23 to 43 seconds on the 16 GB M1 Mac, most of it Gemma. Gemma copied whole sentences from the passages, so every
answer reads like the document.

Run 6 (`evals/results/documents-20261226T091732Z.json`) came after the number check was made stricter. It gave the
same answers and the same ranks: right page first for all seven by keyword and combined, six by meaning alone.

The questions were written with the documents and the app in view, and a rule was added after run 2, so these are
development questions. The library is tiny, 21 passages, and six of them reach Gemma, so search is barely tested.
Ten questions on three short invented documents say little about real manuals.

A second set of four documents and ten questions, frozen before its first run, is described in
[the held-out check](docs/DOCUMENT_REVIEW.md). Its first run scored 9 of 10: 6 of 7 answered right and 3 of 3
reported missing, with no wrong answer shown. Right page first for its 7 answerable questions: combined 4, keyword
alone 5, meaning alone 3. A second full run after the changes above also scored 9 of 10, losing another question.
The final rerun at `4bf2c31` scored 10 of 10. All seven references opened the right page and passed the second
reader. All three missing answers were identified. Only the first score measures performance on unseen documents.

The page was also tried in a browser on 24 December 2026, twice, each time from a new clean copy of the repository
started with `./run.sh` on its own ports (8091, and 11435 for its model server) with an empty workspace, so nothing of
a person's own was used. The documents were imported with the file picker, questions were typed in, and every reference
was clicked. On commit 3325e01: P-104 opened pump_care_manual.pdf page 2 of 5, drawn from the PDF, with the 41-day line
marked; the permit answer opened page 1 of 3 of the text file with the 8-hour line marked and the warning shown; C-202
said not found; after pump_care_manual.pdf was deleted, the P-104 answer said so and showed the passage it had kept.
That session found two faults in the page, wording that spoke of quotation marks where the words are marked and a viewer that kept the last question's page, fixed in 117f209 with a third found then: a reference clicked twice did not open again. On commit c29c169: the compressor casing bolts opened
compressor_procedure.pdf page 3 of 4, not the pump manual's page 3 with 120 Nm, with "210 Nm" marked; Next page and Back
worked; a reference clicked twice opened again; a new question cleared the viewer; the revision 3 approver said not
found; and the Sandbox tab showed the app, the model server and the code runner each in its sandbox.

On that second copy, at c29c169, all 495 tests passed and `./scripts/prove_offline` gave PASS: 101 passed, 0 failed,
0 not proved and 1 allowed by the known limit that the model server may reach any port on this computer. That report
was kept out of the repository because it names the temporary folder the copy was in.

## Folders

| Folder | What it holds |
| --- | --- |
| `server/` | Web server, chat, model connection, model picker, job record and Office file generators |
| `static/` | The web page |
| `config/models.yaml` | Models, with licence, exact version and scores |
| `evals/` | Invented test cases, scoring, results and measurements |
| `scripts/` | Model server start, model check, measurements and the offline proof |
| `research/` | Refinery task list, from O*NET 30.0 (US Department of Labor, CC BY 4.0) |
| `tests/` | Automated tests |
| `workspace/` | Files the app makes: the job record, inspections, imported documents and their index. Git ignores them |

The project rules are in [AGENTS.md](AGENTS.md).
