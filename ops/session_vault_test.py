"""Local inbox semantics. No task registration or network connection."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock, patch
from uuid import uuid4

from session_vault import wait_for_archive


class Inbox(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.attempt=uuid4()
        self.archive=self.folder/(self.attempt.hex+".zip")
        self.send=Mock(return_value={"state":"active"})

    def test_cancelled_before_receipt(self):
        self.send.return_value={"state":"stopping"}
        self.archive.with_suffix(".sha256").write_text("1"*64)
        with self.assertRaisesRegex(RuntimeError,"no longer active"):
            wait_for_archive(self.folder,self.attempt,self.send)

    def test_unrelated_receipt_and_unfinished_copy_expire(self):
        self.archive.touch()
        (self.folder/(uuid4().hex+".sha256")).write_text("2"*64)
        with patch("session_vault.monotonic",side_effect=[0,1,1,1,10,10,10,13]),patch("session_vault.sleep"):
            with self.assertRaises(TimeoutError):
                wait_for_archive(self.folder,self.attempt,self.send,timeout=12)
        self.assertEqual(self.send.call_count,2)
        self.assertTrue(self.archive.exists())

    def test_only_matching_sidecar_finishes_wait(self):
        self.archive.touch()
        self.archive.with_suffix(".sha256").write_text("A"*64+"\n",encoding="ascii")
        self.assertEqual(wait_for_archive(self.folder,self.attempt,self.send),(self.archive,"a"*64))

    def test_remote_cancel_takes_precedence_over_checksum(self):
        self.archive.with_suffix(".cancelled").touch()
        self.archive.with_suffix(".sha256").write_text("a"*64)
        with self.assertRaisesRegex(RuntimeError,"trial cancelled"):
            wait_for_archive(self.folder,self.attempt,self.send)

    def test_reject_malformed_and_truncated_checksums(self):
        for text in ("cancelled","z"*64,"a"*64+" "*16+"b"):
            self.archive.with_suffix(".sha256").write_text(text)
            with self.assertRaisesRegex(ValueError,"checksum"):
                wait_for_archive(self.folder,self.attempt,self.send)


if __name__=="__main__":
    main()
