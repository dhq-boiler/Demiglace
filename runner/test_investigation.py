import json
import http.client
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import unittest
from unittest.mock import Mock, patch

import investigation as ai


class InvestigationTests(unittest.TestCase):
    agent=dict(model="local:test",digest="a"*64)
    trace=dict(line=28,frames=["Demiglace.Fixture.Program.SaveDraft"],emptyTitle=True,secret="PRIVATE")
    tags=dict(models=[dict(name="local:test",digest="a"*64,size=500)])
    fields=dict(hypothesis="空文字の影響",unknown="通常時の結果",nextCheck="通常入力と比較")

    def test_stop_disconnects_pending_model_request(self):
        for phase in ("tags","generate"):
            with self.subTest(phase=phase):
                self.exercise_model(phase)

    def test_normal_local_response_survives_monitoring(self):
        self.exercise_model(None)

    def exercise_model(self,phase):
        cancelled=threading.Event()
        disconnected=threading.Event()
        actions=[]
        reports=[]
        paths=[]
        tags=json.dumps(self.tags).encode()
        answer=json.dumps(dict(done=True,done_reason="stop",response=json.dumps(self.fields))).encode()
        class Model(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_GET(self):
                paths.append(self.path)
                self.rfile.read(int(self.headers.get("Content-Length",0)))
                if phase and self.path=="/api/"+phase:
                    self.send_response(200)
                    self.send_header("Content-Length","200")
                    self.send_header("Connection","close")
                    self.end_headers()
                    cancelled.set()
                    self.connection.settimeout(3)
                    try:
                        if not self.connection.recv(1):
                            disconnected.set()
                    except ConnectionResetError:
                        disconnected.set()
                    except TimeoutError:
                        pass
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(tags if self.path=="/api/tags" else answer)
            do_POST=do_GET
        class Lease:
            done=cancelled
            def guard(self):
                if cancelled.is_set():
                    raise RuntimeError("cancelled")
            def send(self,action,**fields):
                actions.append(action)
                if "report" in fields:
                    reports.append(fields["report"])
        with HTTPServer(("127.0.0.1",0),Model) as server:
            thread=threading.Thread(target=server.serve_forever,args=(.05,),daemon=True)
            thread.start()
            real=http.client.HTTPConnection
            try:
                with patch("investigation.http.client.HTTPConnection",
                           side_effect=lambda host,port,timeout:real(*server.server_address,timeout=timeout)):
                    if phase:
                        with self.assertRaisesRegex(RuntimeError,"cancelled"):
                            ai.investigate(Lease(),self.agent,self.trace,time.time()+40)
                        self.assertTrue(disconnected.wait(1),"model connection survived cancellation")
                    else:
                        ai.investigate(Lease(),self.agent,self.trace,time.time()+40)
                self.assertEqual(actions,["investigating"] if phase else ["investigating","investigated"])
                self.assertEqual(reports,[] if phase else [dict(status="reported",**self.fields)])
                self.assertEqual(paths,["/api/tags"]+([] if phase=="tags" else ["/api/generate"]))
            finally:
                server.shutdown()
                thread.join()

    def test_expired_or_cancelled_diagnosis_never_connects(self):
        for expired in (False,True):
            stop=threading.Event()
            if not expired:
                stop.set()
            with patch("investigation.http.client.HTTPConnection") as connection:
                result=ai.analyze(self.agent,self.trace,5,stop=stop,
                                  until=time.monotonic()+(-1 if expired else 5))
                self.assertEqual(result["status"],"timeout")
                connection.return_value.connect.assert_not_called()
                connection.return_value.request.assert_not_called()

    def test_active_lease_reports_once_and_short_deadline_skips_model(self):
        for duration in (13,60):
            lease=Mock(done=threading.Event())
            with patch("investigation.local") as local:
                local.side_effect=[self.tags,dict(done=True,done_reason="stop",response=json.dumps(self.fields))]
                ai.investigate(lease,self.agent,self.trace,time.time()+duration)
                self.assertEqual(local.call_count,0 if duration==13 else 2)
            expected=dict(status="timeout") if duration==13 else dict(status="reported",**self.fields)
            self.assertEqual(lease.guard.call_count,2)
            self.assertEqual(lease.send.call_count,2)
            lease.send.assert_called_with("investigated",report=expected)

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

