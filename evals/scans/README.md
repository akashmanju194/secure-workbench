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
