"""Verify the pinned hours review with a local job and a stub model."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from justice_runner import once
from justice_stage import stage


class HoursReview(unittest.TestCase):
    def test_pinned_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/"review"
            digest=stage(target)
            issue=str(uuid4())
            request=str(uuid4())
            answers=[]
            def post(msg):
                if msg["action"]=="claim":
                    return dict(available=True,number=66,issue=issue,revision=4,requestId=request)
                if msg["action"]=="check":
                    return dict(active=True)
                self.assertEqual(msg["action"],"answer")
                answers.append(msg)
                return dict(id=request)
            with patch("justice_ai.codex",return_value=dict(outcome="pass",summary="stub")) as model:
                outcome=once(post,target/"suite",dict(versions={issue:[66,4]},sha256=digest))
            answer,=answers
            proof=answer["report"].split()[-1]
            log=(target/"evidence"/(proof+".log")).read_text(encoding="utf-8",errors="replace")
            print("\n".join(line for line in log.splitlines() if line.startswith("PASS ")))
            self.assertEqual(outcome,"pass",log[-2600:])
            self.assertEqual(answer["artifact"],digest)
            self.assertIn("PASS review scope 66",log)
            facts=model.call_args.args[1]
            self.assertIn("PASS hours creation, POST issue and reader GET revision 1",facts)
            self.assertIn("PASS review scope 66",facts)


if __name__=="__main__":
    unittest.main()
