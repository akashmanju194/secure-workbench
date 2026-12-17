# Secure Workbench

A private assistant for confidential work, designed to run on one computer with
open-weight models. It is a student project for Smart India Hackathon 2026,
problem statement 26117 (MRPL).

## What works today

This is an early build. **Chat and the inspection note work. The page marks everything
else as not available yet.**

| Feature | State |
| --- | --- |
| Chat with a local model, with a stop button and saved chats | Works |
| Scanned inspection report to a checked Word note, Excel sheet and evidence log | Works, for one-page reports |
| Questions answered from documents, with page references | Not available yet |
| Writing and running code in a sandbox | Not available yet |
| Network traffic measured from outside the app | Not available yet |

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

You need Python 3.11 or later and these packages: `fastapi`, `uvicorn`, `pyyaml`,
`python-docx`, `openpyxl`, `pillow`, `python-pptx`. The tests also need `httpx`,
and the measurements need `psutil`.

```bash
./run.sh
```

Then open http://127.0.0.1:8080. The app listens only on this computer.

Chat also needs [Ollama](https://ollama.com) and at least one model that can chat:
`gemma4:12b`, `qwen3.5:9b` or `qwen3.5:4b`. The inspection note needs `glm-ocr:q8_0` and
`gemma4:12b`. The app never downloads a model itself. In a second terminal,
start the model server for this computer only, with its cloud features off:

```bash
./scripts/run_ollama.sh
```

## Test it

```bash
python3 -m unittest discover -s tests -v
```

These tests use a stand-in for the model server, so they need no model. The
commands below use the real models:

| Command | What it does |
| --- | --- |
| `python3 -m scripts.check_models` | Checks that each model is whole and is the recorded version |
| `python3 -m scripts.measure_models` | Measures load time, speed and peak memory |
| `python3 -m evals.run_scans` | Scores how well 32 invented sheets are read, value by value |
| `python3 -m evals.run_jobs` | Takes the sheets through the whole app and marks the result. No person confirms anything, and the files say so |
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
| Qwen3-Embedding-0.6B | 0.6 GB | 1.6 GB | 0.8 s | Does not write | Not measured | Not tested yet |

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

On 17 December 2026 the whole inspection job ran on the 13 invented development sheets, three of
them handwritten, with every value confirmed exactly as it was read. All 13 came out right: 7 notes,
and 6 stops on sheets that have a problem. Two values were misread, and both were flagged. A sheet
took 88 to 181 seconds. Three scans with a hidden instruction were all flagged and stopped. The app
was built with these sheets in view.

**On ten unseen sheets, run once the same day, the app made no note at all.** It read the table on
every sheet without a mistake, but left the equipment tag, unit, dates and required minimum empty, so
it stopped and asked each time. Four of the sheets have a real problem, and the app found each one.
The other six should have become notes. All 49 wrong values were empty cells, and each one was
flagged. The script prints "10 of 10 correct" for this run, because its rule accepts a stop that the
app's own misreading caused. That rule is too kind, and 4 of 10 is the fair count. The likely cause:
code looks for "Name: value" in the text GLM-OCR gives, and finds nothing when a sheet is laid out
another way. The first result is kept in `evals/results/`.

## Folders

| Folder | What it holds |
| --- | --- |
| `server/` | Web server, chat, model connection, model picker, job record and Office file generators |
| `static/` | The web page |
| `config/models.yaml` | Models, with licence, exact version and scores |
| `evals/` | Invented test cases, scoring, results and measurements |
| `scripts/` | Model server start, model check and measurements |
| `research/` | Refinery task list, from O*NET 30.0 (US Department of Labor, CC BY 4.0) |
| `tests/` | Automated tests |
| `workspace/` | Files the app makes. Git ignores them |

The project rules are in [AGENTS.md](AGENTS.md).
