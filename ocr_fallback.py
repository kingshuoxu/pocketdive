"""Recover short Chinese labels from a single screenshot, without a goal dictionary."""

import re

from locator import label_key, ocr_labels


# A fallback is a complete Han label or one literal read-back. Never guess
# missing separators, numbers, partial controls or arbitrary mixed-language text.
_HAN = r"[\u3400-\u9fff]+"
_COMPLETE = re.compile(_HAN + r"(?:\s*[:=]\s*" + _HAN + r")?")
_MAX_ROWS = 16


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


def _merge(frame, primary, boxes, probes, norm):
    """Keep whole rows. Conflicting confident evidence is a veto, never a vote."""
    output = list(primary)
    conflicts = set()
    for index, (x, y, w, h) in enumerate(boxes):
        observed = [p[index] for p in probes if index in p]
        if not observed:
            continue
        choices = [pair for pair in observed if pair[1] >= 80]
        original = [t for t in primary if y <= t["box"][1]+t["box"][3]/2 < y+h]
        if any(t["box"][0] < x - h/2 or t["box"][0]+t["box"][2] > x+w+h/2
               for t in original):
            continue  # Other screen content shares this row.
        labels = list(ocr_labels(original))
        reliable = [label for label in labels if label.confidence >= 80]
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

        text, confidence = max(choices, key=lambda pair: pair[1])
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
    if conflicts and any(_canonical(label.text) in conflicts and label.confidence >= 80
                         for label in ocr_labels(output)):
        raise RuntimeError("possible duplicate in conflicting OCR readings")
    if len(output) > 100:
        raise RuntimeError("Chinese OCR observation exceeds token budget")
    return sorted(output, key=lambda t: (t["box"][1], t["box"][0]))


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
    # Compact and sparse segmentation complement the default page analysis.
    probes = [_probe(frame, boxes, rgb, size, psm, read, cv2, np)
              for size, psm in ((24, 6), (32, 11))]
    # Only recheck weak, identical proposals from both segmentations. Never
    # pool confidence scores: the single-line read must meet the same floor.
    retries = {}
    unresolved = [i for i, (text, score) in probes[0].items()
                  if i in probes[1] and probes[1][i][0] == text and re.fullmatch(_HAN, text)
                  and max(score, probes[1][i][1]) < 80]
    for index in unresolved[:2]:
        result = _probe(frame, [boxes[index]], rgb, 36, 7, read, cv2, np)
        if 0 in result and result[0][0] == probes[0][index][0]:
            retries[index] = result[0]
    return _merge(frame, primary, boxes, probes + [retries], norm)
