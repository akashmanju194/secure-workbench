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

## An independent review, and what changed after it (26 December 2026)

Two reviewers then probed the number check with the held-out pages and found wrong values that passed it. Commit
78bd363 changed `server/ask.py` and `server/library.py`; each case is a test in `tests/test_document_review.py`.

| Wrong value | Before | Now |
| --- | --- | --- |
| A question about revision 4 answered from revision 3's page: the 4 was in revision 3's section, "4 Test pressures", so the hint told the model to drop the revision, and the rewritten sentence with 17.5 bar(g) passed | Accepted | The hint is given only for a number in the file name, and it says to reply not found if the question names another revision. A passage from another revision than the question names is refused |
| A quote running from one item into the next: "E-301: ... 26 bar(g). E-310" for E-310 at 26 bar(g) | Accepted | Refused: each number must belong, on the page, to the tag the sentence or question names |
| "six months" against "9 months" | Accepted | Refused: number words count as numbers |
| "9 weeks" against "9 months" | Accepted | Refused: a number with a unit must stand with the same unit |
| "-18.5" against "18.5" | Accepted | Refused: the minus sign is kept |
| E-310's value given for a question about E-301 | Not checked | Refused, with "reply not found" |

The warning on a passage that looks like an instruction no longer says "nothing was done because of it". It now
says the app took no action because of it and the answer may still be affected. A later commit, 6dd15f4, by the
other builder, also refuses a quote that cuts a number or its unit in two.

The rule that every number must be in the quote, including the 4410 of PSV-4410, is unchanged. One change after
the first run was to the model's instructions: "with its unit. Write each number and unit as the passage writes
them."

## The second full run: 9 of 10, and no longer held out

`evals/results/document-review-20261226T092643Z.json`, 26 December 2026, commit 03f26ce (the uncommitted changes
were to the README and the study pack code, which this set does not use). The same sandboxed Ollama 0.40.22 on port
11435, Qwen3-Embedding-0.6B and Gemma 4 12B.

| Result | Count |
| --- | --- |
| Right | **9 of 10** |
| Answered right | 6 of 7 |
| Reported missing | 3 of 3 |
| Wrong answers shown | 0 |
| References that open the right page and pass the second reader | 6 of 6 |
| Right page first: combined / keyword alone / meaning alone | 4 / 5 / 3 of 7 |

h03, lost in the first run, was right on the second try: the hint named the file name, and the model left the
revision out. h05 was right on the second try too.

h06, "When was relief valve PSV-4401 last tested?", was right in the first run and lost in this one. The model
quoted "Last test: 3 June 2026" without the line above it that names PSV-4401, so 4401 was not in the quote, and
it did the same in its third reply. The check was right to refuse, under the same rule as in the first run: the quote did
not show which valve was tested. In the first run the model had quoted all three lines. The words added to its
instructions may have changed how it quotes; this was not tested.

Every run after the first has seen the app changed for this set, so it is a development set now. Its scores say
less about new documents than the first run did.

The development set (`evals/run_documents.py`) was run once after the stricter check, on the same day:
`evals/results/documents-20261226T091732Z.json`, 10 of 10, right page first 7 / 7 / 6 of 7.

## Checking the two missed questions

Commit `8e15af1` allows a nearby register heading to identify a quoted entry when the question and
answer name the same single tag and the heading is unambiguous. The date and other quantities must
still appear in the original excerpt. The displayed highlight then includes the equipment heading.

The [targeted rerun](../evals/results/document-regression-8e15af1.json) imported all four files again.
Both previously missed questions passed with Gemma 4 12B and Qwen3-Embedding-0.6B. The E-310 answer
cited 18.5 bar(g) on page 3 of the revision 4 PDF. The valve answer cited PSV-4401 and 3 June 2026
on page 2 of the register. Both references passed the second reader. The expected page was not the
top combined search result in either case. These two checks do not change the original score.

## Third full run on the demonstration build

The [26 December rerun](../evals/results/document-review-20261226T101050Z.json) at `4bf2c31`
scored **10 of 10**. All seven answers matched the expected values, all seven references opened
the correct page and passed the independent reader, and all three missing answers were reported
as missing. The pressure and valve questions both passed in the complete set. The original
unseen score remains 9 of 10.

The test used the same four invented documents, ten questions and marking rules in a fresh
temporary library. The evaluation script called the sandboxed local models through port 11437.
The right page ranked first on four of seven answerable questions with combined search, five
with keywords and three with semantic search alone. The model could use lower-ranked passages.

## Limits

Ten questions over 21 passages test search only lightly. The documents do not say which revision is current, except
that revision 4 says it supersedes revision 3, so telling them apart depends on the model reading the file names.

Tables, multi-column manuals and equipment tags written without a hyphen still need separate evaluation.
