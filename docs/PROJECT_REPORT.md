# Secure Workbench

## Project report

Secure Workbench is a single-computer demonstration for Smart India Hackathon problem statement 26117. It helps a reviewer move from inspection records to a checked draft, answer questions from a local library and reuse material in reports, study notes and slides. All the examples here are invented. No calculation method or equipment decision has been signed off by an engineer.

## What the reviewer does

An inspector can keep entering readings directly into Excel, import a gauge CSV or submit a scan. The original stays alongside the job. If a CSV heading is ambiguous, the reviewer assigns the column. The review screen shows the recognised fields and individual readings. The reviewer can correct an input before the checks are repeated. For scans the reviewer records a reason to exclude a point. For typed rows the evidence log records additions, edits and deletions.

For example, a handwritten sheet for V-301 contains an earlier reading of 11.6 mm and a current reading of 11.2 mm at P1. The recorded loss is 0.4 mm. Ordinary code checks the readings and computes the results. The model drafts the wording. The reviewer examines the proposed note before authorising the Word note, the Excel workbook with formulas and the text evidence log. The note and calculation carry the label “Calculation method not yet reviewed by a qualified engineer”. The application never signs a permit or declares the item safe.

## Why use this alongside Excel?

A maintained workbook already handles data entry and formulas well. The added value here is that the same checks run on a gauge export, a typed record and a scan. The original, the reviewer’s changes and the supporting calculations stay together. In the invented typo example the current thickness exceeds the earlier value and the printed loss disagrees. The application pauses for review. A second CSV stops at a different step because the column meanings need confirmation.

## Design

- The local browser talks to a FastAPI application on loopback. SQLite holds job steps, model versions, decisions and file references. Original inputs and generated files have SHA-256 fingerprints. These detect changes when compared with the recorded values. Someone with access to the account could change both the data and its record.
- For scans, GLM-OCR and Gemma each read the page. Disagreements require review. For Excel and CSV, ordinary parsers extract the entered data. Both paths converge at the same inspection checks.
- For summaries, the app uses measured summary scores and memory use to choose an installed model. Subsequent chat turns exclude the pasted source and its summary. Chat and summary text are unverified.
- Ask documents combines keyword retrieval and local embeddings. Each displayed claim needs a passage and copied evidence. The app checks the quote location, recognised quantities, units, equipment tags and revisions. The citation opens the page. A missing answer and an answer rejected by validation are different outcomes.
- Code and test supports ten thickness calculations on a numeric series. A local model proposes an arithmetic expression. The app validates its syntax, supplies the Python wrapper and checks its output in a separate runner. Practice failures can trigger repairs. The model does not see the held-out inputs. Download requires a passing result and approval.
- College report, study pack and brief slides use local templates. They can reuse entered notes, a completed inspection or a supported answer. They do not call a model. The quiz derives choices from the supplied material. The templates cannot establish that a sentence is true. The college layout is a general A4 format.

## Interpreting the evidence

Automated test exports are labelled as such. They test the approval controls without representing a human signature. Scores on invented examples describe those examples alone. The original unseen inspection result was 9 out of 10. Once those sheets were used to improve the reader, later results on them were development results. Two handwritten values were misread and flagged in the earlier 42-sheet run.

## Limits and handoff

The macOS sandbox restricts the application, model server and code runner separately. The model server can connect to other local ports. A relay on this computer could forward data. The browser and unrelated applications are outside these profiles. The separate network observer samples socket counters and can miss short connections. It does not capture packets. The sandbox is specific to macOS and uses a deprecated interface.

The job database is unencrypted. Removing an original job does not remove independent copies or previously exported files. This prototype has no multi-user access controls, plant connection or engineering certification. Before real deployment it would require engineering review, an approved retention policy, a supported isolation mechanism and tests on authorised representative data.

## Verification results

- Automated suite — All 573 tests passed in a fresh local clone. No skips. The browser also downloaded the three pack formats and a tested program.
- Rehearsals — Three consecutive runs took 8.3, 8.1, 7.6 minutes. Each checked chat, summary, document citations, code, four typed inputs, a scan and three exports. A separate calculation matched all 15 inspection points in each run.
- Documents — The development set scored 10/10. The second set scored 9/10 unseen, then 9/10 and 10/10 after fixes. On the final run all seven references checked out and all three missing answers were reported.
- Code — Ten invented coding exercises passed on the first attempt in the earlier model evaluation. Rehearsals repeated the trend task, including independent checks and the file download.
- Sandbox — 102 checks passed and none failed. One known limit permits the model server to reach other local ports. Each rehearsal also checked 22 denied actions.
- Observation — 4,472 snapshots across 24.1 minutes. 35,196 observations showed loopback. One was unclassified, so the result is inconclusive. A separate 160-second sample showed only loopback.

## Running the demo

From the project folder, use `WORKBENCH_OLLAMA_PORT=11436 ./run.sh` when that port is free. Open http://127.0.0.1:8080 on the same Mac. Only run one model job at a time. Use the invented files and the steps in the demo guide. Check each flagged value before proceeding.

## Evidence files

The demo folder includes the input examples, automated exports from run three and a recorded walkthrough of selected screens. The Evidence folder holds the three-run record, socket observations, sandbox proof and separate model evaluations. The verification guide explains how to repeat the checks in a fresh, isolated copy.
