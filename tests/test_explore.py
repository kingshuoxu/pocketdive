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
