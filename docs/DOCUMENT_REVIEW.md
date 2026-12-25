# Ask documents: a held-out check

A second, independent check of Ask documents, with documents and questions that were not used to build it.
Everything in it is invented.

## The set, frozen before the first run

Commit befa129 holds `evals/holdout_documents.py` and `evals/holdout_documents/`. It was made before any model saw
the set, and the app was not changed for it before the first run.

- `heat_exchanger_manual_rev4.pdf` (4 pages) and `heat_exchanger_manual_rev3.pdf` (3 pages): two revisions of one
  manual, both imported. Revision 4 says it supersedes revision 3. Revision 3 gives other values (12 months,
  17.5 bar(g)).
- `relief_valve_register.txt` (2 pages, split at a form feed) and `boiler_water_limits.md` (2 pages, Markdown headings).
- Tags that differ by one swapped digit: E-310 and E-301, PSV-4410 and PSV-4401.
- Close values on the same page: 9 and 6 months, 18.5 and 26 bar(g), 12.4 and 11.8 bar(g), 3,000 and 3,500 uS/cm.
- Ten questions, three with no answer: a test pressure given only for the other exchanger, a next test date given
  only for the other valve, and an approver recorded as "to be filled".

Run it with `python3 -m evals.holdout_documents --url http://127.0.0.1:11435`. It imports the four files into an empty
library in a new temporary folder and marks every answer with the code of `evals/run_documents.py`, unchanged. A
second reader that the app does not use (PyMuPDF) must find each reference's copied words on that page of the
original file.

## The first run: 9 of 10

`evals/results/document-review-20261225T053331Z.json`, 25 December 2026. `./run.sh`'s Ollama 0.40.22 in the sandbox
on port 11435, Qwen3-Embedding-0.6B to search and Gemma 4 12B to answer.

| Result | Count |
| --- | --- |
| Right | **9 of 10** |
| Answered right | 6 of 7 |
| Reported missing | 3 of 3 |
| Wrong answers shown | 0 |
| References that open the right page and pass the second reader | 6 of 6 |
| Right page first: combined / keyword alone / meaning alone | 4 / 5 / 3 of 7 |

No answer gave a value from revision 3, from the other tag or from the close line. The commit is recorded as
"befa129 with uncommitted changes" because other work had changed unrelated files in the working tree.

The one lost question, h03, "Under revision 4, what is the shell side hydrotest pressure for E-310?": Gemma found
18.5 bar(g) but wrote "Under revision 4, ..." each time. The 4 is only in the file name
`heat_exchanger_manual_rev4.pdf`, so it cannot be quoted, and the number check refused it. That refusal is right.
The defect was the reason sent back, which gave only the rule, so the same sentence came back three times and no
answer was shown. In both searches, revision 3's page 3 ranked above revision 4's for this question.

## What was changed after it

Commit 45ab18c:

- `server/ask.py`: when every refused number appears only in the passage's file name, section or page, the reason
  sent back says so and tells the model to leave the document, revision, section and page out of the sentence. The
  check itself is as strict as before.
- `static/documents.js`: when no reply passed the checks, the page lists what the checks found in the last reply.
- `tests/test_document_review.py`: the corrected reply is shown on the second try, the same sentence is still refused
  every time, a wrong value (17.5) gets only the plain rule, each passage is labelled with its revision's file, and
  the saved set matches what its writer makes.

## Not yet shown

- Whether the change recovers h03 with the real models. A second run,
  `evals/results/document-review-20261225T053958Z.json`, is kept but is not a score. The model server ran out of
  memory while importing, then stopped, so h01 was right and h02 to h10 failed with "model server not running".
- The development set (`evals/run_documents.py`) after the change. Its run stopped for the same reason and saved
  nothing.
- Every run after the first has seen the app changed for this set, so it is no longer held out.

## Limits

Ten questions over 21 passages test search only lightly. The documents do not say which revision is current, except
that revision 4 says it supersedes revision 3, so telling them apart depends on the model reading the file names.
