"""Read-only evidence for one moved, non-goal dependency-board label."""
import re

from goal_order import parse_board
from locator import ocr_labels


def moved_label(reference, identity, criteria, terminal, frame, words, items, read):
    """Recover context only. Never alter raw OCR, eligible fields, or state rows."""
    if not reference or not identity or reference.language != "chi_sim":
        return None
    try:
        header, labels, plan = parse_board(criteria, items)
    except ValueError:
        return None
    old_header, expected, edges = identity
    if header != old_header or edges != plan.edges or len(labels) != len(expected)-1:
        return None
    missing = set(expected) - set(labels)
    if len(missing) != 1:
        return None
    name, = missing
    if (name in criteria or name in criteria.values() or name == terminal
            or not re.fullmatch(r"[\u3400-\u9fff]{2,12}", name)
            or tuple(k for k in expected if k != name) != labels
            or any(t.text == name for t in ocr_labels(words))):
        return None
    hits = [t for t in reference.words if t["text"] == name]
    if (len(hits) != 1 or hits[0]["confidence"] < 90 or hits[0].get("readback_only")
            or hits[0].get("line", [])[:1] != ["compact"]):
        return None
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    from ocr_fallback import _bands, _source_confirmation

    def pixels(f):
        return np.frombuffer(f.rgb, np.uint8).reshape(f.height, f.width, 3)
    if (reference.frame.width, reference.frame.height) != (frame.width, frame.height):
        return None
    before, after = pixels(reference.frame), pixels(frame)
    x, y, w, h = hits[0]["box"]
    pad = round(h/3)

    def crop(rgb, u, v):
        if u < pad or v < pad or u+w+pad > rgb.shape[1] or v+h+pad > rgb.shape[0]:
            return None
        return rgb[v-pad:v+h+pad, u-pad:u+w+pad]

    old = crop(before, x, y)
    if old is None or (x, y, w, h) not in _bands(before, np):
        return None
    matches = [box for box in _bands(after, np) if box[2:] == (w, h)
               and np.array_equal(crop(after, *box[:2]), old)]
    if len(matches) != 1:
        return None
    box, = matches
    u, v, _, _ = box
    row = [t for t in words if v <= t["box"][1]+t["box"][3]/2 < v+h]
    if (len(row) < 2 or len({tuple(t["line"]) for t in row}) != len(row)
            or any(t.confidence >= 80 for t in ocr_labels(row))
            or any(t.get("readback_only") or t["box"][0] < u or t["box"][0]+t["box"][2] > u+w
                   or t["confidence"] >= 80 and not (t["text"].isascii() and t["box"][2] < .5*h
                                                      and t["box"][3] < .6*h) for t in row)):
        return None
    # Exact pixels alone are insufficient. Re-read all glyphs in the new
    # screenshot with both recognizers under two different clean margins.
    score = _source_confirmation(frame, after, box, name, read, cv2, np)
    if score is None or score < 90:
        return None
    return name, u+w/2, v+h/2
