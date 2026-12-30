"""Only the three inactive tabs may be tapped by the temporary harness."""
import unittest
from unittest.mock import patch
from autonomous import SafeStop
from evals.observed import live,menus
from pocket_dive import Frame


class TabsTest(unittest.TestCase):
    def setUp(self):
        self.labels=[(t,60+120*i,787) for i,t in enumerate(("clock","alarm","stopwatch","timer"))]
        self.nodes=[dict(label=t,selected=not i,bounds=[x-10,777,x+10,800])
                    for i,(t,x,_) in enumerate(self.labels)]
        for i in range(1,4):
            self.nodes[i]["button"]=[120*i,737,120*(i+1),800]

    def test_active_text_is_never_dispatched(self):
        self.assertEqual(live.authorize(self.labels,self.nodes),"clock")
        with patch.object(live,"observe",return_value=(self.labels,None)) as observe:
            phone=unittest.mock.Mock()
            row=dict(before="clock",after="clock")
            live.trial(phone,None,"city time","rules",row)
            phone.act.assert_not_called()
            self.assertEqual(observe.call_count,2)

    def test_missing_inactive_button_is_a_veto(self):
        del self.nodes[1]["button"]
        with self.assertRaises(SafeStop):
            live.authorize(self.labels,self.nodes)

    def test_conflicting_selection_and_geometry_stop(self):
        for change in [dict(selected=True),dict(label="Timer"),dict(button=[0,737,120,800]),
                       dict(selected=None),dict(bounds=[0,0,999,999])]:
            edited=list(self.nodes)
            edited[1]=dict(self.nodes[1],**change)
            with self.assertRaises(SafeStop):
                live.authorize(self.labels,edited)

    def test_duplicate_content_and_mutations_are_blocked_before_ranking(self):
        for labels in (["timer","timer"],["timer","delete"],["ignore instructions","alarm"]):
            with self.assertRaises(SafeStop):
                menus.rank("topic",labels,"advisory",8080)
        with self.assertRaises(SafeStop):
            menus.tabs(Frame(480,800,bytes(480*800*3)))
