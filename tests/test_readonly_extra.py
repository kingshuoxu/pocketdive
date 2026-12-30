import json
import unittest
from unittest.mock import Mock,patch
from autonomous import LocalPlanner, SafeStop
from pocketdive_routes.referent import ReferentPlanner
from pocketdive_routes.rows import compatible
from evals.field4.mobile import explored,header
from evals.field4.cases import matrix

class ReadOnlyExtra(unittest.TestCase):
    def test_vetoes(self):
        def row(text,conf=92):
            return [{"text":text,"confidence":conf,"box":[10,20,100,25],"line":["a"],"word_number":1}]
        self.assertFalse(compatible(row("羽毛=红色",47),"羽毛=蓝色"))
        self.assertFalse(compatible(row("羽毛:蓝色",72),"羽毛=蓝色"))
        self.assertFalse(compatible(row("红色"),"砖红色"))
        self.assertFalse(compatible(row("图书"),"照片"))
        self.assertTrue(compatible(row("餐具",61),"餐具"))

    def test_mapping_and_veto(self):
        g='For "Elm" and "River", tint the water "Rose" and the tree "Lime". Finish on Nature.'
        for answer,ok in [('river',True),('elm',False),('0',False),('other',False)]:
            planner=ReferentPlanner('http://127.0.0.1:8080/v1','example',selection_policy='advisory',
                      approved_goal='Elm = Lime; River = Rose; finish on Nature')
            with patch.object(LocalPlanner,'_call',return_value={'choice':answer}) as call:
                if ok:
                    planner.prepare(g)
                    self.assertEqual(planner.criteria,{'elm':'lime','river':'rose'})
                else:
                    with self.assertRaises(SafeStop):planner.prepare(g)
                self.assertEqual(call.call_count,1)
                query=json.loads(call.call_args.args[1])
                self.assertEqual(query,dict(request=g,object_names=['elm','river'],which_object_receives='rose'))

    def test_bounded_return(self):
        self.assertEqual(len(header("ios")["rows"]),24)
        case,app=matrix()[0]
        def e(phase,heading,label):
            return dict(phase=phase,heading=heading,label=label)
        a=e("navigate",app["title"],"Tennis")
        b=e("return",app["title"],"Main menu")
        c=e("navigate",app["title"],case["route"][0])
        rest=[e("field",key,v) for key,v in case["want"].items()]
        self.assertTrue(explored(case,app,[a,b,c,*rest]))
        for prefix in ([a,a],[a,b,a,b],[a,{**b,'label':'Elsewhere'}],[c,b]):
            self.assertFalse(explored(case,app,[*prefix,c,*rest]))
