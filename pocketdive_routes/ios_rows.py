"""Pixel corroboration for non-interactive, centered, two-cell iOS text.

Only the test runner opts in. No command, catalog, model, or stored state is
available here. Do not reuse a recognized row as a tap target.
"""
import re

from locator import label_key
from ocr_fallback import _canonical
from ocr_rows import _engine, _predict
from .cells import _pair, _literal

PAIR = re.compile(r"[\u3400-\u9fff]{2}")


def joined(words):
    return _canonical(label_key(" ".join(t["text"] for t in sorted(words, key=lambda t: t["box"][0]))))


def oversegmented(row, expected, box, key_width):
    """A spurious narrow prefix followed by the *entire* weak two-glyph key.

    A complete alternative value, replacement character or a third full glyph
    never qualifies. Both OCR passes must have the same segmentation defect.
    """
    key = expected.split("=")[0]
    if not PAIR.fullmatch(key) or len(row) < 2:
        return False
    first, second, *_ = sorted(row, key=lambda t: t["box"][0])
    prefix = first["text"]
    if (not re.fullmatch(r"[\u3400-\u9fff]", prefix) or second["text"] != key
            or second["confidence"] >= 80 or joined(row) != prefix + expected
            or any(t.get("readback_only") or t.get("veto_labels") for t in row)):
        return False
    x, y, w, h = box
    a, b, c, d = first["box"]
    u, v, r, s = second["box"]
    return (abs(a-x) <= 2 and abs(b-y) <= 2 and abs(d-h) <= 2 and .32*h <= c <= .65*h
            and a+c-2 <= u <= x+.6*key_width and abs(v-y) <= 2 and abs(s-h) <= 2
            and abs(u+r-x-w) <= 2)


def invalid_value_boxes(tokens, text, box, start, gutter):
    """The key covers the entire equation and the value boxes cross the gutter.

    Require a contradictory segmentation, never a valid alternative reading.
    Reject confident text and any viable placement of the alternative.
    """
    if len(tokens) != 4 or any(t.get("readback_only") or t.get("veto_labels") for t in tokens):
        return False
    key, eq, left, right = sorted(tokens, key=lambda t: t["box"][0])
    subject, value = text.split("=")
    if (key["text"] != subject or eq["text"] != "=" or eq["confidence"] < 80
            or left["text"] != value[0] or len(right["text"]) != 1
            or not PAIR.fullmatch(left["text"] + right["text"])
            or max(t["confidence"] for t in (key, left, right)) >= 80):
        return False
    x, y, w, h = box
    a, b, c, d = key["box"]
    u, v, r, s = left["box"]
    j, k, m, n = right["box"]
    return (max(abs(a-x), abs(b-y), abs(c-w), abs(d-h)) <= 2
            and x+.38*w < eq["box"][0] < x+start and u >= x+start-2
            and u+r >= x+start+gutter[1]+.15*h and j >= x+start+gutter[1]+.15*h
            and min(n, s) > 1.3*h and v < y and k < y)


def _crops(img, fractions, cv2):
    h = img.shape[0]
    for margin in sorted({round(h*f) for f in fractions}):
        clip = cv2.copyMakeBorder(img, margin, margin, margin, margin, cv2.BORDER_CONSTANT,
                                  value=(255, 255, 255))
        yield cv2.resize(clip, (round(48*clip.shape[1]/clip.shape[0]), 48))


def consensus(engine, img, fractions, floor, np, cv2):
    reads = list(_predict(engine, _crops(img, fractions, cv2), np))
    if len({text for text, _ in reads}) != 1:
        return
    good = [score for _, score in reads if score >= floor]
    if len(good) >= 2:
        return reads[0][0], min(good)


def corroborate(frame, rgb, box, rows, state, read, cv2, np):
    """Require clean gutters, concordant whole and part readings and source OCR."""
    x, y, w, h = box
    if not (24 <= h <= 84 and abs(x+w/2-frame.width/2) <= .20*h):
        return
    pad = round(.45*h)
    if min(x, y, frame.width-x-w, frame.height-y-h) < pad:
        return
    outside = rgb[y-pad:y+h+pad, x-pad:x+w+pad, 1] < 153
    outside[pad:pad+h, pad:pad+w] = False
    if outside.any():
        return
    img = rgb[y:y+h, x:x+w]
    ink = img[:, :, 1] < 153
    if state:
        # Caller already required a physical two-stroke equals sign.
        cols = np.flatnonzero(ink.any(axis=0))
        gaps = np.flatnonzero(np.diff(cols) > .24*h)
        if len(gaps) != 2:
            gaps = np.flatnonzero(np.diff(cols) > .34*h)
        if len(gaps) != 2:
            return
        end, start = int(cols[gaps[0]])+1, int(cols[gaps[1]+1])
        parts = (img[:, :end], img[:, start:])
    else:
        end = w
        parts = (img,)
    if not all(_pair(part[:, :, 1] < 153, np) for part in parts):
        return
    engine = _engine()
    if engine is None:
        return
    segments = [consensus(engine, part, (.04, .08, .12, .16), 98, np, cv2) for part in parts]
    if not all(seg and PAIR.fullmatch(seg[0]) for seg in segments):
        return
    text = "=".join(seg[0] for seg in segments)
    whole = consensus(engine, img, (.05, .10, .15, .20, .25, .30, .35, .40), 90, np, cv2)
    if not whole or whole[0] != text:
        return
    # Do not override a different proposed mapping. Only an identical row
    # or a repeated, physically impossible extra prefix can use this path.
    broken = False
    if not (all(joined(row) == text for row in rows)
            or all(oversegmented(row, text, box, end) for row in rows)):
        if not state or not rows[0] or joined(rows[0]) != joined(rows[1]):
            return
        value = parts[1]
        gutter = _pair(value[:, :, 1] < 153, np)
        if not all(invalid_value_boxes(row, text, box, start, gutter) for row in rows):
            return
        # Never infer the disputed glyph from context. Require every isolated
        # cell crop and every whole-value crop to agree at >=98 per character.
        target = segments[1][0]
        if not (_literal(value, target, cv2, np)
                and _literal(value[:, :gutter[0]], target[0], cv2, np)
                and _literal(value[:, gutter[1]:], target[1], cv2, np)):
            return
        broken = True
    hits = 0
    for f in (.12, .16, .20, .25, .30):
        pad = round(h*f)
        clip = rgb[y-pad:y+h+pad, x-pad:x+w+pad]
        tokens = read(type(frame)(clip.shape[1], clip.shape[0], clip.tobytes()), "chi_sim", psm=7 if broken else 13)
        if not tokens or len(tokens) >= 100 or len({tuple(t["line"]) for t in tokens}) != 1:
            continue
        if joined(tokens) != text:
            if all(t["confidence"] >= 80 for t in tokens):
                return
            continue
        if (abs(min(t["box"][0] for t in tokens)-pad) <= .22*h and
                abs(max(t["box"][0]+t["box"][2] for t in tokens)-pad-w) <= .22*h):
            hits += 1
    if hits >= 2:
        return text, min(whole[1], *(seg[1] for seg in segments))
