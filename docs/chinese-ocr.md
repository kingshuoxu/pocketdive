# Chinese screenshot OCR

For pages with isolated, dark-on-light Chinese labels, PocketDive can check
whole rows with an offline PP-OCRv6 recognizer alongside Tesseract. This runs
in the default OCR pass when the language includes `chi_sim`. It accepts the
current screenshot only. Task text, expected answers, model proposals and
application state are unavailable to the recognizer.

## Set up the optional recognizer

Use Python 3.12 in a virtual environment. Install Tesseract with the simplified
Chinese language pack. Also install `eng` for bilingual runs. Check that
`tesseract --list-langs` lists the required packs. From the repository root run

```sh
python3 -m pip install -r requirements-icon.txt onnxruntime==1.23.2
python3 -m pip install --no-deps rapidocr==3.10.1
python3 -c 'from ocr_rows import _engine; assert _engine() is not None'
python3 -m unittest discover -s tests -p 'test_*ocr*.py'
python3 -m unittest discover -s tests -p 'test_visual_duplicate.py'
```

Only the model file in the RapidOCR wheel is needed. PocketDive reads the
weights directly, verifies SHA-256
`6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884`,
and runs the verified bytes on CPU. Runtime inference makes no network
requests. A missing package or a different RapidOCR version leaves the
Tesseract path in place. Incorrect weights in the pinned package stop the
observation. Run the preflight assertion in each evaluation environment
to catch a missing backend. Keep backends and fonts identical across all arms.

## What counts as evidence

- The recognizer samples up to 16 isolated rows. It requires matching full
  readings with two different clean margins and a minimum non-space character
  score of 80 on each read, including a literal field separator. Accepted
  forms are Han text and a Han field and value separated by `:` or `=`.
  Geometry and ink coverage must match a compact line. The scores serve as
  recognition heuristics and carry no probability calibration.
- Reliable Tesseract evidence must remain consistent. The row check may fill
  in fragmented text. It preserves the separator and each nonzero-confidence
  character of an existing value. A displaced reading that duplicates a
  reliable label elsewhere vetoes the observation.
- Coordinates stay in the original screenshot. Duplicate and lossless target
  checks still run before dispatch. To explain a visual match inside a longer
  label, the longer string must be tightly spaced, contain the target once,
  score at least 90 on both crops and have a matching Tesseract crop scoring
  at least 60. This exception applies only to targets of two or more Han
  characters. A second standalone target still blocks an unscoped tap.
- Two crops of the same frame share errors. They do not replace fresh captures
  or the independent persistence check. A successful reference route using
  this recognizer measures execution and verification. To measure planning,
  compare model and rules on the same tasks with identical OCR settings.

Dense layouts, inverted contrast, low resolution, mixed-script labels and
unusual fonts may still yield incomplete observations. Record abstentions and
wrong touches separately. Recheck both positive and refusal cases before
changing the weight file, thresholds or preprocessing.

## Additional readback protections

Each isolated strip has its own recognition width. A neighbouring line's
length cannot change the CTC padding. For a possible clipped Han prefix,
the missing ink must measure one glyph at the end of the original box.
Require both Tesseract crops and both clean-margin recognizer passes to
independently read the same complete string. A possible second copy remains
a veto. No glyph is supplied by dictionary matching or by the goal.

On an English results page with confidently recognized literal state rows,
a weak single-word heading may be confirmed by the two crop margins and
a separate exact Tesseract read. Such a heading is marked readback-only
and cannot pass the native gesture check.

For a small Han label completely absent in the initial page segmentation,
the short-row check runs up to two additional source-resolution crops
per eligible row. It requires both a full-line read and a second check of
the same pixels, matching two clean-margin neural reads. It can check at
most two such rows per screenshot. Sparse character boxes are allowed
only to corroborate an existing complete label under strict cell geometry.

For a separated horizontal stroke or a zero-confidence stroke contained in
a heading, the recognizer can independently confirm the full top line.
Only a distinct heading above two other reliable rows qualifies. Only an
intact relation with overlapping zero-confidence fragments on its value
side qualifies for the separate state-row check. The two recognizers must
agree on the complete relation including its separator. A nonzero
conflicting value cannot be replaced. Both recovery paths are read-only.
A duplicate label or conflicting prior reading vetoes gesture authorization.

For sparse rows, overlapping token boxes can be a segmentation defect.
A recoverable split needs a geometrically inconsistent tokenization, a
matching pair of clean recognition margins and source-resolution
corroboration. Displaced labels remain duplicate vetoes. A clipped
single-pixel tip must be attached to the previous stroke. Rechecking that
row cannot override a conflicting crop or supply a missing target value.

A weak isolated Chinese heading can be corroborated without becoming a
target. English picker controls omitted by the main page OCR require a
second full-frame segmentation plus two independent crop margins at the
original coordinates. English summary titles above complete state rows
are read-only, including titles with high page confidence. These checks
cannot fix every font or distinguish all similar Han characters.

A dependency description can repeat a button label. A separate mention
check may explain that substring only when both endpoint controls appear
once below it at high confidence. The complete packed text must agree
despite a weak score, and two additional native crops and two neural crops
must each confirm the sentence at 90 or better. The description is
read-only. A second standalone control or conflicting line still blocks
an unscoped gesture.

A weak value box that spans two glyph cells and double-counts a zero-score
last glyph is treated as a segmentation error only with a reliable key
and separator, matching packed readings, and fresh native checks on both
the suffix and the entire relation. An intact competing value is never
overridden.

On an explicitly enabled Chinese dependency board, a status row can
shift an unrelated label vertically. The controller can restore read-only
context for one non-goal control when the heading, dependency edges and
all other controls agree, the full glyph crop and its margins are unique
and byte-identical, and two new native reads and two neural crops each
score at least 90. This cannot supply a requested field, value or terminal.
The raw words, foreground and exact target checks stay intact.

A truncated prefix that visibly cuts through the next character can be
reconsidered only when the cell gap and multiple intersecting strokes
are measurable. Two packed reads must show the full line and independent
crops at native resolution must confirm it. Duplicate checks still apply.

For a Chinese heading where a single TSV character spans several cells,
the nested boxes, gaps, twice-confirmed full title and source pixels must
support the same text. It is never a gesture target. A clipped state value
needs exact agreement on both native whole-line and isolated suffix reads.
For all headings, attached antialiasing can affect a one-pixel margin.
Do not use a recovered heading to authorize a tap.
