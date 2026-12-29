"""Render synthetic calibration examples with a disposable, separate app binary."""
import base64
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time

from evals.mobile_v2.ios_runner import catalog, load_cases, DATA, BUNDLE


def scenes():
    for c, app in load_cases(DATA):
        if c["id"] not in ("V202", "V211", "V215", "V216", "V210"):
            continue
        menu = app["menu"]
        route = c["route"].copy()
        if c["kind"] == "recover":
            a, b = list(menu)[:2]
            route = [a, "Back" if app["lang"] == "eng" else "返回", b]
            menu = menu[b]
        else:
            for k in route:
                menu = menu[k]
        route.extend(c["want"][k] for k in menu["fields"])
        for step in range(len(route)+1):
            if c["id"] in ("V215","V216") and step < len(route):
                continue
            yield dict(key=f'{c["id"]}-{step}', menu=json.loads(base64.b64decode(catalog(app,c["kind"]))), labels=route[:step])


def sim(*args):
    return subprocess.check_output(["xcrun","simctl",*args],timeout=240,text=True).strip()


def export(device, fixture):
    from evals.mobile_v2.ios_runner import simulator_check
    simulator_check(device, fixture)
    sim("install",device,str(fixture))
    trial = secrets.token_hex(16)
    sample = list(scenes())
    seed = base64.b64encode(json.dumps(sample[0]["menu"]).encode()).decode()
    sim("launch",device,BUNDLE,"--trial",trial,"--catalog",seed)
    root = Path(sim("get_app_container",device,BUNDLE,"data"))/"Documents"/trial
    import os
    for scene in sample:
        key = scene["key"]
        for _ in range(90):
            if (root/key).is_file():
                break
            time.sleep(0.5)
        else:
            raise TimeoutError("synthetic renderer did not finish")
        name = key+".png"
        path = Path(os.environ["RUNNER_TEMP"])/name
        sim("io",device,"screenshot","--type=png",str(path))
        (root/(key+".done")).touch()
        payload = base64.b64encode(path.read_bytes()).decode()
        for offset in range(0,len(payload),6000):
            print("pd-pixel",name,offset,payload[offset:offset+6000])


if __name__ == "__main__":
    if len(sys.argv)==1:
        print(json.dumps(list(scenes()),ensure_ascii=False))
    else:
        export(sys.argv[1],Path(sys.argv[2]))
