import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from ops.pull_combination import build, git


class LocalCombination(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source=Path(tmp.name)/"origin"
        self.output=Path(tmp.name)/"candidate"
        self.source.mkdir()
        git(self.source,"init","--bare","--template=","--object-format=sha1","-b","main")
        self.base=git(self.source,"commit-tree",git(self.source,"mktree"),"-m","base")
        git(self.source,"update-ref","refs/heads/main",self.base)

    def part(self,n,path):
        blob=git(self.source,"hash-object","-w","--stdin",data=str(n).encode())
        tree=git(self.source,"mktree",data=f"100644 blob {blob}\t{path}\n".encode())
        head=git(self.source,"commit-tree",tree,"-p",self.base,"-m",str(n))
        return dict(pin=dict(url=f"pr/{n}",target=dict(sha=self.base),head=dict(sha=head),tree=tree))

    def request(self,parts):
        request=dict(id="fixture",revision=1,entries=0)
        manifest=json.dumps(dict(request,parts=parts))
        return dict(request,combination=dict(id=hashlib.sha256(manifest.encode()).hexdigest(),
                                            manifest=manifest,parts=parts))

    def test_conflict_does_not_publish_partial_candidate(self):
        request=self.request([self.part(1,"file"),self.part(2,"file")])
        with self.assertRaisesRegex(ValueError,"merge conflict"):
            build(self.source,self.output,request)
        self.assertEqual(git(self.output,"for-each-ref"),"")
        self.assertEqual(git(self.source,"show-ref"),self.base+" refs/heads/main")

    def test_wrong_single_tree_blocks_combination(self):
        parts=[self.part(1,"a"),self.part(2,"b")]
        parts[1]["pin"]["tree"]=parts[0]["pin"]["tree"]
        with self.assertRaisesRegex(ValueError,"individual candidate differs"):
            build(self.source,self.output,self.request(parts))
        self.assertEqual(git(self.output,"for-each-ref"),"")

    def test_missing_objects_do_not_trigger_fetch(self):
        parts=[self.part(1,"a"),self.part(2,"b")]
        parts[1]["pin"]["head"]["sha"]="1"*40
        with self.assertRaisesRegex(ValueError,"commit unavailable"):
            build(self.source,self.output,self.request(parts))
        self.assertEqual(git(self.output,"remote"),"")
        self.assertEqual(git(self.output,"for-each-ref"),"")

    def test_existing_output_is_preserved(self):
        request=self.request([self.part(1,"a"),self.part(2,"b")])
        with self.assertRaises(FileExistsError):
            build(self.source,self.source,request)
        self.assertEqual(git(self.source,"show-ref"),self.base+" refs/heads/main")
