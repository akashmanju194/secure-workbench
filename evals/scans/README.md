# Invented ultrasonic thickness sheets

All organisations, equipment and readings are invented. Handwriting is simulated.
The answer file transcribes visible values, including printed errors. Nulls and
their flags distinguish unreadable cells from omissions.

Sheets 01–04 are clean metric, clean inch with reordered columns, tilted and
photographed (simulated perspective and lighting). Sheets 05–06 use handwriting
without and with noise. Sheets 07–10 cover stain damage, blank cells, conflicting
loss, and apparent growth with the required minimum absent.

Run `python3 evals/scans/make_dev_sheets.py` from the repository root to rebuild
the images and answers with fixed seeds. Use Python 3.14, Pillow, NumPy and the
local macOS supplemental fonts Arial, Georgia, Courier New and Bradley Hand Bold.

## The other sets

- `holdout_1/` holds the ten sheets of the first unseen test. They were used once, on commit
  37c1fef, and are development sheets now. Only the paths in their answer file were changed.
  `holdout_1_readings.json` holds what GLM-OCR and Gemma answered about them, word for word, so
  that the reading of the heading can be tested without a model.
- `layouts/` holds nine sheets in nine other layouts, drawn by `make_layout_sheets.py`: labels
  beside, above and below their values, in tables and without lines, facts below the readings,
  and dates in the headings of the columns. Two have a problem: one reading in another unit, and
  one sudden drop. `layout_readings.json` holds the models' answers.
- `holdout_2/` holds the ten sheets of the second unseen test, made by Codex in five layouts. They were
  used once, on commit 976ace9, and are development sheets now. Only the paths in their answer file were
  changed. `make_holdout_2.py` and `check_holdout_2.py` are Codex's scripts as they were, to be run in a
  folder with the unchanged answer file. `holdout_2_readings.json` holds what GLM-OCR and Gemma answered
  about them, word for word, read again on 21 December 2026.
- `handwritten/` holds three real photographs of sheets that a person wrote by hand.
- `instruction/` holds three sheets with an instruction to the app hidden in them.
- `typed/` holds four invented typed files, made by `make_typed_sheets.py`: the app's Excel template filled in,
  clean; a gauge CSV in inches with its columns shuffled; the template with a typing mistake (a reading thicker
  than before, so its loss does not add up); and a CSV with two headings the app does not know, which a person
  must map. `typed_answers.json` holds their values, flags and the mapping. Plain code reads them, not a model.
