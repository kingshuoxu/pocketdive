import io
import json
import os
import unittest
from unittest.mock import Mock, patch
from pocket_dive import Frame, remote_chat_endpoint, take_model_key, think, NoRedirect


class ModelConfiguration(unittest.TestCase):
    def test_https_endpoint_has_no_secret_or_redirect(self):
        self.assertEqual(remote_chat_endpoint("https://models.example/v1"),"https://models.example/v1/chat/completions")
        self.assertEqual(remote_chat_endpoint("https://models.example/v1/chat/completions"),"https://models.example/v1/chat/completions")
        for url in ["http://models.example/v1","file:///tmp/token","https://foo:bar@models.example/v1",
                    "https://models.example/v1?key=secret","https://models.example/v1#frag",
                    "https://models.example\\@other.test/v1","https://models.example:bad/v1",
                    "https://models.example/v1/../other"]:
            with self.subTest(url=url),self.assertRaises(ValueError):
                remote_chat_endpoint(url)
        with self.assertRaises(ValueError):
            NoRedirect().redirect_request(None,None,302,"",{}, "https://other.test/")

    def test_credential_removed_from_child_environment(self):
        with patch.dict(os.environ,{"POCKETDIVE_MODEL_API_KEY":"dummy-not-a-real-key"}):
            self.assertEqual(take_model_key(),"dummy-not-a-real-key")
            self.assertNotIn("POCKETDIVE_MODEL_API_KEY",os.environ)

    def test_legacy_remote_vlm_must_be_allowed(self):
        with patch("pocket_dive.urllib.request.build_opener") as opener:
            with self.assertRaisesRegex(ValueError,"explicit authorization"):
                think(Frame(1,1,b"\xff\xff\xff"),[],"observe","vlm","https://models.example/v1",
                      provider="openai-compatible",api_key="dummy-token")
            opener.assert_not_called()

    def test_legacy_remote_vlm_request(self):
        response=Mock()
        response.__enter__=Mock(return_value=io.BytesIO(json.dumps({"choices":[{"message":{"content":'{"action":"stop"}'}}]}).encode()))
        response.__exit__=Mock(return_value=False)
        with patch("pocket_dive.urllib.request.build_opener") as make:
            make.return_value.open.return_value=response
            action=think(Frame(1,1,b"\xff\xff\xff"),[],"observe","vision-id","https://models.example/v1",
                         provider="openai-compatible",api_key="dummy-token",allow_remote_vision=True)
            self.assertEqual(action,{"action":"stop"})
            req=make.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url,"https://models.example/v1/chat/completions")
            self.assertEqual(req.headers["Authorization"],"Bearer dummy-token")
            self.assertNotIn(b"dummy-token",req.data)
