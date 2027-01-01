"""Keep only the synthetic S3 and Web endpoints alive across controller exits."""
from hashlib import sha256
from io import BytesIO
import multiprocessing

from aws_s3 import Evidence, transfer_context
from aws_s3_restart import checkpoint, restart


def controller(pipe, journal, bucket, attempt):
    def call(method,*args,**kwargs):
        pipe.send((method,args,kwargs))
        return pipe.recv()

    class Client:
        def get_object(self,**kwargs):
            response=call("get_object",**kwargs)
            response["Body"]=BytesIO(response["Body"])
            return response

        def head_object(self,**kwargs):
            from botocore.exceptions import ClientError
            response=call("head_object",**kwargs)
            if response is None:
                raise ClientError({"Error":{"Code":"404"},"ResponseMetadata":{"HTTPStatusCode":404}},"HeadObject")
            return response

        def delete_object(self,**kwargs):
            return call("delete_object",**kwargs)

        def list_objects_v2(self,**kwargs):
            return call("list_objects_v2",**kwargs)

    release=restart(journal,Client(),bucket,attempt,
                    lambda *a,**kw:call("dispatch",*a,**kw),
                    lambda *a:call("verify",*a))
    pipe.send(("done",(release,),{}))


def exercise_restart(store,journal,attempt,lease,digest,variant,hashes,env,send,verify,boundary,*,session_zip=False):
    client,bucket=store
    checkpoint(journal,bucket,attempt,lease,digest,variant,hashes,env,session_zip=session_zip)
    assert lease.encode() not in journal.with_suffix(".dpapi").read_bytes()
    backup=journal.with_name(journal.name+".recovery")
    context=multiprocessing.get_context("spawn")
    for stop in (boundary,"delete_object",None):
        readback=None
        parent,child=context.Pipe()
        worker=context.Process(target=controller,args=(child,journal,bucket,attempt))
        worker.start()
        child.close()
        try:
            while True:
                if not parent.poll(30):
                    raise TimeoutError("Controller unresponsive")
                method,args,kwargs=parent.recv()
                event=method
                if method=="dispatch":
                    assert args[0]==lease
                    event=args[1]
                    result=send(*args[1:],**kwargs)
                elif method=="verify":
                    result=verify(*args)
                    readback=result
                elif method=="done":
                    assert stop is None
                    worker.join(10)
                    assert worker.exitcode==0
                    assert not backup.exists()
                    return args[0]
                else:
                    assert method in ("get_object","head_object","delete_object","list_objects_v2")
                    try:
                        result=getattr(client,method)(**kwargs)
                    except client.exceptions.ClientError as exc:
                        if method!="head_object" or exc.response["ResponseMetadata"]["HTTPStatusCode"]!=404:
                            raise
                        result=None
                    if method=="get_object":
                        with result["Body"] as body:
                            result["Body"]=body.read()
                if event==stop:
                    worker.kill()
                    worker.join(10)
                    assert worker.exitcode not in (None,0)
                    assert journal.exists()==(stop=="delete_object")
                    assert backup.exists()==(stop=="delete_object")
                    if stop=="delete_object":
                        if session_zip:
                            from session_s3 import SessionArchive
                            reader=SessionArchive(None,bucket,attempt)
                        else:
                            reader=Evidence(None,bucket,attempt)
                        assert reader.recover_local(journal)==readback
                        print("PASS held movie readable after controller exit without S3 or Web",flush=True)
                    print("PASS controller terminated before",stop,"reply",worker.pid,flush=True)
                    break
                parent.send(result)
        finally:
            parent.close()
            if worker.is_alive():
                worker.kill()
                worker.join(10)
            worker.close()


if __name__=="__main__":
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from unittest.mock import Mock
    import unittest
    import pywintypes

    class CheckpointTest(unittest.TestCase):
        def test_wrong_attempt_bucket_and_corruption_stop_before_dispatch(self):
            with TemporaryDirectory() as folder:
                journal=Path(folder)/"receipt.json"
                attempt=uuid4()
                dispatch=Mock(side_effect=AssertionError("Unexpected dispatch"))
                checkpoint(journal,"test",attempt,str(uuid4()),"0"*64,"Original",{}, {})
                with self.assertRaises(pywintypes.error):
                    restart(journal,None,"test",uuid4(),dispatch,None)
                with self.assertRaises(ValueError):
                    restart(journal,None,"other",attempt,dispatch,None)
                with self.assertRaises(FileExistsError):
                    checkpoint(journal,"test",attempt,str(uuid4()),"1"*64,"Fixed",{}, {})
                journal.with_suffix(".dpapi").write_bytes(b'"dGVzdA=="')
                with self.assertRaises(pywintypes.error):
                    restart(journal,None,"test",attempt,dispatch,None)
                dispatch.assert_not_called()

        def test_resume_requires_the_current_vault_after_a_committed_cleanup_receipt(self):
            import json
            from botocore.exceptions import ClientError

            for session_zip,variant,release,event in ((False,"Exit",4,"failed"),(True,"Original",6,"collected")):
                with self.subTest(session_zip=session_zip), TemporaryDirectory() as folder:
                    journal=Path(folder)/"receipt.json"
                    attempt,lease=uuid4(),str(uuid4())
                    from aws_s3_test import sample
                    clip=sample()
                    digest,video,tag="a"*64,sha256(clip).hexdigest(),'"'+'c'*32+'"'
                    metadata=dict(durationMs=1000,stepMs=1,reason="interrupted" if variant=="Exit" else None)
                    intent=dict(bucket="test",attempt=str(attempt),digest=digest,context=transfer_context(variant,{},{}),
                                tags=[tag] if session_zip else [tag,tag],movie=dict(metadata,sha256=video))
                    journal.write_text(json.dumps(dict(intent,release=release)),encoding="utf8")
                    journal.with_name(journal.name+".pending").write_text(json.dumps(intent),encoding="utf8")
                    checkpoint(journal,"test",attempt,lease,digest,variant,{}, {},session_zip=session_zip)
                    s3=Mock()
                    if session_zip:
                        s3.head_object.return_value={"ETag":tag}
                    else:
                        gone=ClientError({"Error":{"Code":"404"},"ResponseMetadata":{"HTTPStatusCode":404}},"HeadObject")
                        s3.head_object.side_effect=[gone,{"ETag":tag}]
                    s3.list_objects_v2.return_value=dict(KeyCount=0,IsTruncated=False)
                    events=[dict(sequence=n,action="ignored") for n in range(release-2)]
                    events.append(dict(sequence=release-2,action="recording"))
                    events.append(dict(sequence=release-1,action=event))
                    status=dict(run=dict(id=str(attempt),phase="cleanup",events=events),recordingStored=True)
                    dispatch=Mock(return_value=status)
                    verify=Mock(side_effect=ValueError("Vault movie unavailable"))
                    dispatch.return_value=dict(status,recordingStored=False)
                    with self.assertRaisesRegex(ValueError,"Unconfirmed collected evidence"):
                        restart(journal,s3,"test",attempt,dispatch,verify)
                    dispatch.return_value=dict(status,run=dict(status["run"],events=events[:-1]))
                    with self.assertRaisesRegex(ValueError,"Unconfirmed collected evidence"):
                        restart(journal,s3,"test",attempt,dispatch,verify)
                    dispatch.return_value=dict(status,run=dict(status["run"],events=events[:-2]+[
                        dict(sequence=release-2,action="played"),events[-1]]))
                    with self.assertRaisesRegex(ValueError,"Unconfirmed collected evidence"):
                        restart(journal,s3,"test",attempt,dispatch,verify)
                    verify.assert_not_called()
                    dispatch.return_value=status
                    for value in (dict(intent,context="d"*64),dict(intent,digest="c"*64)):
                        journal.write_text(json.dumps(dict(value,release=release)),encoding="utf8")
                        journal.with_name(journal.name+".pending").write_text(json.dumps(value),encoding="utf8")
                        with self.assertRaisesRegex(ValueError,"Unexpected cleanup receipt"):
                            restart(journal,s3,"test",attempt,dispatch,verify)
                    verify.assert_not_called()
                    journal.write_text(json.dumps(dict(intent,release=release)),encoding="utf8")
                    journal.with_name(journal.name+".pending").write_text(json.dumps(intent),encoding="utf8")
                    with self.assertRaisesRegex(ValueError,"Vault movie unavailable"):
                        restart(journal,s3,"test",attempt,dispatch,verify)
                    verify.assert_called_once_with(metadata,video)
                    self.assertEqual(s3.mock_calls,[])
                    verify.side_effect=None
                    verify.return_value=clip
                    self.assertEqual(restart(journal,s3,"test",attempt,dispatch,verify),release)
                    verify.assert_called_with(metadata,video)
                    expected="session.zip" if session_zip else "steps.json"
                    s3.delete_object.assert_called_once_with(Bucket="test",Key=f"trial/{attempt}/{expected}",IfMatch=tag)

        def test_past_cleanup_cannot_resume_with_or_without_a_local_receipt(self):
            with TemporaryDirectory() as folder:
                journal=Path(folder)/"past.json"
                attempt=uuid4()
                checkpoint(journal,"test",attempt,str(uuid4()),"a"*64,"Exit",{}, {})
                s3,verify=Mock(),Mock()
                for receipt in (False,True):
                    if receipt:
                        journal.write_bytes(b"old completed trial")
                    for phase,last in (("finished","released"),("cleanup","cleanupFailed")):
                        events=[dict(sequence=n,action=action) for n,action in enumerate(
                            ("claim","restored","recording","failed",last))]
                        dispatch=Mock(return_value=dict(run=dict(id=str(attempt),phase=phase,events=events),
                                                        recordingStored=True))
                        with self.assertRaisesRegex(ValueError,"Cleanup already advanced"):
                            restart(journal,s3,"test",attempt,dispatch,verify)
                        self.assertEqual(dispatch.call_count,1)
                        self.assertEqual(dispatch.call_args.args[1],"status")
                verify.assert_not_called()
                self.assertEqual(s3.mock_calls,[])

    unittest.main()
