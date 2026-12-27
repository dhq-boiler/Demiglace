"""Keep only the synthetic S3 and Web endpoints alive across controller exits."""
from io import BytesIO
import multiprocessing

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
    context=multiprocessing.get_context("spawn")
    for stop in (boundary,"delete_object",None):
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
                elif method=="done":
                    assert stop is None
                    worker.join(10)
                    assert worker.exitcode==0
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

    unittest.main()
