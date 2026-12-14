import unittest

from cutter import (
    MAX_CLIP_LENGTH,
    MIN_CLIP_LENGTH,
    automatic_clips,
    even_clips,
    resolve_clip_length,
)


def _words(count, start=0.0, step=1.0, text="слово"):
    return [
        {"start": start + index * step, "end": start + index * step + 0.6, "text": text}
        for index in range(count)
    ]


class ResolveClipLengthTests(unittest.TestCase):
    def test_splits_video_into_requested_parts(self):
        self.assertEqual(resolve_clip_length(450, 15), 30.0)
        self.assertEqual(resolve_clip_length(900, 15), 60.0)
        self.assertAlmostEqual(resolve_clip_length(84, 15), 5.6)

    def test_explicit_length_wins(self):
        self.assertEqual(resolve_clip_length(450, 15, 42.0), 42.0)

    def test_rejects_too_many_parts_for_short_video(self):
        with self.assertRaisesRegex(ValueError, "слишком короткое"):
            resolve_clip_length(30, 15)

    def test_rejects_zero_count(self):
        with self.assertRaises(ValueError):
            resolve_clip_length(100, 0)


class EvenClipsTests(unittest.TestCase):
    def test_makes_exactly_requested_number_of_parts(self):
        duration = 450.0
        words = _words(440)
        clips = even_clips(duration, words, 15)
        self.assertEqual(len(clips), 15)
        for clip in clips:
            self.assertAlmostEqual(clip.end - clip.start, 30.0, delta=2.0)
            self.assertLessEqual(clip.end, duration)
        self.assertAlmostEqual(clips[0].start, 0.0, delta=0.001)
        self.assertAlmostEqual(clips[-1].end, duration, delta=0.001)

    def test_parts_cover_whole_video_without_gaps(self):
        clips = even_clips(300.0, _words(290), 15)
        for previous, current in zip(clips, clips[1:]):
            self.assertAlmostEqual(previous.end, current.start, delta=0.001)

    def test_short_video_without_words(self):
        clips = even_clips(90.0, [], 15)
        self.assertEqual(len(clips), 15)

    def test_rejects_too_many_parts(self):
        with self.assertRaisesRegex(ValueError, "слишком короткое"):
            even_clips(30.0, [], 15)


class AutomaticClipsTests(unittest.TestCase):
    def test_explicit_length_still_uses_best_moments(self):
        duration = 450.0
        words = _words(440)
        clips = automatic_clips(duration, words, count=15, clip_length=30.0)
        self.assertTrue(clips)
        self.assertLessEqual(len(clips), 15)
        for clip in clips:
            self.assertGreaterEqual(clip.end - clip.start, MIN_CLIP_LENGTH)
            self.assertLessEqual(clip.end - clip.start, MAX_CLIP_LENGTH)


if __name__ == "__main__":
    unittest.main()
