import time
import unittest
from unittest.mock import patch
from pocketdive_routes.explore import Explorer,Move,Stop,View
from evals.explore.run import proposal,tasks
from evals.explore.screen import read
from pocket_dive import Frame


class ExploreTest(unittest.TestCase):
    def setUp(self):
        self.p=Explorer('locate radio','radio',lambda *args:'system',deadline=time.monotonic()+4)
        self.a=View(('display',),True,False,'top')
        self.b=View(('system',),True,False,'bottom')
        self.c=View((),False,True,'empty')

    def test_scroll_then_visible_open_then_back(self):
        m=self.p.decide((),self.a)
        self.assertEqual(m.kind,'down')
        self.p.record((),self.a,m,self.b)
        m=self.p.decide((),self.b)
        self.assertEqual(m,Move('open','system','visible parent predicted independently'))
        path=self.p.record((),self.b,m,self.c)
        back=self.p.decide(path,self.c)
        self.assertEqual(back.kind,'back')
        self.assertEqual(self.p.record(path,self.c,back,self.b),())
        self.assertNotEqual(self.p.decide((),self.b).value,'system')

    def test_no_progress_blocks_scroll(self):
        m=self.p.decide((),self.a)
        self.p.record((),self.a,m,self.a)
        self.assertNotEqual(self.p.decide((),self.a).kind,'down')

    def test_duplicate_hard_stop(self):
        with self.assertRaises(Stop):
            self.p.decide((),View(('system','system'),True,False,'dup'))

    def test_no_replay_and_expiry(self):
        with self.assertRaises(Stop):
            self.p.record((),self.a,Move('open','display','test'),self.a)
        self.p.deadline=0
        with self.assertRaises(Stop):
            self.p.decide((),self.a)

    def test_no_clock_menu_knows_hidden_goals(self):
        self.assertEqual([len(x) for x in tasks().values()],[5,2,5])
        view=View(('more options',),False,False,'start')
        self.assertEqual(self.p.decide((),view).value,'more options')

    def test_never_tap_a_toggle_row(self):
        frame=Frame(480,800,b'')
        def n(text,click,check,parent):
            return dict(role='android.widget.TextView',id='',parent=parent,rect=[20,100,400,130],
                        text=text,desc='',enabled=True,click=click,check=check,scroll=False)
        nodes=[n('',True,False,-1),n('System',False,False,0),n('',False,True,0)]
        native=dict(package='com.android.settings',nodes=nodes)
        with patch('evals.explore.screen.recognize',return_value={'raw':'System'}):
            screen=read(frame,native,'android','radio')
            self.assertFalse(screen.options)
            with self.assertRaises(Stop):
                proposal(screen,Move('open','system','arbitrary'),'android',())
            nodes.pop()
            valid=read(frame,native,'android','radio')
            self.assertIn('system',valid.options)
            with self.assertRaises(Stop):
                proposal(valid,Move('back','','test'),'android',())
            with self.assertRaises(Stop):
                proposal(valid,Move('open','erase','test'),'android',())

    def test_missing_child_is_never_filled_in(self):
        self.p.hint=lambda *args:'erase data'
        m=self.p.decide((),self.a)
        self.assertNotEqual(m.value,'erase data')
        with self.assertRaises(Stop):
            self.p.record((),self.a,Move('open','erase data','test'),self.c)

class SearchGuardTest(unittest.TestCase):
    def test_query_scope(self):
        from evals.explore.challenge import query_for
        self.assertEqual('font',query_for('Font size'))
        for other in ('Font size;','Font size\n','Font size EXTRA','wireless',''):
            with self.assertRaises(Stop):query_for(other)

    def test_field_scope(self):
        from evals.explore.challenge import field,INDEX
        n=dict(role='android.widget.EditText',focused=True,enabled=True,rect=[48,30,300,70],
               id=INDEX+':id/search_src_text',text='Search settings',check=False)
        self.assertEqual(n['rect'],field([n],INDEX))
        for invalid in [[],[n,n],[dict(n,focused=False)],[dict(n,id='unrelated:id/search')],
                        [dict(n,enabled=False)],[dict(n,text='something entered')],[dict(n,check=True)]]:
            with self.assertRaises(Stop):field(invalid,INDEX)

    def test_popup_owner_scope(self):
        from evals.explore.droid import Droid
        from evals.explore.screen import BUNDLE
        d=Droid('emulator-5554',BUNDLE['clock'])
        d.uid='10001'
        focus='Window #3 Window{aaa u0 PopupWindow:c12}:\n  mOwnerUid=10001 mShowToOwnerOnly=true package=org.fossify.clock appop=NONE\n  mCurrentFocus=Window{aaa u0 PopupWindow:c12}'
        state='mResumedActivity: ActivityRecord{ab u0 org.fossify.clock/.activities.MainActivity t7}'
        with patch.object(d,'shell',side_effect=[focus,state]):
            self.assertTrue(d.assert_foreground())
        for a,b in [(focus.replace('10001','10002'),state),(focus.replace('clock','unknown'),state),
                    (focus,state.replace('clock','unknown'))]:
            with patch.object(d,'shell',side_effect=[a,b]),self.assertRaises(Stop):
                d.assert_foreground()

class PopupTests(unittest.TestCase):
    def test_popup_is_not_a_destination(self):
        rows=[]
        def node(text,role,resource,parent,y):
            rows.append(dict(text=text,desc='',role='android.widget.'+role,
                             id='org.fossify.clock:id/'+resource if resource else '',
                             parent=parent,enabled=True,rect=[296,y,460,y+22],
                             click=False,check=False,scroll=False))
        node('','ListView','',-1,42)
        for y,text in ((54,'Settings'),(102,'About')):
            node('','LinearLayout','content',0,y)
            node(text,'TextView','title',len(rows)-1,y)
        f=Frame(480,800,b'')
        n=dict(package='org.fossify.clock',nodes=rows,popup=True,owner='10067')
        with patch('evals.explore.screen.recognize',return_value={'raw':'abc'}):
            result=read(f,n,'clock','Settings',True)
            self.assertFalse(result.goal)
            self.assertEqual(set(result.options),{'settings','about'})
            rows[-1]['id']='foreign:id/title'
            with self.assertRaises(Stop):read(f,n,'clock','Settings',True)
            rows[-1]['text']='Reset'
            with self.assertRaises(Stop):read(f,n,'clock','Settings',True)

class ReplanTests(unittest.TestCase):
    def test_consumed_wrong_hint_discarded_without_opening_unrelated_leaf(self):
        hints=iter(('display','system'))
        p=Explorer('time','format',lambda *args:next(hints),deadline=time.monotonic()+5,
                   terminal_only=('preview',))
        root=View(('display',),True,False,'root')
        other=View(('preview',),False,True,'other')
        detail=View(('system',),True,False,'scrolled')
        path=p.record((),root,p.decide((),root),other)
        back=p.decide(path,other)
        self.assertEqual(back,Move('back','','dead end'))
        path=p.record(path,other,back,root)
        scroll=p.decide(path,root)
        self.assertEqual(scroll.kind,'down')
        p.record(path,root,scroll,detail)
        self.assertEqual(p.decide(path,detail).value,'system')

class DumpChecks(unittest.TestCase):
    def test_dump_must_belong_to_current_activity(self):
        from evals.explore.droid import Droid
        d=Droid('emulator-5554','com.android.settings')
        xml=('<hierarchy><node package="com.android.settings" class="android.widget.TextView" '
             'password="false" text="Test" resource-id="" content-desc="" bounds="[20,10][60,35]" '
             'clickable="false" enabled="true" scrollable="false" checkable="false" checked="false" '
             'focused="false"/></hierarchy>')
        with patch.object(d,'assert_foreground',return_value=False):
            with patch.object(d,'shell',side_effect=['','dumped to:',xml]):
                self.assertEqual(d.native()['nodes'][0]['text'],'Test')
            for bad in (xml.replace('com.android.settings','com.example.other'),xml.replace('password="false"','password="true"')):
                with patch.object(d,'shell',side_effect=['','dumped to:',bad]),self.assertRaises(Stop):
                    d.native()

class ReadOnlyTests(unittest.TestCase):
    def test_disabled_text_is_visible_but_never_clickable(self):
        n=dict(role='android.widget.TextView',id='android:id/title',parent=-1,rect=[20,100,180,132],
               text='Display',desc='',enabled=False,click=True,check=False,scroll=False)
        with patch('evals.explore.screen.recognize',return_value={'raw':'Display'}):
            result=read(Frame(480,800,b''),dict(package='com.android.settings',nodes=[n]),'android','Display')
            self.assertFalse(result.options)
            self.assertFalse(result.goal['enabled'])
            with self.assertRaises(Stop):
                proposal(result,Move('open','display','test'),'android',())

class RecoveryTests(unittest.TestCase):
    def test_redirect_uses_only_observed_unvisited_sibling(self):
        hints=iter(('wrong','other'))
        p=Explorer('find','item',lambda *args:next(hints),deadline=time.monotonic()+5)
        root=View(('wrong','other'),True,False,'root')
        branch=View(('one','two'),True,True,'branch')
        path=p.record((),root,p.decide((),root),branch)
        back=p.decide(path,branch)
        self.assertEqual(back.kind,'back')
        path=p.record(path,branch,back,root)
        self.assertEqual(p.decide(path,root).value,'other')
        self.assertNotEqual(p.decide(path,View(('wrong',),True,False,'moved')).kind,'open')

    def test_unknown_delivery_stops_other_trials(self):
        import io,json
        from unittest.mock import Mock
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from evals.explore.run import run_app
        app=Mock()
        buf=io.StringIO()
        with TemporaryDirectory() as tmp,patch('evals.explore.run.ROOT',Path(tmp)), \
                patch('evals.explore.run.trial',side_effect=TimeoutError('uncertain')) as run:
            self.assertFalse(run_app(app,'ios',buf))
            self.assertEqual(run.call_count,1)
            app.restart.assert_not_called()
        self.assertEqual(len(buf.getvalue().splitlines()),5)
        self.assertFalse(any(json.loads(line)['success'] for line in buf.getvalue().splitlines()))

class DiscoveryTests(unittest.TestCase):
    def test_subtitles_only_rank_existing_rows(self):
        p=Explorer('locate archived emails','archive',lambda *a:'',deadline=time.monotonic()+5)
        home=View(('file','tools'),True,True,'a',(('file','contacts'),('tools','emails and alerts'),
                                                 ('erase','archive emails')))
        self.assertEqual(p.decide((),home),Move('open','tools','observed subtitle match'))
        self.assertNotIn('erase',p.locations[()])

    def test_scroll_back_to_previously_observed_branch(self):
        p=Explorer('find recordings','recordings',lambda *a:'',deadline=time.monotonic()+5)
        first=View((),True,False,'first')
        last=View(('audio',),True,False,'last')
        p.record((),first,p.decide((),first),last)
        p.decide((),last)
        p.record((),last,Move('up','','test'),first)
        self.assertEqual(p.decide((),first),Move('down','','return to unvisited options'))
        p.consumed.add(((),'audio'))
        self.assertIsNone(p.frontier((),'first'))

    def test_ranker_cannot_invent_a_row(self):
        class Bad:
            def __call__(self,*args):return ''
            def rank(self,*args):return 'erase'
        p=Explorer('find help','help',Bad(),deadline=time.monotonic()+5)
        view=View(('one','two'),True,False,'a',(('one','other'),))
        self.assertEqual(p.decide((),view).kind,'down')

class ButtonReadingTests(unittest.TestCase):
    def test_button_label_can_confirm_but_never_open(self):
        row=dict(text='System',role='android.widget.Button',id='',parent=-1,rect=[0,160,480,230],
                 desc='',enabled=True,click=True,check=False,scroll=False)
        native=dict(package='com.android.settings',nodes=[row])
        with patch('evals.explore.screen.read_button',return_value={'raw':'System'}):
            s=read(Frame(480,800,b''),native,'android','System')
            self.assertTrue(s.goal)
            self.assertFalse(s.options)
            with self.assertRaises(Stop):
                proposal(s,Move('open','system','untrusted'),'android',())
            self.assertFalse(read(Frame(480,800,b''),native,'android','System',True).goal)

    def test_keep_ordinary_prefix(self):
        import numpy as np
        from evals.explore.screen import read_button
        a=np.full((60,300,3),250,np.uint8)
        a[25:27,20:34]=0
        a[20:34,26:28]=0
        a[18:34,60:71]=0
        a[18:34,80:86]=0
        def attempt():
            with patch('evals.explore.screen.recognize',side_effect=[None,dict(raw='word')]):
                return read_button(Frame(300,60,a.tobytes()),[0,0,300,60],'word')
        self.assertEqual(attempt()['text_rect'],[35,0,300,60])
        a[20:34,20:34]=0
        self.assertIsNone(attempt())

class ObserverRecoveryTests(unittest.TestCase):
    def test_only_missing_observer_permits_one_fresh_read(self):
        from unittest.mock import Mock
        from autonomous import SafeStop
        from evals.explore.calibrate import snapshot
        unavailable='INSTRUMENTATION_RESULT: failure=ObserverUnavailable\nINSTRUMENTATION_CODE: 0'
        answer='INSTRUMENTATION_RESULT: snapshot={"package":"app","nodes":[{}]}\nINSTRUMENTATION_CODE: -1'
        with patch('evals.explore.calibrate.time.sleep'):
            d=Mock(package='app',assert_foreground=Mock())
            d.shell.side_effect=[unavailable,answer]
            self.assertEqual(snapshot(d)['package'],'app')
            self.assertEqual(d.assert_foreground.call_count,3)
            self.assertEqual(d.shell.call_count,2)
            for first in (unavailable.replace('ObserverUnavailable','IllegalStateException'),
                          answer.replace('"app"','"other"'),'unexpected'):
                d=Mock(package='app',assert_foreground=Mock())
                d.shell.side_effect=[first,answer]
                with self.assertRaises(SafeStop):snapshot(d)
                self.assertEqual(d.shell.call_count,1)
            d=Mock(package='app',assert_foreground=Mock())
            d.shell.side_effect=[unavailable,unavailable,answer]
            with self.assertRaises(SafeStop):snapshot(d)
            self.assertEqual(d.shell.call_count,2)
