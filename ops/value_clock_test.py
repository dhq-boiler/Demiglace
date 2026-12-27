import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import value_clock as clock


class Timing(unittest.TestCase):
    def test_pause_and_evidence_entry_are_excluded(self):
        answers = iter(["","p","","y","", "log"])
        ticks = iter([0,3,100,104])
        with contextlib.redirect_stdout(io.StringIO()):
            record = clock.measure("report",lambda prompt:next(answers),lambda:next(ticks))
        self.assertEqual(record,dict(active_seconds="7.000",status="reproduced",evidence="log"))

    def test_pairing_resume_and_threshold(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            folder = Path(temp)
            with patch.object(clock,"measure",return_value=dict(status="reproduced",active_seconds="100",evidence="test")) as timer:
                for who in "AB":
                    for _ in range(14):
                        clock.session(folder,who)
                    if who=="A":
                        self.assertEqual(clock.session(folder,"score"),2)
                self.assertEqual(timer.call_count,26)
            self.assertEqual(clock.session(folder,"score"),1)
            for path in folder.glob("*.json"):
                data = json.loads(path.read_text())
                if data["arm"]=="demiglace":
                    path.write_text(json.dumps(dict(data,active_seconds="70")))
            self.assertEqual(clock.session(folder,"score"),0)
            path.write_text(json.dumps(dict(data,version="other")))
            with self.assertRaises(ValueError):
                clock.session(folder,"score")


if __name__=="__main__":
    unittest.main()
