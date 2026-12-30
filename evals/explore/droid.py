"""Disposable API 28 emulator with package-bound read-only navigation."""
import hashlib
import re
import subprocess
import time

from pocket_dive import Android, decode_png
from pocketdive_routes.explore import check
from evals.observed.live import APK
from .calibrate import snapshot
from xml.etree import ElementTree
from .screen import BUNDLE


class Droid(Android):
    def restart(self):
        self.assert_foreground()
        check(self.package==BUNDLE['android'] and self.shell('getprop','ro.kernel.qemu').strip()=='1',
              'only disposable Settings can restart')
        self.shell('am','start','-W','-S','-n',self.package+'/.Settings',timeout=25)
        time.sleep(4)
        self.assert_foreground()

    def assert_foreground(self):
        if self.package!=BUNDLE['clock']:
            return super().assert_foreground()
        full=self.shell('dumpsys','window','windows')
        focuses=re.findall(r'mCurrentFocus=Window\{([^{}\n]+)\}',full)
        check(len(focuses)==1,'no focused window')
        name=focuses[0]
        if re.fullmatch(r'[a-f0-9]+ u0 org\.fossify\.clock/[\w.]+',name):return False
        check(re.fullmatch(r'[a-f0-9]+ u0 PopupWindow:[a-f0-9]+',name),'foreign window')
        sections=re.split(r'(?m)^ *Window #\d+ Window\{',full)
        matches=[v for v in sections[1:] if v.startswith(name+'}:')]
        check(len(matches)==1,'popup identity')
        owner=re.findall(r'mOwnerUid=(\d+)[^\n]+? package=([^ \n]+)',matches[0])
        check(owner==[(self.uid,self.package)],'foreign popup owner')
        top=self.shell('dumpsys','activity','activities')
        resumed=re.findall(r'mResumedActivity: ActivityRecord\{[^{}\n]+? u0 (\S+)',top)
        check(resumed==['org.fossify.clock/.activities.MainActivity'],'foreign activity')
        return True

    def native(self):
        popup=bool(self.assert_foreground())
        # Android's Settings lists are static. Use a fresh native dump rather
        # than depending on the clock observer's short-lived instrumentation.
        if not popup and self.package!=BUNDLE['android']:return snapshot(self)
        # The system popup may use framework classes. Only its current visible
        # tree, from the UID-verified focused window, can supply clickable rows.
        path='/sdcard/pd-explore-screen.xml'
        for attempt in range(3):
            check(bool(self.assert_foreground())==popup,'unexpected window')
            self.shell('rm','-f',path)
            answer=self.shell('uiautomator','dump',path,timeout=25)
            if 'dumped to:' in answer:break
            if not popup:
                print('Idle dump unavailable, checking live visible nodes',answer.strip()[:90],flush=True)
                # Animated help pages may never become idle. A fresh snapshot
                # is still subject to package, role, OCR and pixel checks.
                return snapshot(self)
            time.sleep(.5)
        else:raise RuntimeError('native hierarchy unavailable')
        raw=self.shell('cat',path)
        check(bool(self.assert_foreground())==popup,'window lost focus')
        tree=ElementTree.fromstring(raw)
        rows=[]
        def visit(node,parent):
            a=node.attrib
            check((a['package']==self.package or popup and a['package']=='android')
                  and a['password']=='false','untrusted menu')
            i=len(rows)
            rows.append(dict(role=a['class'],text=a['text'],desc=a['content-desc'],id=a['resource-id'],
                rect=list(map(int,re.findall('-?[0-9]+',a['bounds']))),parent=parent,
                click=a['clickable']=='true',enabled=a['enabled']=='true',scroll=a['scrollable']=='true',
                check=a['checkable']=='true',checked=a['checked']=='true',focused=a['focused']=='true',
                editable=a['class'].endswith('EditText')))
            for child in node:visit(child,i)
        for child in tree:visit(child,-1)
        check(0<len(rows)<(100 if popup else 400),'unexpected window tree')
        if popup:return dict(package=self.package,nodes=rows,popup=True,owner=self.uid)
        return dict(package=self.package,nodes=rows)

    def timed_screenshot(self):
        self.assert_foreground()
        start=time.monotonic()
        data=subprocess.check_output(self.prefix+['exec-out','screencap','-p'],timeout=10)
        f=decode_png(data,in_process=True)
        self.assert_foreground()
        return start,f


def launch(app):
    check(app in ('clock','android'),'invalid application')
    phone=Droid('emulator-5554',BUNDLE[app])
    check(phone.shell('getprop','ro.kernel.qemu').strip()=='1' and
          phone.shell('getprop','ro.build.version.sdk').strip()=='28' and
          phone.dimensions()==(480,800),'unknown emulator')
    if app=='clock':
        packages=phone.shell('pm','list','packages','-U',phone.package).strip()
        uid=re.fullmatch(r'package:org\.fossify\.clock uid:(\d+)',packages)
        check(uid is not None,'package owner not found')
        phone.uid=uid[1]
        path=phone.shell('pm','path',phone.package).strip()
        check(re.fullmatch(r'package:/data/app/org\.fossify\.clock-[\w=-]+/base.apk',path),'unknown installation')
        data=subprocess.check_output(phone.prefix+['exec-out','cat',path.split(':',1)[1]],timeout=20)
        check(hashlib.sha256(data).hexdigest()==APK,'modified clock')
    component=phone.package+('/.Settings' if app=='android' else '/.activities.SplashActivity')
    phone.shell('am','start','-W','-n',component,timeout=25)
    time.sleep(4)
    phone.assert_foreground()
    return phone
