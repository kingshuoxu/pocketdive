"""Prevent the independent CI harness from reporting partial/unchecked runs green."""
import io
import json
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib import request

from pocketdive_routes.explore import Stop
from tools.explore_cli_acceptance import byom_gateway, verify_result


def valid_result():
    return dict(success=True, target='about', match='title', hints=[dict(hint='general')],
                actions=[dict(returned=True,dispatched=True,guard='digest',changed=True) for _ in range(2)],
                observations=[dict(id='02',view=dict(signature='observed'))],
                readback=dict(id='03',view=dict(signature='observed'),
                              goal=dict(text='about',heading=True,visual=dict(rect=[1,2,3,4],confidence=99))))


class AcceptanceTests(unittest.TestCase):
    def test_verified_multi_step_case_is_accepted(self):
        verify_result(valid_result(),'about')

    def test_partial_unread_uncertain_or_unmodeled_case_is_rejected(self):
        variants=[]
        for key,value in [('success',False),('target','wrong'),('match','row'),('hints',[]),('actions',[]),('readback',{})]:
            item=valid_result()
            item[key]=value
            variants.append(item)
        for field,value in [('returned',False),('dispatched',False),('guard',''),('changed',False)]:
            item=valid_result()
            item['actions'][0][field]=value
            variants.append(item)
        item=valid_result()
        item['readback']['id']='02'
        variants.append(item)
        item=valid_result()
        item['readback']['view']['signature']='other'
        variants.append(item)
        for item in variants:
            with self.subTest(item=item), self.assertRaises(Stop):verify_result(item,'about')

    def test_real_https_gateway_auth_alias_and_text_only(self):
        body=json.dumps({'choices':[{'message':{'content':'{"row":"General"}'}}],
                         'usage':{'total_tokens':12}}).encode()
        response=Mock()
        response.__enter__=Mock(return_value=io.BytesIO(body))
        response.__exit__=Mock(return_value=False)
        # Only inference is substituted here. The gateway listener, TLS
        # certificate verification and credential checks run over real sockets.
        make_client=request.build_opener
        with TemporaryDirectory() as tmp, patch('tools.explore_cli_acceptance.request.build_opener') as factory:
            factory.return_value.open.return_value=response
            with byom_gateway(Path(tmp)) as gateway:
                context=ssl.create_default_context(cafile=gateway['cert'])
                payload=json.dumps({'model':'ci-user-model','messages':[{'content':'Find About'}]}).encode()
                req=request.Request(gateway['url']+'/chat/completions',payload,
                                    {'Authorization':'Bearer '+gateway['token'],'Content-Type':'application/json'})
                # A separate HTTPS handler ensures the test client validates TLS.
                client=make_client(request.ProxyHandler({}), request.HTTPSHandler(context=context))
                with client.open(req,timeout=10) as answer:self.assertEqual(answer.read(),body)
                actual=json.loads(factory.return_value.open.call_args.args[0].data)
                self.assertEqual(actual['model'],'local-qwen')
                self.assertEqual(len(gateway['journal']),1)
                token=gateway['token']
                bad=request.Request(gateway['url']+'/chat/completions',payload,{'Authorization':'Bearer wrong'})
                with self.assertRaises(Exception):client.open(bad,timeout=10)
                self.assertEqual(len(gateway['journal']),1)
                cert=Path(gateway['cert'])
            self.assertFalse(cert.exists())
            saved=(Path(tmp)/'byom-transport.json').read_text()
            self.assertNotIn(token,saved)
            self.assertTrue(json.loads(saved)[0]['https'])
