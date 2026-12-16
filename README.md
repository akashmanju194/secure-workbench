# Secure Workbench

A private assistant for confidential work, designed to run on one computer with
open-weight models. It is a student project for Smart India Hackathon 2026,
problem statement 26117 (MRPL).

## What works today

This is an early build. **Only chat works. The page marks everything else as not
available yet.**

| Feature | State |
| --- | --- |
| Chat with a local model, with a stop button and saved chats | Works |
| Scanned inspection report to approval note | Not available yet |
| Questions answered from documents, with page references | Not available yet |
| Writing and running code in a sandbox | Not available yet |
| Network traffic measured from outside the app | Not available yet |

The Word, Excel and PowerPoint generators exist in `server/tools/`, but the app
does not use them yet. They take every name and number from the caller. The Word
and PowerPoint files say "To be filled" where a fact is missing. The Excel sheet
is not made at all if a reading is missing or impossible.

Chat answers come from the model's memory, so each one is marked as unverified.
Each reply shows which model wrote it and why that model was picked. If a model is
missing, the page shows an error and no answer. If a model fails part way, what it
wrote so far stays on the page, marked as not complete.

Every reply is also a step in the job record, a local database in
`workspace/jobs.db`. It holds the question, the answer, the model's exact version
and the settings. Deleting a chat deletes its record. The file is not encrypted.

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
`python-docx`, `openpyxl`, `python-pptx`. The tests also need `httpx`
and `pillow`, and the measurements need `psutil`.

```bash
./run.sh
```

Then open http://127.0.0.1:8080. The app listens only on this computer.

Chat also needs [Ollama](https://ollama.com) and at least one model that can chat:
`qwen3.5:9b`, `gemma4:12b` or `qwen3.5:4b`. The app never downloads a model itself. In a second terminal,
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
| GLM-OCR | 1.8 GB | 3.7 GB | 1.8 s | 80.6 (46.2) | 973 (429) | Not tested yet |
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
