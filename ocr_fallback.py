"""Verify isolated screenshot text without a goal dictionary."""

import re

from locator import label_key, ocr_labels


# A fallback is a complete Han label or one literal read-back. Never guess
# missing separators, numbers, partial controls or arbitrary mixed-language text.
_HAN = r"[\u3400-\u9fff]+"
_COMPLETE = re.compile(_HAN + r"(?:\s*[:=]\s*" + _HAN + r")?")
_MAX_ROWS = 16
_EN_HEADING = re.compile(r"[a-z]{3,24}")


def _bands(rgb, np):
    """Isolated dark-on-light text rows. Skip dense scenes and adjacent columns."""
    ink = rgb[:, :, 1] < 153
    counts = ink.sum(axis=1)
    occupied = (counts >= 2) & (counts < .60 * ink.shape[1])
    edges = np.flatnonzero(np.diff(np.pad(occupied.astype("int8"), 1)))
    if len(edges) > 8 * _MAX_ROWS:
        return []
    boxes = []
    for top, bottom in edges.reshape(-1, 2).tolist():
        height = bottom - top
        if not 10 <= height <= 128:
            continue
        columns = np.flatnonzero(ink[top:bottom].any(axis=0))
        left, right = int(columns[0]), int(columns[-1]) + 1
        if not .5 * height <= right - left <= 18 * height:
            continue
        if np.any(np.diff(columns) > height):
            continue
        boxes.append((left, top, right - left, height))
        if len(boxes) > _MAX_ROWS:
            return []
    return boxes


def verify_summary_heading(frame, primary, read):
    """Recheck a weak English title above fully recognized readback rows.

    Never introduce a label, change its spelling or promote a field value.
    Require agreement between the original page, an isolated Tesseract
    observation and two high-confidence whole-row reads.
    """
    if not 2 <= len(primary) < 100:
        return primary
    title = min(primary, key=lambda t: t["box"][1])
    key = label_key(title["text"])
    if not 0 < title["confidence"] < 80 or not _EN_HEADING.fullmatch(key):
        return primary
    labels = list(ocr_labels(primary))
    if (len(labels) < 2 or labels[0].text != key or labels[0].box != tuple(title["box"])
            or any(row.confidence < 80 or not re.fullmatch(r"[a-z ]+[:=] *[a-z][a-z ]*", row.text)
                   for row in labels[1:])):
        return primary
    try:
        import cv2
        import numpy as np
    except ImportError:
        return primary
    from ocr_rows import read_rows
    rgb = np.frombuffer(frame.rgb, dtype=np.uint8).reshape(frame.height, frame.width, 3)
    boxes = _bands(rgb, np)
    if len(boxes) != len(labels) or boxes[0] != labels[0].box:
        return primary
    x, y, w, h = boxes[0]
    pad = round(h * .18)
    if (y > frame.height * .3 or x < pad or y < pad
            or x+w+pad > frame.width or y+h+pad > frame.height):
        return primary
    crop = rgb[y-pad:y+h+pad, x-pad:x+w+pad]
    margin = crop[:, :, 1] < 153
    margin[pad:pad+h, pad:pad+w] = False
    if margin.any():
        return primary
    pair = read_rows(rgb, boxes[:1], _EN_HEADING, cv2, np).get(0)
    if not pair or pair[0] != key or pair[1] < 90:
        return primary
    one = read(type(frame)(w+2*pad, h+2*pad, crop.tobytes()), "eng", psm=7)
    if (len(one) != 1 or one[0]["text"] != title["text"] or one[0]["confidence"] < 80
            or tuple(one[0]["box"]) != (pad, pad, w, h)):
        return primary
    score = min(pair[1], one[0]["confidence"])
    return [dict(t, confidence=score, readback_only=True) if t is title else t for t in primary]


def _probe(frame, boxes, rgb, size, psm, read, cv2, np):
    """Pack bounded, aspect-preserving row crops for one Tesseract call."""
    widths = [round(w * size / h) for _, _, w, h in boxes]
    stride = size + 24
    canvas = np.full((stride * len(boxes), 40 + max(widths), 3), 255, "uint8")
    for i, (x, y, w, h) in enumerate(boxes):
        crop = rgb[y:y+h, x:x+w]
        if psm == 7:
            # Preserve finer strokes during resampling of a single weak row.
            scaled = cv2.resize(crop, (widths[i], size), interpolation=cv2.INTER_CUBIC)
            scaled = np.where(scaled < 180, 0, 255).astype("uint8")
        else:
            mask = np.where(crop < 160, 0, 255).astype("uint8")
            scaled = cv2.resize(mask, (widths[i], size), interpolation=cv2.INTER_LINEAR)
        start = i * stride + 12
        canvas[start:start+size, 20:20+widths[i]] = scaled
    sheet = type(frame)(canvas.shape[1], canvas.shape[0], canvas.tobytes())
    tokens = read(sheet, "chi_sim", psm=psm)
    if len(tokens) >= 100:  # The final label may be truncated.
        raise RuntimeError("Chinese row OCR reached the token limit")
    groups = {}
    for token in tokens:
        x, y, w, h = token["box"]
        row = (y + h // 2) // stride
        if (not 0 <= row < len(boxes) or h <= 0 or w <= 0
                or y < row * stride - 6 or y+h > (row+1) * stride + 6):
            return {}
        groups.setdefault(row, []).append(token)

    readings = {}
    for row, words in groups.items():
        # Never join fragments across TSV lines, silently drop a weak token,
        # or promote a short substring of the ink to a standalone target.
        if len({tuple(t["line"]) for t in words}) != 1:
            continue
        left = min(t["box"][0] for t in words)
        right = max(t["box"][0] + t["box"][2] for t in words)
        if left > 20 + size * .23 or right < 20 + widths[row] - size * .23:
            continue
        text = label_key(" ".join(t["text"] for t in words))
        if _COMPLETE.fullmatch(text):
            readings[row] = (text, min(t["confidence"] for t in words))
    return readings


def _canonical(text):
    return re.sub(r"\s*([:=])\s*", r"\1", text)


def _consistent_row(original, reading):
    """A pair of whole-row observations may complete fragments, never erase a veto."""
    ordered = sorted(original, key=lambda t: t["box"][0])
    row = _canonical(label_key(" ".join(t["text"] for t in ordered)))
    if row == reading:
        return True
    if ordered and all(t["confidence"] >= 80 for t in ordered):
        return False  # A complete reliable label cannot silently gain a prefix.
    # A longer reading or an existing relation must never become a short tap.
    if reading in row or (re.search("[:=]", row) and not re.search("[:=]", reading)):
        return False
    if re.search("[:=]", row):
        # Preserve the exact delimiter and every nonzero-confidence value
        # glyph. A zero-confidence glyph is an erasure, not a substitution
        # vote. Do not drop or insert characters in the existing value.
        if re.findall("[:=]", row) != re.findall("[:=]", reading):
            return False
        old, new = (re.split("[:=]", text)[1] for text in (row, reading))
        if old != new and old:
            confidences = [t["confidence"] for t in ordered for ch in label_key(t["text"])
                           if not ch.isspace()]
            if (len(old) != len(new) or len(confidences) != len(row)
                    or any(a != b and score > 0
                           for a, b, score in zip(old, new, confidences[-len(old):]))):
                return False
    # Page OCR may split a four-glyph heading into a confident prefix,
    # low-confidence fragments in the middle and a confident suffix.
    # Require every reliable token in spatial order, with no reuse.
    offset = 0
    for word in ordered:
        if word["confidence"] >= 80:
            key = _canonical(label_key(word["text"]))
            index = reading.find(key, offset)
            if index < 0:
                return False
            offset = index + len(key)
    return True


def _clipped_prefix(original, box, paired, observed):
    """Recognize one omitted final glyph only with four full-row reads.

    The page segment must stop a glyph short of the actual ink. Merely
    sharing a prefix with a longer string is never enough.
    """
    text, score = paired
    if (not original or score < 90 or not re.fullmatch(_HAN, text)
            or len(observed) != 2 or any(t != text or c < 80 for t, c in observed)):
        return False
    ordered = sorted(original, key=lambda t: t["box"][0])
    if (any(t["confidence"] < 80 for t in ordered)
            or len({tuple(t["line"]) for t in ordered}) != 1
            or label_key(" ".join(t["text"] for t in ordered)) != text[:-1]):
        return False
    x, _, w, h = box
    start = ordered[0]["box"][0]
    end = max(t["box"][0] + t["box"][2] for t in ordered)
    pitch = w / len(text)
    return (.8 * h <= pitch <= 1.2 * h and abs(start - x) <= .2 * h
            and .75 * pitch <= x + w - end <= 1.3 * pitch)


def _merge(frame, primary, boxes, probes, norm, pairs=None, compact=()):
    """Keep whole rows. Conflicting confident evidence is a veto, never a vote."""
    output = list(primary)
    conflicts = set()
    for index, (x, y, w, h) in enumerate(boxes):
        observed = [p[index] for p in probes if index in p]
        paired = (pairs or {}).get(index)
        if not (observed or paired):
            continue
        original = [t for t in primary if y <= t["box"][1]+t["box"][3]/2 < y+h]
        if any(t["box"][0] < x - h/2 or t["box"][0]+t["box"][2] > x+w+h/2
               for t in original):
            continue  # Other screen content shares this row.
        labels = list(ocr_labels(original))
        reliable = [label for label in labels if label.confidence >= 80]
        choices = [pair for pair in observed if pair[1] >= 80]
        clipped = False
        if paired:
            clipped = index in compact and _clipped_prefix(original, boxes[index], paired, observed)
            if clipped:
                # Even a weak copy outside this rectangle prevents treating
                # the full row as an unambiguous control.
                others = [t for t in primary if t not in original]
                if any(label.text == paired[0] for label in ocr_labels(others)):
                    raise RuntimeError("possible duplicate of a clipped OCR label")
            if clipped or _consistent_row(original, paired[0]):
                # Only compatible whole-row evidence can replace a fragmented
                # row. Its original box is retained. A displaced reading may
                # still veto a supposedly unique control elsewhere.
                conflicts.update(_canonical(label.text) for label in labels
                                 if _canonical(label.text) != paired[0])
                reliable = []
                labels = []
            elif not reliable:
                # Never authorize a replacement for a weak, contrary state.
                conflicts.add(paired[0])
                continue
            choices.append(paired)
        if not choices:
            # Even an uncertain second copy is grounds to veto a tap. A
            # primary reading of this same row is not a second copy.
            if not original:
                conflicts.update(_canonical(text) for text, _ in observed)
            continue
        confident = {_canonical(text) for text, _ in choices}
        if len(confident) == 1 and reliable:
            # Read-back fields span a whole horizontal row. A gap after
            # punctuation may split one such row into two compact labels.
            reading = next(iter(confident))
            if re.search("[:=]", reading):
                row = _canonical(label_key(" ".join(
                    t["text"] for t in sorted(original, key=lambda t: t["box"][0]))))
                if row == reading and len(reliable) == len(labels):
                    continue
                # A literal field + separator with *no* recognized value
                # can be replaced by a complete observation of that row.
                # Never stitch in a suffix or override a different value.
                end = max(t["box"][0] + t["box"][2] for t in original)
                if (row.endswith((":", "=")) and reading.startswith(row)
                        and x+w-end >= .5*h):
                    reliable = []
        confident.update(_canonical(label.text) for label in reliable)
        if len(confident) > 1:
            if any(re.search("[:=]", text) for text in confident):
                raise RuntimeError("conflicting OCR readings for a state row")
            # Withhold both readings. One label elsewhere cannot count as
            # unique if another occurrence is a possible interpretation here.
            conflicts.update(confident)
            output = [dict(t, confidence=0) if t in original else t for t in output]
            continue
        if reliable:
            continue

        text, confidence = (min if clipped else max)(choices, key=lambda pair: pair[1])
        # Retain weak OCR evidence when a new reading would remove an
        # existing relation or convert a longer label to a substring.
        before = [_canonical(label.text) for label in labels]
        corroborated = (len(observed) == 3 and all(t == text for t, _ in observed)
                        and all(label.confidence == 0 for label in labels))
        if any(key != _canonical(text) and
               ((_COMPLETE.fullmatch(key) and not corroborated) or _canonical(text) in key
                or (re.search("[:=]", key) and not re.search("[:=]", text)))
               for key in before):
            continue
        output = [t for t in output if t not in original]
        output.append({"text": text, "confidence": confidence, "box": [x, y, w, h],
                       "center": [norm(x+w/2, frame.width), norm(y+h/2, frame.height)],
                       "line": ["compact", str(index)], "word_number": 1})
        # A substring in a longer Han label can resemble a second target.
        # Only attest continuous text with agreement across both engines.
        if (index in compact and paired and paired[1] >= 90 and paired[0] == text
                and re.fullmatch(_HAN, text) and .8 <= w / (h * len(text)) <= 1.2
                and any(t == text and score >= 60 for t, score in observed)):
            output[-1]["verified_han_row"] = True
    if conflicts and any(_canonical(label.text) in conflicts and label.confidence >= 80
                         for label in ocr_labels(output)):
        raise RuntimeError("possible duplicate in conflicting OCR readings")
    if len(output) > 100:
        raise RuntimeError("Chinese OCR observation exceeds token budget")
    return sorted(output, key=lambda t: (t["box"][1], t["box"][0]))


def _native_short_row(frame, rgb, box, paired, read, cv2, np):
    """Verify an otherwise undetected small row before binarizing or resizing it.

    Preserve tiny strokes by running two segmentations directly on source
    pixels. Require agreement with both clean-margin neural reads. A missing
    or weak crop is never counted towards the four required observations.
    """
    from ocr_rows import read_rows
    x, y, w, h = box
    margins = (.2, .5)
    full = read_rows(rgb, [box], _COMPLETE, cv2, np, padding=margins).get(0)
    if not full:
        return None
    text, score = full
    if text != paired[0]:
        raise RuntimeError("conflicting Chinese row observations")
    if score < 90:
        return None
    scores = []
    for margin, mode in zip(margins, (13, 11)):
        # Both clean margins and their source bounds were checked above.
        pad = round(h * margin)
        crop = rgb[y-pad:y+h+pad, x-pad:x+w+pad]
        words = read(type(frame)(w+2*pad, h+2*pad, crop.tobytes()), "chi_sim", psm=mode)
        if not words or len(words) >= 100:
            continue
        separate = len({tuple(t["line"]) for t in words}) != 1
        if separate:
            # Sparse mode can assign a separate TSV block to each glyph.
            # Such blocks cannot propose a label. They may only check a
            # prior whole-line read, one full-confidence glyph per cell.
            if mode != 11 or not scores or len(words) != len(text):
                continue
            words = sorted(words, key=lambda t: t["box"][0])
            pitch = w / len(text)
            if any(len(t["text"]) != 1 or not .5*h <= th <= 1.2*h
                   or not .5*pitch <= tw <= 1.1*pitch
                   or abs(tx+tw/2-pad-(j+.5)*pitch) > .15*pitch
                   or abs(ty+th/2-pad-h/2) > .23*h
                   for j, t in enumerate(words) for tx, ty, tw, th in [t["box"]]):
                continue
        left = min(t["box"][0] for t in words)
        right = max(t["box"][0]+t["box"][2] for t in words)
        if abs(left-pad) > .2*h or abs(right-pad-w) > .2*h:
            continue
        confidence = min(t["confidence"] for t in words)
        if confidence >= 80:
            agrees = (all(t["text"] == ch for t, ch in zip(words, text, strict=True))
                      if separate else label_key(" ".join(t["text"] for t in words)) == text)
            if not agrees:
                raise RuntimeError("conflicting lossless Chinese row observations")
            scores.append(confidence)
    if len(scores) == 2:
        return text, min(score, paired[1], *scores)
    return None


def recognize_chinese(frame, primary, read, norm):
    """Optional compact-row fallback. Coordinates always refer to the original pixels."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return primary
    if len(primary) >= 100:
        raise RuntimeError("Chinese OCR observation may be truncated")
    rgb = np.frombuffer(frame.rgb, dtype=np.uint8).reshape(frame.height, frame.width, 3)
    boxes = _bands(rgb, np)
    if not boxes:
        return primary
    from ocr_rows import read_rows
    pairs = read_rows(rgb, boxes, _COMPLETE, cv2, np)
    # For small isolated labels missed entirely by page segmentation, try
    # lossless whole-row recognition first. Bound the extra subprocesses.
    native = set()
    eligible = [i for i, (x, y, w, h) in enumerate(boxes)
                if h <= 28 and i in pairs and re.fullmatch(_HAN, pairs[i][0])
                and not any(y <= t["box"][1]+t["box"][3]/2 < y+h for t in primary)]
    for i in eligible[:2]:
        result = _native_short_row(frame, rgb, boxes[i], pairs[i], read, cv2, np)
        if result:
            if any(label.text == result[0] for label in ocr_labels(primary)):
                raise RuntimeError("possible duplicate of a lossless OCR label")
            pairs[i] = result
            native.add(i)
    # Compact and sparse segmentation complement the default page analysis.
    indices = [i for i in range(len(boxes)) if i not in native]
    remaining = [boxes[i] for i in indices]
    probes = []
    for size, psm in ((24, 6), (32, 11)):
        sheet = _probe(frame, remaining, rgb, size, psm, read, cv2, np) if remaining else {}
        probes.append({indices[i]: value for i, value in sheet.items()})
    # Only recheck weak, identical proposals from both segmentations. Never
    # pool confidence scores: the single-line read must meet the same floor.
    retries = {}
    unresolved = [i for i, (text, score) in probes[0].items()
                  if i not in pairs and i in probes[1] and probes[1][i][0] == text and re.fullmatch(_HAN, text)
                  and max(score, probes[1][i][1]) < 80]
    for index in unresolved[:2]:
        result = _probe(frame, [boxes[index]], rgb, 36, 7, read, cv2, np)
        if 0 in result and result[0][0] == probes[0][index][0]:
            retries[index] = result[0]
    compact = set()
    for i in pairs:
        x, y, w, h = boxes[i]
        columns = np.flatnonzero((rgb[y:y+h, x:x+w, 1] < 153).any(axis=0))
        if np.diff(columns).max(initial=0) <= .30 * h:
            compact.add(i)
    return _merge(frame, primary, boxes, probes + [retries], norm, pairs, compact)
