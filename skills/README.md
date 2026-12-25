# Adding an export skill

Create a new folder with a unique lowercase slug and a `pack.json` based on one of these examples. Restart the app. A pack contains data only. It cannot run code or request permissions.

- Choose a display name, instructions in `detail`, and an output format of `docx` or `pptx`.
- List pairs of heading and content in `template`. Use unique headings. Available content includes `objective`, `method`, `findings`, `summary`, `conclusion`, `highlights`, `discussion`, `questions`, `quiz` and `answers`.
- Set `check` to the heading that must be filled before export. Supply an invented `example`. Run `python3 -m unittest tests.test_packs`. The tests preview and export every discovered example.

For college notes, start lines with Objective, Method, Findings or Conclusion followed by a colon. Other lines stay with the findings. Use one fact per line in study notes. The quiz removes terms or numbers from those facts. Alternatives are drawn from other facts, so check for ambiguity. The guide and deck are extracts, with no model call. The report uses an A4 layout with editable course and institution details. Check your department's formatting requirements.

A preview saves its own source snapshot in the local job record. Deleting the original source does not erase that snapshot or an exported copy. Remove the pack job separately. The preview lists citations and uses the source job's saved statements. The app checks numbers on edits to content derived from jobs. It does not validate meaning. Changes are marked unverified in the export.
