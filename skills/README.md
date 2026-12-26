# Adding an export skill

Create a new folder with a unique lowercase slug and a `pack.json` based on one of these examples. Restart the app. A pack contains data only. It cannot run code or request permissions.

- Choose a display name, instructions in `detail`, and an output format of `docx` or `pptx`.
- List pairs of heading and content in `template`. Use unique headings. Available content includes `objective`, `method`, `findings`, `summary`, `conclusion`, `highlights`, `discussion`, `questions`, `quiz` and `answers`.
- Set `check` to the heading that must be filled before export. Supply an invented `example`.
- Add a `cases.json` with at least one invented case: `notes`, the `headings` the draft must have, optional `sections`
  (heading to exact text), `contains` and `absent` (words the exported file must and must not hold) and, for a quiz,
  `quiz` with `min_cards`, `min_choice_cards` and `written_answers`. Mark the file `"invented": true`.
- Run `python3 -m unittest tests.test_skill_cases tests.test_packs`. One runner takes every case of every skill folder
  through the real app and reads the exported file back. It also checks every quiz card: exactly one choice rebuilds
  a sentence of the notes. A skill without cases fails.

For college notes, start lines with Objective, Method, Findings or Conclusion followed by a colon. Other lines stay with the findings. The labels are not printed in the summary, quiz or answer key. Use one fact per line in study notes. Code, not a model, makes the quiz: each card leaves out a number with its unit where there is one, else a bare number, a year or a term. Other choices are only of the same kind from elsewhere in the notes, such as numbers with the same unit, and a choice is dropped if it would also give a sentence of the notes. With no choice left, the card asks for a written answer. The practice quiz and the answer key are made from the same cards, so they cannot be edited apart: change the notes and make a new preview. Check each card for meaning: the code checks sentences, not sense. The guide and deck are extracts, with no model call. The report uses an A4 layout with editable course and institution details. Check your department's formatting requirements.

A preview saves its own source snapshot in the local job record. Deleting the original source does not erase that snapshot or an exported copy. Remove the pack job separately. The preview lists citations and uses the source job's saved statements. The app checks numbers on edits to content derived from jobs. A section that started as "To be filled" may take new numbers; the export marks them as typed and unverified. It does not validate meaning. Changes are marked unverified in the export.
