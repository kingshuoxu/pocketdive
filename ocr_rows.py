"""Optional offline recognizer for bounded, isolated dark-on-light Han rows.

Only the immutable model is cached. Every observation runs on the current
pixels. The recognizer never receives a goal, vocabulary hints or an app tree.
"""
from functools import lru_cache
import hashlib
from importlib.metadata import distribution, PackageNotFoundError
import re

from locator import label_key

_MODEL = "rapidocr/models/PP-OCRv6_rec_small.onnx"
_SHA = "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884"


@lru_cache(maxsize=1)
def _engine():
    try:
        package = distribution("rapidocr")
    except PackageNotFoundError:
        return None
    if package.version != "3.10.1":
        return None
    try:
        import onnxruntime as ort
    except ImportError:
        return None
    # Load the same bytes verified here. Do not import the download-capable
    # wrapper, fetch missing weights or send pixels off device.
    model = package.locate_file(_MODEL).read_bytes()
    if hashlib.sha256(model).hexdigest() != _SHA:
        raise RuntimeError("unexpected Chinese OCR model")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    session = ort.InferenceSession(model, sess_options=opts, providers=["CPUExecutionProvider"])
    alphabet = [""] + session.get_modelmeta().custom_metadata_map["character"].split("\n") + [" "]
    if len(alphabet) != session.get_outputs()[0].shape[-1]:
        raise RuntimeError("Chinese OCR alphabet mismatch")
    return session, alphabet


def _decode(scores, alphabet):
    """Greedy CTC. The weakest non-space character, including '=' or ':', sets the score."""
    ids = scores.argmax(axis=1)
    text, floor, previous = [], 1., 0
    for i, idx in enumerate(ids):
        if idx and idx != previous:
            ch = alphabet[idx]
            text.append(ch)
            if not ch.isspace():
                floor = min(floor, float(scores[i, idx]))
        previous = idx
    return re.sub(r"\s*([:=])\s*", r"\1", label_key("".join(text))), floor * 100


def _predict(engine, crops, np):
    session, alphabet = engine
    # Limit the width and batch independently of the screen's pixel count.
    # Two 18-character rows fit within 2 x 48 x 896 pixels before inference.
    for i in range(0, len(crops), 2):
        rows = crops[i:i+2]
        batch = np.zeros((len(rows), 3, 48, max(160, *(r.shape[1] for r in rows))), np.float32)
        for k, row in enumerate(rows):
            target = batch[k, :, :, :row.shape[1]]
            target[:] = row[:, :, ::-1].transpose(2, 0, 1)
            target /= 127.5
            target -= 1.
        output, = session.run(None, {session.get_inputs()[0].name: batch})
        for scores in output:
            yield _decode(scores, alphabet)


def read_rows(rgb, boxes, complete, cv2, np):
    """Require the same whole reading from two distinct margins, never sum confidences."""
    engine = _engine()
    if engine is None:
        return {}
    observations = {}
    for i, (x, y, w, h) in enumerate(boxes):
        ink = rgb[y:y+h, x:x+w, 1] < 153
        if (.04 < ink.mean() < .70 and w >= h * 1.45
                and np.diff(np.flatnonzero(ink.any(axis=0))).max(initial=0) < h * .65):
            observations[i] = []
    margins = {i: set() for i in observations}
    for fraction in (.10, .18, .24, .30):
        ids, crops = [], []
        for i, readings in observations.items():
            if len(readings) >= 2:
                continue
            x, y, w, h = boxes[i]
            pad = round(h * fraction)
            if pad in margins[i]:
                continue
            margins[i].add(pad)
            if x < pad or y < pad or x+w+pad > rgb.shape[1] or y+h+pad > rgb.shape[0]:
                continue
            crop = rgb[y-pad:y+h+pad, x-pad:x+w+pad]
            # Padding must contain no other controls, text or border ink.
            margin = (crop[:, :, 1] < 153)
            margin[pad:pad+h, pad:pad+w] = False
            if margin.any():
                continue
            width = round(48 * crop.shape[1] / crop.shape[0])
            if not 1 <= width <= 896:
                continue
            ids.append(i)
            crops.append(cv2.resize(crop, (width, 48)))
        for i, (text, score) in zip(ids, _predict(engine, crops, np), strict=True):
            if score >= 80:
                observations[i].append((text, score))
    out = {}
    for i, reads in observations.items():
        if not any(complete.fullmatch(t) for t, _ in reads):
            continue
        if len(set(t for t, _ in reads)) > 1:
            raise RuntimeError("conflicting Chinese row observations")
        if len(reads) == 2:
            text = reads[0][0]
            _, _, w, h = boxes[i]
            if .75 * len(text) <= w/h <= 1.3 * len(text):
                out[i] = text, min(score for _, score in reads)
    return out
