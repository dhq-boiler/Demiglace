"""Local checks with synthetic bytes only. No SSH or desktop required."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import windows_kit_receive as receiver
from windows_kit_receive import receive
from windows_kit_send import save_evidence


class TransferTest(unittest.TestCase):
    def test_receiver_checks_before_input_and_again_before_playback(self):
        with (TemporaryDirectory() as temp, patch.object(receiver, "desktop", return_value=Path(temp)),
              patch.object(receiver.shutil, "disk_usage") as space, patch.object(receiver, "replay") as play,
              patch.object(receiver, "extract"), patch.object(receiver, "receive") as copy):
            space.return_value.free = receiver.REPLAY_BYTES - 1
            with self.assertRaisesRegex(RuntimeError, "requires"):
                receiver.main()
            copy.assert_not_called()
            space.side_effect = [Mock(free=receiver.REPLAY_BYTES), Mock(free=receiver.CAPTURE_BYTES-1)]
            copy.side_effect = lambda source, path: path.touch()
            with self.assertRaisesRegex(RuntimeError, "after extraction"):
                receiver.main()
            play.assert_not_called()
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_replay_receipts_require_distinct_attempts_and_confirmed_removal(self):
        from windows_kit_remote import receipts
        one,two = str(uuid4()),str(uuid4())
        digest = sha256(b"sample").hexdigest()
        first = f"PASS Windows Kit {one} {digest}\n".encode()
        second = f"PASS Windows Kit {two} {digest}\n".encode()
        end = b"REMOVED\n"
        self.assertEqual(receipts(first+second+end), {one:digest,two:digest})
        for data in (end,first,first+first+end,first+end+second,first[:-3]+end,b"error\n"+end):
            with self.subTest(data=data), self.assertRaises(ValueError):
                receipts(data)

    def test_interrupted_or_corrupt_input_never_passes(self):
        with TemporaryDirectory() as tmp, patch("windows_kit_receive.SIZE", 3), patch(
                "windows_kit_receive.DIGEST", sha256(b"abc").hexdigest()):
            for i, value in enumerate((b"ab", b"abd", b"abcd")):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    receive(BytesIO(value), Path(tmp)/str(i))
            receive(BytesIO(b"abc"), Path(tmp)/"valid")

    def test_wrong_attempt_digest_or_duplicate_never_publishes(self):
        attempt = str(uuid4())
        for failure in ("attempt", "digest", "duplicate", "missing"):
            report = dict(attempt=attempt, variant="Original", agent=dict(
                attempt=str(uuid4()) if failure == "attempt" else attempt,
                actions=["ResetFixture", "SaveFixture"]),
                sha256="0"*64 if failure == "digest" else sha256(b"abc").hexdigest())
            count = {"duplicate": 2, "missing": 0}.get(failure, 1)
            lines = ["steps.json "+b64encode(json.dumps(report).encode()).decode()] + ["capture.mp4 YWJj"]*count
            with self.subTest(failure=failure), TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    save_evidence(Path(tmp), lines)
                self.assertFalse(list(Path(tmp).iterdir()))


if __name__ == "__main__":
    unittest.main()
