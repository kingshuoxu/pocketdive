"""Deterministic locator. No model or network calls live in this module."""
from collections import defaultdict
from dataclasses import dataclass
import re
import unicodedata


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def target_from_task(task):
    for pattern in (
        r'\s*(?:点击|点按|点)\s*[「『“"]([^」』”"\r\n]+)[」』”"]\s*[。！]?\s*',
        r"""\s*(?:tap|click)\s*["']([^"'\r\n]+)["']\s*[.!]?\s*""",
    ):
        match = re.fullmatch(pattern, task, re.IGNORECASE)
        if match and 0 < len(match[1].strip()) <= 120:
            return match[1].strip()
    return None


def text_hits(target, words, normalize_point, confidence_floor=80):
    if not target:
        return []
    goal = normalize(target)
    if not goal:
        return []
    cjk = bool(re.fullmatch(r"[\u3400-\u9fff]+", goal))
    lines = defaultdict(list)
    for idx, token in enumerate(words):
        lines[tuple(token.get("line", (idx,)))].append(token)
    matches = []
    for line in lines.values():
        for start in range(len(line)):
            span = []
            for word in line[start:start+12]:
                prev = span[-1].get("word_number") if span else None
                if prev is not None and word.get("word_number") != prev + 1:
                    break
                if word.get("confidence", 0) < confidence_floor:
                    break
                span.append(word)
                text = normalize(("" if cjk else " ").join(word["text"] for word in span))
                if text == goal:
                    boxes = [x["box"] for x in span]
                    x = (min(b[0] for b in boxes) + max(b[0] + b[2] for b in boxes)) / 2
                    y = (min(b[1] for b in boxes) + max(b[1] + b[3] for b in boxes)) / 2
                    matches.append(normalize_point(x, y))
                    break
                if not goal.startswith(text if cjk else text + " "):
                    break
    return matches


@dataclass(frozen=True)
class OcrLabel:
    text: str
    box: tuple
    confidence: float

    def center(self, point):
        x, y, w, h = self.box
        return point(x + w / 2, y + h / 2)


def label_key(text):
    value = normalize(text)
    # Tesseract may emit separate tokens for adjacent Han characters.
    return re.sub(r"(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])", "", value)


def ocr_labels(words):
    """Group nearby words on the same visual baseline, even across TSV blocks."""
    rows = []
    for word in sorted(words, key=lambda w: (w["box"][1] + w["box"][3] / 2, w["box"][0])):
        x, y, width, height = word["box"]
        if width <= 0 or height <= 0:
            continue
        middle = y + height / 2
        row = next((items for center, size, items in rows
                    if abs(center-middle) <= .40 * min(size,height)), None)
        if row is None:
            row = []
            rows.append((middle,height,row))
        row.append(word)

    def collapse(words):
        boxes = [w["box"] for w in words]
        left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
        right, bottom = max(b[0]+b[2] for b in boxes), max(b[1]+b[3] for b in boxes)
        return OcrLabel(label_key(" ".join(w["text"] for w in words)),
                        (left,top,right-left,bottom-top), min(w.get("confidence",0) for w in words))

    for _, _, line in rows:
        group = []
        for word in sorted(line,key=lambda w:w["box"][0]):
            if group:
                px, _, pw, ph = group[-1]["box"]
                nx, _, _, nh = word["box"]
                if nx - (px + pw) > max(6, 1.12*min(ph,nh)):
                    yield collapse(group)
                    group = []
            group.append(word)
        if group:
            yield collapse(group)


def label_hits(target, words, point, confidence_floor=80, region=None):
    key = label_key(target or "")
    return [label.center(point) for label in ocr_labels(words)
            if key and label.text == key and label.confidence >= confidence_floor
            and in_region(*label.center(point),region)]


def boxes_overlap(a, b):
    left, top = max(a[0],b[0]), max(a[1],b[1])
    right, bottom = min(a[0]+a[2],b[0]+b[2]), min(a[1]+a[3],b[1]+b[3])
    return max(0,right-left)*max(0,bottom-top)


def corroborated_sparse_hits(target, words, sparse_words, point, region=None):
    key = label_key(target or "")
    primary = list(ocr_labels(words))
    hits = [x for x in ocr_labels(sparse_words)
            if key and x.text == key and x.confidence >= 80 and in_region(*x.center(point),region)]
    if len(hits) != 1:
        return [hit.center(point) for hit in hits]
    hit = hits[0]
    # A different complete, confident reading in the same place is not a license
    # to press a substring or to guess at a different numeral.
    if any(x.text != key and x.confidence >= 80 and boxes_overlap(hit.box,x.box) >= .4*hit.box[2]*hit.box[3]
           for x in primary):
        return []
    return [hit.center(point)]


def icon_hit(frame, path, threshold=.92, gap=.065):
    """Locate a known icon template, not an arbitrary icon's meaning."""
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("icon templates require the optional opencv-python-headless package") from exc
    from pathlib import Path
    f = Path(path)
    if not f.is_file() or f.stat().st_size > 1_000_000:
        raise ValueError("icon template must be a local file smaller than 1 MB")
    blob = f.read_bytes()
    if not blob.startswith(b"\x89PNG\r\n\x1a\n") or len(blob) < 24:
        raise ValueError("icon template must be PNG")
    if max(int.from_bytes(blob[16:20],"big"),int.from_bytes(blob[20:24],"big")) > 320:
        raise ValueError("icon template exceeds 320 pixels per side")
    template = cv2.imdecode(np.frombuffer(blob, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    if template is None or min(template.shape) < 8 or template.std() < 12:
        raise ValueError("icon template needs visible contrast and at least 8 pixels per side")
    rgb = np.frombuffer(frame.rgb, dtype=np.uint8).reshape(frame.height, frame.width, 3)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    candidates = []
    for scale in (1., .85, 1.2):
        img = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        h, w = img.shape
        if w > frame.width or h > frame.height:
            continue
        score = cv2.matchTemplate(gray, img, cv2.TM_CCOEFF_NORMED)
        for _ in range(2):
            _, value, _, (x,y) = cv2.minMaxLoc(score)
            candidates.append((value, x+(w-1)/2, y+(h-1)/2, w, h))
            score[max(0,y-h//2):y+h//2+1, max(0,x-w//2):x+w//2+1] = -1
    if not candidates:
        return None
    candidates.sort(reverse=True)
    score,x,y,w,h = candidates[0]
    runner = max((v for v, px, py, _, _ in candidates[1:]
                  if abs(px-x) > w/2 or abs(py-y) > h/2), default=-1)
    if score < threshold or score-runner < gap:
        return None
    return x,y


REGIONS = ("top-left", "top-right", "bottom-left", "bottom-right")


def in_region(x, y, region):
    if not region:
        return True
    vertical, horizontal = region.split("-")
    return (y < 500) == (vertical == "top") and (x < 500) == (horizontal == "left")
