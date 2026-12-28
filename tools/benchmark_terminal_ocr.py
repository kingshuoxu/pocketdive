"""Offline paired benchmark of terminal recognition only, not device E2E."""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from autonomous import (candidates, recognize_with_words, state_readback_candidates,
                        state_readback_from_words)
from pocket_dive import decode_png

SCREENS=(
    ("SUMMARY","Paper = A4","Color = Slate","Orientation = Portrait","Duplex = On","Language = English"),
    ("SUMMARY","Profile = Guest","Notifications = Off","Refresh = Manual","Network = WiFi","Theme = Dark"),
    ("SUMMARY","Format = Journal","Accent = Coral","Columns = Two","Display = Large","Language = English"),
)


def make_frame(lines, background, font):
    draw=",".join(f"drawtext=fontfile='{font}':text='{label}':fontsize=60:fontcolor=black:x=100:y={200+i*275}"
                  for i,label in enumerate(lines))
    return decode_png(subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
        f"color={background}:size=1170x2532,"+draw,"-frames:v","1","-threads","1","-c:v","png","-f","image2pipe","-"],timeout=20))


def legacy(frames):
    return [(candidates(f,"eng"),state_readback_candidates(f,"eng")) for f in frames]


def optimized(frames):
    rows=[]
    for f in frames:
        labels,words=recognize_with_words(f,"eng")
        rows.append((labels,state_readback_from_words(f,words)))
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--font",default="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    args=p.parse_args()
    if not Path(args.font).is_file() or any(c in args.font for c in "'\\:[],;"):
        p.error("supply a local font file without ffmpeg filter syntax")
    samples={"legacy":[],"optimized":[]}
    for screen in SCREENS:
        frames=tuple(make_frame(screen,color,args.font) for color in ("white","0xfafafa"))
        for order in ((legacy,optimized),(optimized,legacy)):
            outputs=[]
            for fn in order:
                start=time.monotonic()
                outputs.append(fn(frames))
                samples[fn.__name__].append(time.monotonic()-start)
            if outputs[0]!=outputs[1]:
                raise RuntimeError("paired parser output mismatch")
    old,new=(statistics.median(samples[k]) for k in ("legacy","optimized"))
    print(json.dumps({"paired_samples":len(samples["legacy"]),"size":[1170,2532],
                      "recognitions_per_pair":{"legacy":4,"optimized":2},"exact_output_equality":True,
                      "seconds":{k:[round(v,3) for v in values] for k,values in samples.items()},
                      "median_seconds":{"legacy":round(old,3),"optimized":round(new,3)},
                      "reduction_percent":round(100*(1-new/old),1)}))


if __name__=="__main__":
    main()
