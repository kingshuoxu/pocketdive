"""Look for a second copy of a lossless OCR label, without recognizing its text."""
from locator import boxes_overlap, in_region


def has_visual_twin(frame, box, point, region=None, longer_labels=()):
    """Use binary glyph-shape correlation as a veto, never as a locator."""
    x,y,w,h = box
    x,y = max(0,x-2),max(0,y-2)
    w,h = min(frame.width-x,w+4),min(frame.height-y,h+4)
    if not (8 <= w <= 260 and 7 <= h <= 110):
        return False
    stride = frame.width
    samples = []
    for ch in range(3):
        plane = frame.rgb[ch::3]
        crop = [plane[(y+dy)*stride+x:(y+dy)*stride+x+w] for dy in range(h)]
        ordered = sorted(b"".join(crop))
        lo, hi = ordered[len(ordered)//20], ordered[len(ordered)*19//20]
        samples.append((hi-lo,lo,hi,plane))
    contrast,lo,hi,plane = max(samples,key=lambda s:s[0])
    if contrast < 42:
        return False
    threshold = (lo+hi)//2
    mask = plane.translate(bytes(0 if i < threshold else 1 for i in range(256)))
    original = [mask[(y+dy)*stride+x:(y+dy)*stride+x+w] for dy in range(h)]
    ones = sum(row.count(1) for row in original)
    window = min(24,w)
    anchors = []
    for dy,row in enumerate(original):
        for dx in range(0,w-window+1,max(1,window//3)):
            segment = row[dx:dx+window]
            transitions = sum(l!=r for l,r in zip(segment,segment[1:]))
            if transitions >= 2:
                anchors.append((transitions,min(segment.count(1),segment.count(0)),dy,dx,segment))
    anchors.sort(reverse=True)
    if not anchors:
        return False
    # Favor detailed anchors on distinct glyph rows; an exact substring is only
    # a cheap candidate generator. The complete mask must then agree.
    picked = []
    for anchor in anchors:
        if all(abs(anchor[2]-other[2]) >= max(1,h//5) for other in picked):
            picked.append(anchor)
            if len(picked) == 4:
                break
    candidates = set()
    for _,_,dy,dx,segment in picked:
        cursor = 0
        for _ in range(4096):
            found = mask.find(segment,cursor)
            if found < 0:
                break
            cursor = found+1
            cy,cx = divmod(found,stride)
            cy,cx = cy-dy,cx-dx
            if cx < 0 or cy < 0 or cx+w > stride or cy+h > frame.height:
                continue
            if abs(cx-x) < w*.85 and abs(cy-y) < h*.85:
                continue
            if in_region(*point(cx+w/2,cy+h/2),region):
                candidates.add((cx,cy))
    target_ink = min(ones,w*h-ones)
    if target_ink < 25:
        return False
    maximum_delta = int(target_ink*.14)
    band = max(6,h//2)
    ink_bit = int(ones < w*h/2)
    band_limits = [max(4, round(.23*sum(row[i:i+band].count(ink_bit) for row in original)))
                   for i in range(0,w,band)]
    for cx,cy in candidates:
        # A visual substring inside an independently read longer label is
        # not a second standalone control.
        if any(b[2] >= w + .35*h and boxes_overlap((cx,cy,w,h),b) >= .72*w*h for b in longer_labels):
            continue
        disagreements = 0
        bands = [0] * len(band_limits)
        matches = True
        for dy,row in enumerate(original):
            other = mask[(cy+dy)*stride+cx:(cy+dy)*stride+cx+w]
            if other != row:
                for i,(a,b) in enumerate(zip(other,row)):
                    if a != b:
                        disagreements += 1
                        bands[i//band] += 1
                if disagreements > maximum_delta or any(a > b for a,b in zip(bands,band_limits)):
                    matches = False
                    break
        if matches:
            # Similar glyphs in a different control are grounds to stop.
            return True
    return False
