import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch, Mock
import json
spec=importlib.util.spec_from_file_location('gateway',Path(__file__).parents[1]/'common/services/ai/gateway.py')
g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
class GatewayTest(unittest.TestCase):
    def test_groq_usage(self):
        response=Mock(ok=True);response.json.return_value={'choices':[{'message':{'content':'{"ok":true}'}}],'usage':{'prompt_tokens':10,'completion_tokens':5}}
        with patch.object(g,'reserve',return_value='id') as reserve,patch.object(g,'finish') as finish,patch.object(g.requests,'post',return_value=response) as post:
            self.assertEqual(g.infer('tenant_a','groq','p','s',json.loads,'','key'),{'ok':True})
            reserve.assert_called_once_with('tenant_a','groq');self.assertEqual(finish.call_args.args[1:3],('success',(10,5)));self.assertEqual(post.call_args.kwargs['json']['model'],'openai/gpt-oss-20b')
    def test_gemini_thinking_tokens(self):
        response=Mock(ok=True);response.json.return_value={'candidates':[{'content':{'parts':[{'text':'{"ok":true}'}]}}],'usageMetadata':{'promptTokenCount':10,'candidatesTokenCount':5,'thoughtsTokenCount':2}}
        with patch.object(g,'reserve',return_value='id'),patch.object(g,'finish') as finish,patch.object(g.requests,'post',return_value=response):
            g.infer('tenant_a','gemini','p','s',json.loads,'key','');self.assertEqual(finish.call_args.args[2],(10,7))
    def test_missing_key_no_request(self):
        with patch.object(g,'reserve') as reserve,self.assertRaises(RuntimeError):g.infer('tenant_a','groq','p','s',json.loads,'','')
        reserve.assert_not_called()
    def test_error_no_secret(self):
        with patch.object(g,'reserve',return_value='id'),patch.object(g,'finish') as finish,patch.object(g.requests,'post',side_effect=Exception('secret')):
            with self.assertRaisesRegex(RuntimeError,'AI request failed'):g.infer('tenant_a','groq','p','s',json.loads,'','key')
            self.assertEqual(finish.call_args.args[1:3],('failed',(None,None)))
if __name__=='__main__':unittest.main()
