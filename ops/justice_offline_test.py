"""Run a staged DG-001 suite with the model response stubbed and no external services."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from justice_ai import evaluate, offline_results
from justice_stage import stage


class OfflineReview(unittest.TestCase):
    def test_staged_suite_reports_both_groups(self):
        with TemporaryDirectory() as tmp:
            target=Path(tmp)/"review"
            digest=stage(target)
            root=target/"suite"
            with patch("justice_ai.codex",return_value=dict(outcome="pass",summary="stub")):
                for number in (1,2,3):
                    outcome,artifact,report=evaluate(root,digest,number,lambda:True)
                    self.assertEqual((outcome,artifact),("pass",digest),report)
                    self.assertIn("独立テスト26件成功",report)
                    self.assertIn("入力検証の回帰テスト4件成功",report)
            proof, *rest=(target/"evidence").glob("*.log")
            log=proof.read_text(encoding="utf-8")
            self.assertTrue(offline_results(root,0,log)[0])
            self.assertFalse(offline_results(root,1,log)[0])
            lines=[line for line in log.splitlines() if line.startswith("test_")]
            for altered in (log.replace(lines[0],""), log.replace(lines[1],lines[0]),
                            log.replace("... ok","... skipped",1),log.replace("Ran 30","Ran 26")):
                self.assertFalse(offline_results(root,0,altered)[0])


if __name__=="__main__":
    unittest.main()
