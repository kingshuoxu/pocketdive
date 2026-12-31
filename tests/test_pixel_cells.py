"""New offline controls. No task dictionary, device or trial outputs."""
import unittest
from unittest.mock import patch
import numpy as np
from pocketdive_routes.cells import _pair, _broken_stack, broken_value, _literal
from pocketdive_routes.rows import compatible, _equals

def token(name, conf, box):
    return dict(text=name,confidence=conf,box=box,word_number=1,line=["a"])

class PixelCells(unittest.TestCase):
    def test_only_single_blank_gutter(self):
        mask=np.zeros((20,40),dtype=bool)
        mask[:,:18:2]=True
        mask[:,17]=True
        mask[:,22::2]=True
        mask[:,39]=True
        self.assertEqual(_pair(mask,np),(18,22))
        mask[6,:]=True
        self.assertIsNone(_pair(mask,np))
        self.assertIsNone(_pair(np.zeros_like(mask),np))

    def test_core_fragment_guard(self):
        box=(30,50,40,20)
        one=token("天",21,[52,50,18,9])
        two=token("日",0,[52,60,18,10])
        self.assertTrue(_broken_stack([one,two],box,(18,22)))
        for t in (dict(one,confidence=80),dict(one,box=[30,50,18,9]),
                  dict(one,text="更多"),dict(one,readback_only=True),dict(one,box=[52,50,18,18])):
            self.assertFalse(_broken_stack([t,two],box,(18,22)))
        self.assertFalse(_broken_stack([two],box,(18,22)))

    def test_separate_ink_for_equals(self):
        mask=np.zeros((22,113),dtype=bool)
        mask[2,:40]=mask[3,73:]=True
        mask[8:10,50:63]=mask[12:14,50:63]=True
        self.assertTrue(_equals(mask,np))
        mask[9:14,51]=True
        self.assertFalse(_equals(mask,np))

    def test_no_complete_alternate(self):
        t=token('红色',1,[0,0,30,20])
        self.assertFalse(compatible([dict(t,text='车漆=红色')],'车漆=绿色'))
        self.assertFalse(broken_value(None,None,(0,0,30,20),[t],'车漆=绿色',None,None,np))
