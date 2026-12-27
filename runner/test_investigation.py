import json
import unittest
from unittest.mock import patch

import investigation as ai


class InvestigationTests(unittest.TestCase):
    agent=dict(model="local:test",digest="a"*64)
    trace=dict(line=28,frames=["Demiglace.Fixture.Program.SaveDraft"],emptyTitle=True,secret="PRIVATE")
    tags=dict(models=[dict(name="local:test",digest="a"*64,size=500)])
    fields=dict(hypothesis="空文字の影響",unknown="通常時の結果",nextCheck="通常入力と比較")

    @patch("investigation.local")
    def test_only_debugger_facts_reach_inference(self,local):
        local.side_effect=[self.tags,dict(done=True,done_reason="stop",response=json.dumps(self.fields))]
        self.assertEqual(ai.analyze(self.agent,self.trace,5),dict(status="reported",**self.fields))
        request=local.call_args.args[1]
        self.assertNotIn("PRIVATE",request["prompt"])
        self.assertIn("SaveDraft",request["prompt"])
        self.assertNotIn("tools",request)

    @patch("investigation.http.client.HTTPConnection")
    def test_redirect_cannot_forward_observations_or_credentials(self,connection):
        from unittest.mock import Mock
        transport=connection.return_value
        tags=Mock(status=200)
        tags.read.return_value=json.dumps(self.tags).encode()
        redirect=Mock(status=307,headers={"Location":"https://example.invalid/"})
        transport.getresponse.side_effect=[tags,redirect]
        self.assertEqual(ai.analyze(self.agent,self.trace,5),dict(status="unavailable"))
        self.assertEqual([c.args for c in connection.call_args_list],[("127.0.0.1",11434)]*2)
        requests=transport.request.call_args_list
        self.assertEqual([c.args[:2] for c in requests],[("GET","/api/tags"),("POST","/api/generate")])
        self.assertNotIn("PRIVATE",requests[1].args[2])
        self.assertNotIn("Authorization",requests[1].args[3])

    @patch("investigation.local")
    def test_changed_digest_never_generates(self,local):
        local.return_value=self.tags
        self.assertEqual(ai.analyze(dict(self.agent,digest="b"*64),self.trace,5)["status"],"changed")
        local.assert_called_once_with("tags")

    @patch("investigation.local")
    def test_remote_model_never_generates(self,local):
        local.return_value=dict(models=[dict(self.tags["models"][0],remote_host="example.invalid")])
        self.assertEqual(ai.analyze(self.agent,self.trace,5)["status"],"invalid")
        local.assert_called_once_with("tags")

    @patch("investigation.local")
    def test_extra_actions_empty_or_partial_results_are_not_reports(self,local):
        for fields in (dict(self.fields,command="approve"),dict(self.fields,unknown=" "),{},
                       dict(self.fields,nextCheck="x"*241)):
            local.side_effect=[self.tags,dict(done=True,done_reason="stop",response=json.dumps(fields))]
            self.assertEqual(ai.analyze(self.agent,self.trace,5),dict(status="invalid"))

    @patch("investigation.local")
    def test_transport_failure_has_no_invented_hypothesis(self,local):
        for error,status in [(TimeoutError(),"timeout"),(OSError(),"unavailable")]:
            local.side_effect=[self.tags,error]
            self.assertEqual(ai.analyze(self.agent,self.trace,5),dict(status=status))

