"""G1–G5. No credentials, live desktop or network access."""
import base64
from functools import lru_cache
import gzip
from hashlib import sha256
from pathlib import Path
import unittest

from operator_test import example, observation, runtime
from operator_trial import check_frames, check_output, Halt
import json
import wpf_movie as wm

DELTAS = [100, 110, 120, 140, 110, 180, 5, 5]


def encode(raw):
    return base64.b64encode(gzip.compress(raw, mtime=0)).decode("ascii")


@lru_cache
def synthetic_video():
    report = example()
    frames = check_frames(report["steps"], report["frames"])
    samples = b"".join(wm.encode_sample(i, frames[i//2]) for i in range(8))
    return encode(wm.header(DELTAS) + samples)


class Movie(unittest.TestCase):
    def setUp(self):
        self.report = example()
        self.steps = self.report["steps"]
        self.frames = check_frames(self.steps, self.report["frames"])
        self.video = synthetic_video()
        self.clip = gzip.decompress(base64.b64decode(self.video))

    def test_g1_g3_embedded_profile_and_sample_positions(self):
        resource = Path(__file__).resolve().parents[2] / "experiments/aws-guest/WpfMovie.b64"
        self.assertEqual(base64.b64decode(resource.read_bytes().strip(), validate=True), wm.profile())
        clip, summary = wm.unpack_video(self.video, self.steps, self.frames)
        self.assertEqual(summary, dict(sha256=sha256(clip).hexdigest(), durationMs=770, frames=8, stepMs=690))
        for offset in (4, wm.TIMES, len(wm.TEMPLATE)-4, len(wm.TEMPLATE)+9, -2, -1):
            wrong = bytearray(clip)
            wrong[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                wm.unpack_video(encode(wrong), self.steps, self.frames)

    def test_g1_g4_wrong_content_and_timing_never_qualify(self):
        for key in self.steps:
            bad = {**self.steps, key: 1}
            with self.subTest(key=key), self.assertRaises(ValueError):
                wm.unpack_video(self.video, bad, self.frames)
        self.frames[1].putpixel((40, 40), (255, 0, 255))
        with self.assertRaises(ValueError):
            wm.unpack_video(self.video, self.steps, self.frames)

    def test_g1_g3_duration_boundary_and_duplicate_ticks(self):
        for duration in (29999, 30000, 30001):
            with self.subTest(duration=duration):
                deltas = DELTAS[:-1] + [duration-765]
                video = encode(wm.header(deltas) + self.clip[len(wm.TEMPLATE):])
                steps = dict(self.steps, end=duration)
                if duration > 30000:
                    with self.assertRaises(ValueError):
                        wm.unpack_video(video, steps, self.frames)
                else:
                    self.assertEqual(wm.unpack_video(video, steps, self.frames)[1]["durationMs"], duration)
        duplicate = wm.header([0, 210] + DELTAS[2:]) + self.clip[len(wm.TEMPLATE):]
        with self.assertRaises(ValueError):
            wm.unpack_video(encode(duplicate), self.steps, self.frames)

    def test_g4_incomplete_oversize_nested_and_extra_data(self):
        compressed = base64.b64decode(self.video)
        invalid = [None, {}, "?", "", encode(self.clip[:-1]), encode(self.clip + b"\0"),
                   encode(b"\0" * (wm.SIZE * 3)), encode(compressed),
                   base64.b64encode(compressed + compressed).decode(),
                   base64.b64encode(compressed[:-1]).decode(),
                   base64.b64encode(b"*" * (wm.LIMIT + 1)).decode()]
        for i, data in enumerate(invalid):
            with self.subTest(case=i), self.assertRaises(ValueError):
                wm.unpack_video(data, self.steps, self.frames)

    def test_g2_g5_video_is_mandatory_for_new_kit_and_forbidden_for_legacy(self):
        r = dict(self.report, diagnostic=dict(taskObserved=True, exitCode="00000000", checkpoint="receipt",
                 runtime=runtime(), observation=observation(process="seen", processExit="00000000")))
        old = dict(token=r["attempt"], kit=r["kit"], progressRequired=True,
                   observationRequired=True, runtimeRequired=True)
        new = dict(old, movieRequired=True)
        with_movie = dict(r, video=self.video)
        for plan, report in ((old, r), (new, with_movie)):
            check_output(json.dumps(report).encode(), plan, r["instance"])
        for plan, report in ((old, with_movie), (new, r), (dict(new, movieRequired=1), with_movie),
                             (dict(new, token="another"), with_movie), (dict(new, kit="old"), with_movie),
                             (new, dict(with_movie, video="")), (new, dict(with_movie, log="unexpected"))):
            with self.assertRaises(Halt):
                check_output(json.dumps(report).encode(), plan, r["instance"])


if __name__ == "__main__":
    unittest.main()
