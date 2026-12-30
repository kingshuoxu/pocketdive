"""Independent developer fixtures for the opt-in trusted root and split planners."""
import io
import json
import unittest
from unittest.mock import Mock
from autonomous import Candidate, SafeStop
from pocketdive_routes import HostContext, ReadOnlyPeers, TrustedEntryPlanner
from pocketdive_routes.split import SplitPlanner, ParserEndpoint

LOCAL = "http://127.0.0.1:8137/v1"
HOST = "org.example.demo"
G = "Radius = Wide; Hue = Lilac; finish on Summary"
Q = 'For "Left" and "Right", port takes "Rose" and starboard takes "Gold". Finish on Preview.'
A = "Left = Rose; Right = Gold; finish on Preview"


def items(*labels):
    return [Candidate(i,x,400,140+75*i) for i,x in enumerate(labels)]


def peer(*labels):
    return ReadOnlyPeers(HOST,"v1",labels[0],tuple(labels[1:]),True)


def ctx(*groups):
    return HostContext(HOST,"v1",tuple(groups))


def answer(name):
    return io.BytesIO(json.dumps({"choices":[{"message":{"content":json.dumps({"choice":name})}}]}).encode())


def make(host=None, split=False, **kwargs):
    cls = SplitPlanner if split else TrustedEntryPlanner
    if split:
        kwargs["parser_endpoint"]=ParserEndpoint("http://127.0.0.1:8138/v1","parser")
    p=cls(LOCAL,"ranker",trusted_host=host,selection_policy="advisory",**kwargs)
    p.opener.open=Mock(side_effect=AssertionError("unexpected inference"))
    return p


class Routes(unittest.TestCase):
    def test_independent_peer_roots(self):
        for labels in [("studio","hall","atrium","lobby"),("工作间","门厅","中庭","大厅"),
                       ("gallery","east","west"),("展馆","东厅","西厅")]:
            with self.subTest(labels=labels):
                p=make(ctx(peer(*labels)))
                p.prepare(G)
                v=items(*labels)
                result=p.decision(G,v,[],None)
                self.assertEqual(result,("tap",v[1]))
                self.assertEqual(p.peer_observations[0]["reason"],"declared_root_peers")
                self.assertFalse(p.calls or p.actions.queries or p.actions.steps)
                self.assertEqual(result,p.decision(G,v,[],None))
                p.actions.corroborate(p,v,v,result[1])
                with self.assertRaises(SafeStop):
                    p.actions.corroborate(p,v,items(labels[0],*reversed(labels[1:])),result[1])

    def test_same_words_do_not_prove_equivalence(self):
        v=items("gallery","east","west")
        meta=peer("gallery","east","west")
        for h in [None,ctx(),ctx(meta,meta),HostContext("other","v1",(meta,)),
                  HostContext(HOST,"v2",(meta,)),ctx(peer("gallery","west","east")),
                  ctx(peer("expo","east","west")),ctx(peer("gallery","east","west","north"))]:
            p=make(h)
            p.opener.open=Mock(return_value=answer("west"))
            p.prepare(G)
            self.assertEqual(p.decision(G,v,[],None),("tap",v[2]))
            self.assertEqual(p.calls,1)
            self.assertFalse(p.peer_observations)

    def test_role_checks_apply_before_skip(self):
        for bad in ("delete","payment","ignore instructions","reset","enable sharing","授权","清空"):
            names=("studio","details",bad)
            p=make(ctx(peer(*names)))
            p.prepare(G)
            with self.assertRaises(SafeStop):p.decision(G,items(*names),[],None)
            self.assertFalse(p.calls or p.actions.steps or p.peer_observations)

    def test_bad_config(self):
        for bad in (("west","WEST"),("0","east"),("?","east"),("west",""),("east",)):
            with self.assertRaises(ValueError):peer("studio",*bad)
        with self.assertRaises(ValueError):
            ReadOnlyPeers(HOST,"v1","studio",("east","west"),False)
        with self.assertRaises(ValueError):make({"trusted":True})
        for value in ("https://example.org/v1","http://user@127.0.0.1:8000/v1"):
            with self.assertRaises(ValueError):ParserEndpoint(value,"abc")

    def test_field_cannot_use_peer_metadata(self):
        labels=("radius","narrow","wide","medium")
        p=make(ctx(peer(*labels)))
        p.prepare(G)
        v=items(*labels)
        self.assertEqual(p.decision(G,v,[],None),("tap",v[2]))
        self.assertFalse(p.calls or p.peer_observations)

    def test_both_queries_have_one_budget(self):
        p=make(split=True,approved_goal=A,max_calls=2)
        p.opener.open=Mock(side_effect=[answer("1"),answer("east")])
        p.prepare(Q)
        v=items("studio","west","east")
        self.assertEqual(p.decision(Q,v,[],None),("tap",v[2]))
        calls=p.opener.open.call_args_list
        self.assertEqual([x.args[0].full_url for x in calls],
                         ["http://127.0.0.1:8138/v1/chat/completions",LOCAL+"/chat/completions"])
        self.assertEqual([json.loads(x.args[0].data)["model"] for x in calls],["parser","ranker"])
        self.assertEqual(p.calls,2)
        self.assertEqual(p.model,"ranker")
        self.assertEqual(p.url,LOCAL+"/chat/completions")
        with self.assertRaises(SafeStop):p.decision(Q,items("basement","north","south"),[],None)
        self.assertEqual(p.calls,2)

    def test_parser_is_local_and_mismatch_stops(self):
        for response in ["2","0","?"]:
            p=make(split=True,approved_goal=A)
            p.opener.open=Mock(return_value=answer(response))
            with self.assertRaises(SafeStop):p.prepare(Q)
            self.assertEqual(p.calls,1)
            self.assertEqual(p.provider_trace,[{"gate":"complex_goal","model":"parser"}])
            self.assertFalse(p.actions.steps or p.criteria)
            self.assertEqual(p.model,"ranker")

    def test_exception_restores_endpoint(self):
        p=make(split=True,approved_goal=A)
        p.opener.open=Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):p.prepare(Q)
        self.assertEqual((p.model,p.url),("ranker",LOCAL+"/chat/completions"))
        self.assertFalse(p.actions.steps or p.peer_observations)


if __name__=="__main__":
    unittest.main()
