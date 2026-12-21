"""Live acceptance on the disposable PocketDive iOS Simulator fixture only."""
import argparse
import io
import statistics
import threading
from collections import deque
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError
import urllib.request
import xml.etree.ElementTree as ET

SERVER = "http://127.0.0.1:4723"
BUNDLE = "com.example.pocketdive.iosfixture"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pocket_dive import frame_from, ocr, norm
from locator import label_hits
from tools.review_pty import run_review


def request(route, body=None, method=None, timeout=12):
    req = urllib.request.Request(SERVER + route,
                                 json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type":"application/json"},method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.load(response)["value"]
    except HTTPError as error:
        try:
            message = json.loads(error.read(8192)).get("value", {}).get("message", "")
        except (ValueError, AttributeError):
            message = ""
        raise RuntimeError(f"Appium reported HTTP {error.code}: {message[:700]}") from error


def jpeg_parts(response):
    """Read only length-delimited JPEG parts from the dedicated test endpoint."""
    if response.status != 200 or response.headers.get_content_type() != "multipart/x-mixed-replace":
        raise RuntimeError("WDA did not return an MJPEG multipart stream")
    boundary = response.headers.get_param("boundary")
    if not boundary or len(boundary) > 100:
        raise RuntimeError("missing or invalid MJPEG boundary")
    wire = boundary.encode("ascii")
    # WDA includes the delimiter prefix in its boundary parameter.
    markers = {b"--" + wire, wire} if wire.startswith(b"--") else {b"--" + wire}
    while True:
        # WDA 11.4.1 writes CRLF CRLF after each JPEG; standard senders
        # only need one separator. EOF is not a separator.
        for _ in range(3):
            raw = response.readline(256)
            if not raw:
                raise RuntimeError("MJPEG connection ended before the next frame")
            if raw not in {b"\r\n", b"\n"}:
                break
        line = raw.strip()
        if line not in markers:
            raise RuntimeError(f"MJPEG sent an unexpected boundary: {line[:120]!r}")
        headers = {}
        for _ in range(12):
            line = response.readline(1024)
            if line in {b"\r\n", b"\n"}:
                break
            key, _, value = line.strip().partition(b":")
            headers[key.lower()] = value.strip()
        else:
            raise RuntimeError("MJPEG part headers exceeded limit")
        length = int(headers.get(b"content-length", b"0"))
        if headers.get(b"content-type", b"").lower() != b"image/jpeg" or not 0 < length <= 8_000_000:
            raise RuntimeError("invalid JPEG headers")
        data = response.read(length)
        if len(data) != length or not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
            raise RuntimeError("truncated or invalid JPEG")
        yield data


class Probe:
    def __init__(self):
        self.connection = HTTPConnection("127.0.0.1", 9100, timeout=8)
        self.lock = threading.Condition()
        self.times = []
        self.frames = deque(maxlen=20)
        self.error = None
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        try:
            self.connection.request("GET", "/")
            with self.connection.getresponse() as response:
                for jpeg in jpeg_parts(response):
                    with self.lock:
                        now = time.monotonic()
                        self.times.append(now)
                        self.frames.append((len(self.times), now, jpeg))
                        self.lock.notify_all()
                    if self.stopped.is_set():
                        return
        except Exception as exc:
            with self.lock:
                self.error = exc
                self.lock.notify_all()
        finally:
            self.connection.close()

    def get(self, since=0, timeout=10):
        with self.lock:
            self.lock.wait_for(lambda: self.error or len(self.times) > since, timeout)
            if self.error:
                raise RuntimeError("continuous MJPEG connection failed") from self.error
            if len(self.times) <= since:
                raise RuntimeError("no fresh MJPEG frame")
            return self.frames[-1]

    def expect(self, label, since=0):
        deadline = time.monotonic() + 12
        while (remaining := deadline - time.monotonic()) > 0:
            since, at, jpeg = self.get(since, remaining)
            ppm = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "mjpeg", "-i",
                "pipe:0", "-frames:v", "1", "-f", "image2pipe", "-vcodec", "ppm", "pipe:1"],
                input=jpeg, capture_output=True, timeout=6, check=True).stdout
            frame = frame_from(io.BytesIO(ppm))
            if len(label_hits(label, ocr(frame, "eng"), lambda x,y: (norm(x,frame.width), norm(y,frame.height)))) == 1:
                return since, at, (frame.width, frame.height)
        raise RuntimeError("new label not found on continuous MJPEG: " + label)

    def summary(self):
        with self.lock:
            times = list(self.times)
            error = self.error
        if error or len(times) < 20 or times[-1] - times[0] < 5:
            raise RuntimeError("stream did not remain connected for the route") from error
        gaps = [b-a for a,b in zip(times, times[1:])]
        return {"frames":len(times), "seconds":round(times[-1]-times[0],2),
                "fps":round(len(gaps)/(times[-1]-times[0]),2),
                "median_gap_ms":round(1000*statistics.median(gaps)),
                "max_gap_ms":round(1000*max(gaps)), "connections":1}


def receipt(base, label, touches):
    tree = ET.fromstring(request(base+"/source", timeout=20))
    def labels(identifier):
        return [n.attrib.get("label") for n in tree.iter() if n.attrib.get("name")==identifier]
    if labels("pocketdive-receipt") != [f"TOUCHES {touches} WRONG 0"] or labels("pocketdive-screen") != [label]:
        raise RuntimeError(f"independent XCTest receipt disagrees: {labels('pocketdive-screen')}, {labels('pocketdive-receipt')}")


def exercise(base, sid, stream):
    seq, _, size = stream.expect("DASHBOARD")
    print(json.dumps({"initial_mjpeg_frame":seq,"source_dimensions":size}),flush=True)
    # Known test route only. Every interaction still uses the product CLI and a
    # lossless screenshot guard, never XCTest element coordinates or stream JPEGs.
    def cli(target, expected, *extra):
        status, out = run_review([sys.executable,str(ROOT/"pocket_dive.py"),
            "--ios-session",sid,"--ios-appium",SERVER,"--package",BUNDLE,"--steps","1",
            "--target-text",target,"--apply","--expect-text",expected,*extra],timeout=70)
        print(out,flush=True)
        if status:
            raise RuntimeError("visual CLI returned nonzero")
        return out
    def step(target, expected, count, *extra):
        baseline = stream.get()[0]
        started = time.monotonic()
        if '"verified": true' not in cli(target, expected, *extra):
            raise RuntimeError("PNG CLI did not verify its gesture")
        changed, captured, dimensions = stream.expect(expected, baseline)
        if dimensions != size:
            raise RuntimeError("MJPEG dimensions changed during portrait route")
        receipt(base, expected, count)
        print(json.dumps({"screen":expected,"expected_touch_count":count,"mjpeg_frame":changed,
            "elapsed_to_observed_frame_s":round(captured-started,2)}),flush=True)
    step("ENABLE","WORKSPACES",1)
    for target, reason in [("SELECT","target is ambiguous"),("NOT PRESENT","target missing or ambiguous")]:
        out = cli(target,"REVIEW")
        if reason not in out and not (target == "SELECT" and "independent duplicate check" in out):
            raise RuntimeError("negative case did not safely abstain: "+target)
        receipt(base,"WORKSPACES",1)
        print(json.dumps({"abstained":target,"touch_count_unchanged":1}),flush=True)
    step("SELECT","REVIEW",2,"--target-region","top-right")
    step("APPROVE","COMPLETED",3)
    print(json.dumps({"ios_simulator":True,"scripted_steps_verified":3,"abstentions":2,
        "wrong_taps":0,"mjpeg":stream.summary()}),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--simulator",required=True)
    p.add_argument("--fixture",required=True,type=Path)
    args=p.parse_args()
    devices=json.loads(subprocess.check_output(["xcrun","simctl","list","devices","booted","-j"]))
    if not any(d["udid"]==args.simulator and d["state"]=="Booted"
               for values in devices["devices"].values() for d in values):
        raise RuntimeError("Expected a dedicated booted simulator")
    print("Simulator ready; installing the disposable fixture",flush=True)
    subprocess.run(["xcrun","simctl","install",args.simulator,str(args.fixture.resolve())],check=True,timeout=90)
    print("Fixture installed; launching it before Appium starts a session",flush=True)
    subprocess.run(["xcrun","simctl","launch",args.simulator,BUNDLE],check=True,timeout=45)
    print("Fixture launched; creating a headless XCUITest session without reset",flush=True)
    response=request("/session",{"capabilities":{"alwaysMatch":{
        "platformName":"iOS","appium:automationName":"XCUITest","appium:udid":args.simulator,
        "appium:bundleId":BUNDLE,"appium:isHeadless":True,"appium:noReset":True,
        "appium:forceAppLaunch":False,"appium:skipLogCapture":True,
        "appium:mjpegServerPort":9100,"appium:showXcodeLog":True,"appium:wdaStartupRetries":1,
        "appium:wdaLaunchTimeout":150000,"appium:newCommandTimeout":120}}},timeout=250)
    sid=response["sessionId"]
    base="/session/"+sid
    try:
        print("XCUITest and WebDriverAgent session ready",flush=True)
        request(base+"/appium/settings",{"settings":{"screenshotQuality":0,"mjpegServerFramerate":8,
            "mjpegServerScreenshotQuality":70}})
        active=request(base+"/execute/sync",{"script":"mobile: activeAppInfo","args":[]})
        if not isinstance(active,dict) or active.get("bundleId")!=BUNDLE:
            raise RuntimeError("Test fixture is not foreground")
        print("Fixture ready; opening direct WDA MJPEG connection",flush=True)
        stream = Probe()
        try:
            exercise(base, sid, stream)
        finally:
            stream.stopped.set()
            stream.thread.join(timeout=9)
    finally:
        request(base,method="DELETE")


if __name__=="__main__":
    main()
