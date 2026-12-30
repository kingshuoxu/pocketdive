#!/usr/bin/env bash
# Render static diagnostic controls on a fresh simulator. Never used for acceptance.
set -euo pipefail
mkdir samples
app="$RUNNER_TEMP/PocketDiveFixture.app"
mkdir "$app"
cp tests/ios/Info.plist "$app/"
xcrun --sdk iphonesimulator swiftc -parse-as-library \
  -target "$(uname -m)-apple-ios17.0-simulator" \
  -sdk "$(xcrun --sdk iphonesimulator --show-sdk-path)" \
  evals/mobile_v2/ios/MenuFixture.swift -o "$app/PocketDiveFixture"
codesign --force --sign - "$app"
id=$(xcrun simctl create "Diagnostic-$(uuidgen)" com.apple.CoreSimulator.SimDeviceType.iPhone-SE-3rd-generation com.apple.CoreSimulator.SimRuntime.iOS-18-5)
trap 'xcrun simctl shutdown "$id" || true; xcrun simctl delete "$id"' EXIT
xcrun simctl bootstatus "$id" -b
xcrun simctl install "$id" "$app"
python3 - "$id" <<'PY'
from pathlib import Path
import base64
import json
import subprocess
import sys
import time
import uuid

bundle = 'com.example.pocketdive.iosfixture'
def sim(op, *args):
    return subprocess.check_output(['xcrun','simctl',op,sys.argv[1],*args],text=True).strip()

for key, header, labels in [
    ('a','乐器卡',{'面板':'云杉','琴弦':'尼龙'}),
    ('b','茶席',{'茶具':'白瓷','茶叶':'龙井'}),
    ('c','样衣卡',{'布料':'棉布','花纹':'条纹'}),
    ('d','花纹',['方格','圆点','条纹']),
    ('e','布料',['丝绸','棉布','羊毛']),
    ('f','记录',{'日期':'明天','标题':'会议'}),
    ('g','记录',{'日期':'昨天','标题':'会谈'}),
]:
    trial = uuid.uuid4().hex
    if isinstance(labels,dict):
        directory = Path(sim('get_app_container',bundle,'data'))/'Documents'/trial
        directory.mkdir(parents=True)
        (directory/'journal.json').write_text('{}')
        (directory/'panel.json').write_text(json.dumps(dict(trial=trial,summary=header,touches=0,fields=labels)))
        args = ['--reopen']
    else:
        root = dict(name='目录',children=[],fields=[dict(name=header,options=labels)])
        catalog = dict(root=root,summary='结束',fault='',chinese=True,mirror=False)
        args = ['--catalog',base64.b64encode(json.dumps(catalog).encode()).decode()]
    sim('launch',bundle,'--trial',trial,*args)
    sentinel = Path(sim('get_app_container',bundle,'data'))/'Documents'/trial/(
        'reopened.json' if isinstance(labels,dict) else 'journal.json')
    for _ in range(60):
        if sentinel.is_file(): break
        time.sleep(1)
    else:
        raise RuntimeError('sample did not finish loading')
    time.sleep(4)
    png=Path("samples")/(key+".png")
    for _ in range(10):
        sim('io','screenshot',str(png))
        # A launch transition on this simulator may briefly give a solid frame.
        if png.stat().st_size > 26000: break
        time.sleep(3)
    else: raise RuntimeError("empty synthetic render")

    sim('terminate',bundle)
PY
