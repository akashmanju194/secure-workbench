# Secure Workbench

A private assistant for confidential work, designed to run on one computer with
open-weight models. It is a student project for Smart India Hackathon 2026,
problem statement 26117 (MRPL).

## What works today

This is an early build. The app opens and shows what is planned. **None of the
features below works yet, and the page says so.**

| Feature | State |
| --- | --- |
| Chat with a local model | Not available yet |
| Scanned inspection report to approval note | Not available yet |
| Questions answered from documents, with page references | Not available yet |
| Writing and running code in a sandbox | Not available yet |
| Network traffic measured from outside the app | Not available yet |

The Word, Excel and PowerPoint generators exist in `server/tools/`, but the app
does not use them yet. They take every name and number from the caller. The Word
and PowerPoint files say "To be filled" where a fact is missing. The Excel sheet
is not made at all if a reading is missing or impossible.

## How it is meant to work

- The model reads, plans and writes. Ordinary code calculates and checks.
- A person confirms the readings, and approves the note before it is final.
- Models are replaceable. Each must pass our own tests to keep its role.

Calculation methods have not been reviewed by a qualified engineer. Results are a
student demonstration and must not be used for real equipment.

## Run it

You need Python 3.10 or later and these packages: `fastapi`, `uvicorn`, `pyyaml`,
`python-docx`, `openpyxl`, `python-pptx`. The tests also need `httpx`.

```bash
./run.sh
```

Then open http://127.0.0.1:8080. The app listens only on this computer.

To start the model server for this computer only, with its cloud features off:

```bash
./scripts/run_ollama.sh
```

The app does not use the model server yet.

## Test it

```bash
python3 -m unittest discover -s tests -v
```

## Folders

| Folder | What it holds |
| --- | --- |
| `server/` | Web server, model list and Office file generators |
| `static/` | The web page |
| `config/models.yaml` | Candidate models, with licence and test state |
| `research/` | Refinery task list, from O*NET 30.0 (US Department of Labor, CC BY 4.0) |
| `tests/` | Automated tests |
| `workspace/` | Files the app makes. Git ignores them |

The project rules are in [AGENTS.md](AGENTS.md).
