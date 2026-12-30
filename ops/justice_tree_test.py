"""Compare a staged Windows suite against a synthetic merge of the Git index and a second PR."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from justice_runner import match_candidate, fingerprint
from justice_stage import stage
from justice_candidate_check import verify_worker
from pull_combination import git, build


class StagedCandidate(unittest.TestCase):
    def test_index_and_installed_suite_must_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            digest=stage(folder/"installed")
            suite=folder/"installed"/"suite"
            verify_worker(suite.parent)
            for path in (suite.parent/'justice_runner.py',suite/'ops'/'justice_request.ps1'):
                original=path.read_bytes()
                path.write_bytes(original+b" ")
                with self.assertRaisesRegex(RuntimeError,"Worker mismatch"):
                    verify_worker(suite.parent)
                path.write_bytes(original)
            verify_worker(suite.parent)
            source=folder/"source"
            source.mkdir()
            git(source,"init","--bare","--template=","--object-format=sha1","-b","main")
            objects=git(Path.cwd(),"rev-parse","--path-format=absolute","--git-path","objects")
            (source/"objects/info/alternates").write_bytes((Path(objects).as_posix()+"\n").encode())
            index=subprocess.check_output(["git","ls-files","--stage","-z"])
            git(source,"update-index","-z","--index-info",data=index)
            tree=git(source,"write-tree")
            base=git(source,"commit-tree",git(source,"mktree"),"-m","base")
            blob=git(source,"hash-object","-w","--stdin",data=b"fixture")
            extra=git(source,"mktree",data=f"100644 blob {blob}\tother-pr.txt\n".encode())
            parts=[]
            for n,t in enumerate((tree,extra),1):
                head=git(source,"commit-tree",t,"-p",base,"-m",str(n))
                parts.append(dict(pin=dict(target=dict(sha=base),head=dict(sha=head),tree=t,
                                           url=f"https://github.com/demo/test/pull/{n}")))
            request=dict(id="request",revision=1,entries=0)
            manifest=json.dumps(dict(request,parts=parts))
            request["combination"]=dict(id=hashlib.sha256(manifest.encode()).hexdigest(),parts=parts,manifest=manifest)
            expected=build(source,folder/"expected",request)
            pin=dict(repository="demo/test",source=str(source),tree=expected["combinedTree"],suite=digest)
            config=dict(sha256=digest,combinations={"fixture":pin})
            job=dict(request,issue="fixture",requestId=request["id"])
            self.assertEqual(match_candidate(suite,config,job,lambda:True),expected)
            for name, error in [('review-148.zip','fixture mismatch'), ('review-999.zip','coverage mismatch')]:
                extra=suite/'artifacts'/name
                original=extra.read_bytes() if extra.exists() else None
                extra.write_bytes(b'not an approved fixture')
                pin['suite']=config['sha256']=fingerprint(suite)
                with self.assertRaisesRegex(ValueError,error):
                    match_candidate(suite,config,job,lambda:True)
                if original is None:
                    extra.unlink()
                else:
                    extra.write_bytes(original)
            file=suite/"src"/"ReviewRunner.cs"
            original=file.read_bytes()
            file.write_bytes(original+b" ")
            pin["suite"]=config["sha256"]=fingerprint(suite)
            with self.assertRaisesRegex(ValueError,"content mismatch"):
                match_candidate(suite,config,job,lambda:True)
            file.unlink()
            pin["suite"]=config["sha256"]=fingerprint(suite)
            with self.assertRaisesRegex(ValueError,"coverage mismatch"):
                match_candidate(suite,config,job,lambda:True)


if __name__=="__main__":
    unittest.main()
