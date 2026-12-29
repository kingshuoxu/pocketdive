"""Recheck isolated English rows on the same capture, without goal hints."""
import re

from locator import label_key, ocr_labels
from ocr_fallback import _attached_edge, _bands, verify_summary_heading

_NAME = re.compile(r"[a-z]{2,24}(?: [a-z]{2,24})?")
_SUMMARY = re.compile(r"[a-z]+(?: [a-z]+){0,3} *[:=] *[a-z]+(?: [a-z]+){0,3}")
_SHORT = re.compile(r"[a-z]{3,5}")


def _isolated(frame, rgb, box, fraction, read, *, title=None):
    """Never read clipped words, neighbouring ink or a substring of a row."""
    x, y, w, h = box
    pad = round(fraction * h)
    if min(x, y, frame.width-x-w, frame.height-y-h) < pad:
        return None
    crop = rgb[y-pad:y+h+pad, x-pad:x+w+pad]
    ink = crop[:, :, 1] < 153
    ink[pad:pad+h, pad:pad+w] = False
    if ink.any():
        return None
    words = read(type(frame)(w+2*pad, h+2*pad, crop.tobytes()), "eng", psm=7)
    if title and any(t["confidence"] >= 80 and label_key(t["text"]) != title for t in words):
        raise RuntimeError("conflicting English title observations")
    if len(words) != 1 or tuple(words[0]["box"]) != (pad, pad, w, h):
        return None
    return words[0]


def _compact(frame, primary, labels, boxes, rgb, read, norm):
    """Recover one wholly omitted, compact word. Never replace a weak token."""
    if (len(boxes) != len(labels)+1 or labels[0].box != boxes[0]
            or any(row.confidence < 80 or not _NAME.fullmatch(row.text)
                   or row.box not in boxes for row in labels)):
        return primary
    missing = set(boxes) - {row.box for row in labels}
    if len(missing) != 1:
        return primary
    box, = missing
    x, y, w, h = box
    if not (16 <= h <= 100 and 1 <= w/h <= 2.5 and .20*frame.height <= y <= .90*frame.height):
        return primary
    # A second full-page segmentation must see exactly the same labels and
    # the single missing row. Its confidence alone cannot authorize input.
    sparse = read(frame, "eng", psm=11)
    page = list(ocr_labels(sparse))
    if (len(sparse) >= 100 or [row.box for row in page] != boxes
            or [r.text for r in page if r.box != box] != [r.text for r in labels]):
        return primary
    extra = [word for word in sparse if tuple(word["box"]) == box]
    if len(extra) != 1 or extra[0]["confidence"] < 35:
        return primary
    key = label_key(extra[0]["text"])
    if (not _SHORT.fullmatch(key) or page[boxes.index(box)].text != key
            or any(key in row.text.split() for row in labels)):
        return primary
    # Two distinct margins must each yield one high-confidence complete
    # word, with exactly the full ink bounds and the original spelling.
    scores = []
    for fraction in (.10, .30):
        verdict = _isolated(frame, rgb, box, fraction, read)
        if not verdict or verdict["confidence"] < 80 or verdict["text"] != extra[0]["text"]:
            return primary
        scores.append(verdict["confidence"])
    if max(scores) < 90:
        return primary
    restored = dict(extra[0], confidence=min(scores), center=[norm(x+w/2,frame.width), norm(y+h/2,frame.height)],
                    line=["verified", str(y)], word_number=1, verified_en_row=True)
    return [*primary, restored]


def _same_ink(rgb, box, page):
    """A thresholded edge may extend one pale pixel, but never lose a dark stroke."""
    x, y, w, h = box
    tx, ty, tw, th = page
    edges = (tx-x, ty-y, x+w-tx-tw, y+h-ty-th)
    if any(delta not in (0, 1) for delta in edges):
        return False
    outside = rgb[y:y+h, x:x+w, 1] < 120
    outside[ty-y:ty-y+th, tx-x:tx-x+tw] = False
    return not outside.any()


def _summary(frame, primary, labels, boxes, rgb, read, norm, np):
    """Reconfirm the title only, over two or more reliable visible assignments."""
    if len(boxes) < 3:
        return primary
    x, y, w, h = boxes[0]
    rows = [item for item in labels if item.box[1] > y+h]
    if (len(rows) != len(boxes)-1 or any(item.confidence < 80 or not _SUMMARY.fullmatch(item.text)
                                         for item in rows)):
        return primary
    old = [t for t in primary if t["box"][1] <= y+h]
    # A band needs two pixels per scanline. Include a single attached,
    # pale antialias tip instead of letting it contaminate every margin.
    # Never extend a missing heading or discard ink from the crop.
    full = _attached_edge(rgb, boxes[0], np) if old else None
    if full:
        edge = full[1] if full[1] < y else y+h
        x, y, w, h = full
        if ((rgb[edge, x:x+w, 1] < 120).any() or y < .06*frame.height
                or boxes[1][1] < y+2*h):
            return primary
        boxes = [full, *boxes[1:]]
    if old and (len(old) != 1 or old[0]["confidence"] >= 80
                or not _NAME.fullmatch(label_key(old[0]["text"]))
                or not _same_ink(rgb, boxes[0], old[0]["box"])):
        return primary
    try:
        import cv2
    except ImportError:
        return primary
    from ocr_rows import read_rows
    pair = read_rows(rgb, boxes[:1], _NAME, cv2, np).get(0)
    if not pair or pair[1] < 90 or " " in pair[0]:
        return primary
    key = pair[0]
    if old and key != label_key(old[0]["text"]):
        return primary
    crop = _isolated(frame, rgb, boxes[0], .18 if old else .30, read, title=key)
    if crop and crop["confidence"] >= 80 and not full:
        score = min(pair[1], crop["confidence"])
    elif old and pair[1] >= 98:
        # Anti-aliased title typography can keep an otherwise correct page
        # reading below the Tesseract floor. Require *all* characters in
        # two more binarized crops to agree with the page and both RGB crops.
        pad = round(h * .5)
        if min(x, y, frame.width-x-w, frame.height-y-h) < pad:
            return primary
        patch = rgb[y-pad:y+h+pad, x-pad:x+w+pad]
        mask = np.where(patch < 153, 0, 255).astype(np.uint8)
        confirmed = read_rows(mask, [(pad,pad,w,h)], _NAME, cv2, np, padding=(.24,.38)).get(0)
        if not confirmed or confirmed[0] != key or confirmed[1] < 98:
            return primary
        score = min(pair[1], confirmed[1])
    else:
        return primary
    if not old:
        sparse = read(frame, "eng", psm=11)
        head = [t for t in sparse if t["box"][1] <= y+h]
        if (len(sparse) >= 100 or len(head) != 1 or head[0]["confidence"] < 80
                or tuple(head[0]["box"]) != boxes[0] or label_key(head[0]["text"]) != key):
            return primary
    title = dict(old[0] if old else crop, box=list(boxes[0]), confidence=score,
                 center=[norm(x+w/2,frame.width),norm(y+h/2,frame.height)],
                 line=["readback", str(y)], word_number=1, readback_only=True)
    return [title, *(t for t in primary if t not in old)]


def recognize_english(frame, primary, read, norm):
    """Bounded supplementary evidence for sparse portrait pickers and summaries."""
    if not 2 <= len(primary) < 32 or len(frame.rgb) != frame.width*frame.height*3:
        return primary
    labels = list(ocr_labels(primary))
    if not 2 <= len(labels) <= 6:
        return primary
    summary = all(_SUMMARY.fullmatch(item.text) for item in labels[1:])
    if summary and _NAME.fullmatch(labels[0].text):
        if labels[0].confidence >= 80:
            # Even a strong native title above readback rows is not an
            # actionable control. Protect both the whole and each token.
            title = labels[0]
            x, y, w, h = title.box
            return [dict(t, readback_only=True, veto_labels=[title.text, label_key(t["text"])])
                    if x <= t["box"][0] < x+w and y <= t["box"][1] < y+h else t
                    for t in primary]
        if len(labels) == 2:
            return verify_summary_heading(frame, primary, read)
    if not summary and any(r.confidence < 80 or not _NAME.fullmatch(r.text) for r in labels):
        return primary
    try:
        import numpy as np
    except ImportError:
        return primary
    rgb = np.frombuffer(frame.rgb,dtype=np.uint8).reshape(frame.height,frame.width,3)
    boxes = _bands(rgb,np)
    if (not 3 <= len(boxes) <= 7 or not .06*frame.height <= boxes[0][1] <= .25*frame.height
            or any(b[1] < a[1]+2*a[3] for a,b in zip(boxes,boxes[1:]))):
        return primary
    if summary:
        return _summary(frame, primary, labels, boxes, rgb, read, norm, np)
    return _compact(frame, primary, labels, boxes, rgb, read, norm)
