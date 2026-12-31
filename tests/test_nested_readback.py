from unittest import TestCase
from unittest.mock import patch
from pocketdive_routes.nested import nested_pair, recognize_panel


def word(text, box, score):
    return dict(line=["1"], text=text, box=box, confidence=score, word_number=1)


class TestNestedReadback(TestCase):
    def test_valid_alternate_boxes_cannot_be_resegmented(self):
        first = word("冬", [13, 60, 48, 24], 88)
        second = word("季", [46, 56, 16, 39], 83)
        def broken(a,b):
            return nested_pair([a,b],13,60,48,24)
        self.assertTrue(broken(first,second))
        self.assertFalse(broken(dict(first,box=[13,60,21,24]),second))
        self.assertFalse(broken(first,dict(second,box=[38,60,23,24])))
        self.assertFalse(broken(first,dict(second,text="天气")))
        self.assertFalse(broken(dict(first,readback_only=True),second))

    def test_whole_statement_and_veto_survive_the_merge(self):
        item = dict(word("早晨=日出", [20,100,130,25], 98), readback_only=True,
                    veto_labels=["早晨","日出","早晨=日出"])
        same = word("早晨 = 日出", item["box"], 97)
        def run(result):
            return recognize_panel(None, [], None, None, lambda *args:result)
        with patch("pocketdive_routes.nested.resegment", return_value=([], item)):
            self.assertEqual(run([same]), [item])
            for alt in ([], [same,same], [dict(same,text="早晨=夜晚")],
                        [dict(same,confidence=79)], [same,word("早晨=日出",[21,234,129,25],99)]):
                with self.assertRaises(RuntimeError):run(alt)
