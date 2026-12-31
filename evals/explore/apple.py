"""One private Appium server and one freshly created, unprovisioned iPhone SE."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from evals.mobile_v2.ios_runner import session_check
from tools.ios_acceptance import SERVER, request
from tools.long_task_acceptance import configure_ios_wda, prebuild_wda, wda_project
from pocket_dive import IOSTestDevice
from pocketdive_routes.explore import check
from .screen import BUNDLE,ios_nodes


class Apple(IOSTestDevice):
    def restart(self):
        self.assert_foreground()
        for verb in ('terminateApp','launchApp'):
            self.request('/execute/sync',{'script':'mobile: '+verb,'args':[{'bundleId':self.bundle}]},timeout=60)
        time.sleep(5)
        self.assert_foreground()

    def native(self):
        self.assert_foreground()
        tree=self.request('/source',timeout=35,cap=6_000_000)
        self.assert_foreground()
        return ios_nodes(tree,750,1334)


@contextmanager
def session():
    sid=None
    udid=os.environ['PD_NAV_SIM']
    entries=json.loads(subprocess.check_output(['xcrun','simctl','list','devices','booted','-j'],timeout=90))['devices']
    check(re.fullmatch('[A-Fa-f0-9-]{36}',udid) and
          any(d['udid']==udid and d['state']=='Booted' and re.fullmatch('PDExplore-[A-Fa-f0-9-]{36}',d['name'])
              for k,ds in entries.items() if 'iOS-18-5' in k for d in ds),'not the new simulator')
    with tempfile.TemporaryDirectory(prefix='nav-wda-') as directory:
        derived=Path(directory)
        prebuild_wda(udid,wda_project(os.environ['APPIUM_HOME']),derived)
        runner=derived/'Build/Products/Debug-iphonesimulator/WebDriverAgentRunner-Runner.app'
        caps={'platformName':'iOS','appium:automationName':'XCUITest','appium:udid':udid,
              'appium:bundleId':BUNDLE['ios'],'appium:isHeadless':True,'appium:noReset':True,
              'appium:autoLaunch':False,'appium:forceAppLaunch':False,'appium:skipLogCapture':True,
              'appium:showXcodeLog':True,'appium:mjpegServerPort':9100,'appium:wdaLaunchTimeout':360000,
              'appium:newCommandTimeout':900,'appium:usePreinstalledWDA':True,
              'appium:prebuiltWDAPath':str(runner),'appium:useNewWDA':True}
        response=request('/session',{'capabilities':{'alwaysMatch':caps}},timeout=540)
        sid=response['sessionId']
        check(re.fullmatch('[a-zA-Z0-9_-]{1,100}',sid),'unknown session')
        try:
            session_check(sid,udid)
            configure_ios_wda(sid)
            phone=Apple(SERVER,sid,BUNDLE['ios'])
            def launch():
                phone.request('/execute/sync',{'script':'mobile: launchApp','args':[{'bundleId':BUNDLE['ios']}]},timeout=60)
                time.sleep(12)
                phone.assert_foreground()
            launch()
            yield phone
        finally:
            request('/session/'+sid,method='DELETE',timeout=60)
