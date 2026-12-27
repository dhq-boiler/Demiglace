import unittest
from stream_target import StreamTarget, eligible


class StreamEligibility(unittest.TestCase):
    def test_mock_does_not_qualify_a_vm_for_hardware(self):
        vm = StreamTarget(True, True)
        self.assertTrue(eligible(vm, "mock"))
        for mode in ("wasapi", "gpu", "wasapi+gpu"):
            self.assertFalse(eligible(vm, mode))

    def test_both_devices_must_be_verified_for_combined_trial(self):
        for audio in (True, False):
            for gpu in (True, False):
                vm = StreamTarget(True, True, audio, gpu)
                self.assertEqual(eligible(vm, "wasapi"), audio)
                self.assertEqual(eligible(vm, "gpu"), gpu)
                self.assertEqual(eligible(vm, "wasapi+gpu"), audio and gpu)

    def test_local_only_excludes_even_equipped_vm(self):
        self.assertFalse(eligible(StreamTarget(True, True, True, True), "wasapi+gpu", local_only=True))
        self.assertTrue(eligible(StreamTarget(True, False, True, True), "wasapi+gpu", local_only=True))

    def test_unknown_mode_or_wrong_platform_excluded(self):
        self.assertFalse(eligible(StreamTarget(True, True, True, True), "unknown"))
        self.assertFalse(eligible(StreamTarget(False, False, True, True), "mock"))
