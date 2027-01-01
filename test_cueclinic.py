#!/usr/bin/env python3
"""Tests for CueClinic. Run: python -m unittest -v"""
import unittest

from cueclinic import (Cue, audit, extend_cues, format_time, merge_cues,
                       parse_captions, parse_time, render, scale_cues,
                       shift_cues, split_cues, sync_cues, tidy_cues,
                       transcript_text)

SRT = """1
00:00:01,000 --> 00:00:03,000
Hello world

2
00:00:04,000 --> 00:00:06,500
Second cue
two lines

3
00:00:14,200 --> 00:00:16,000
Clip cue
"""

VTT = """WEBVTT

NOTE this is ignored

00:00:01.000 --> 00:00:03.000 align:center
Hello world

00:00:04.000 --> 00:00:06.000
Second
"""


class TestTime(unittest.TestCase):
    def test_parse_variants(self):
        self.assertEqual(parse_time("00:14:20,000"), 860.0)
        self.assertEqual(parse_time("14:20.500"), 860.5)
        self.assertEqual(parse_time("00:14:20"), 860.0)
        self.assertEqual(parse_time("90"), 90.0)

    def test_format_roundtrip(self):
        self.assertEqual(format_time(860.5), "00:14:20,500")
        self.assertEqual(format_time(860.5, "vtt"), "00:14:20.500")
        self.assertEqual(format_time(-3), "00:00:00,000")


class TestParse(unittest.TestCase):
    def test_srt(self):
        cap = parse_captions(SRT)
        self.assertEqual(cap.fmt, "srt")
        self.assertEqual(len(cap.cues), 3)
        self.assertEqual(cap.cues[1].text, "Second cue\ntwo lines")

    def test_vtt_note_and_settings(self):
        cap = parse_captions(VTT)
        self.assertEqual(cap.fmt, "vtt")
        self.assertEqual(len(cap.cues), 2)
        self.assertEqual(cap.cues[0].settings, "align:center")

    def test_bom_crlf_and_urdu_preserved(self):
        raw = "\ufeff1\r\n00:00:01,000 --> 00:00:03,000\r\n" \
              "یہ اردو کیپشن ہے\r\n"
        cap = parse_captions(raw)
        self.assertEqual(cap.cues[0].text, "یہ اردو کیپشن ہے")

    def test_numbering_problem_reported(self):
        cap = parse_captions(SRT.replace("\n2\n", "\n7\n"))
        self.assertTrue(any("numbering" in p for p in cap.problems))

    def test_render_roundtrip(self):
        cap = parse_captions(SRT)
        again = parse_captions(render(cap.cues, "srt"))
        self.assertEqual([c.text for c in again.cues],
                         [c.text for c in cap.cues])
        vtt = parse_captions(render(cap.cues, "vtt"))
        self.assertEqual(vtt.fmt, "vtt")
        self.assertEqual(len(vtt.cues), 3)


class TestAudit(unittest.TestCase):
    def test_healthy(self):
        report = audit(parse_captions(SRT))
        self.assertTrue(report["healthy"])
        self.assertEqual(report["cues"], 3)

    def test_detects_problems(self):
        bad = """1
00:00:01,000 --> 00:00:01,400
This line is far too long to read comfortably at all

2
00:00:01,200 --> 00:00:03,000
Overlap

3
00:00:30,000 --> 00:00:29,000
Backwards
"""
        report = audit(parse_captions(bad))
        self.assertFalse(report["healthy"])
        self.assertEqual(report["overlaps"], 1)
        self.assertEqual(report["long_lines"], 1)
        self.assertEqual(report["too_short_cues"], 1)
        self.assertEqual(report["non_positive_durations"], 1)
        self.assertGreaterEqual(report["long_gaps"], 1)


class TestFixes(unittest.TestCase):
    def setUp(self):
        self.cues = parse_captions(SRT).cues

    def test_shift_and_clamp(self):
        cues, clamped = shift_cues(self.cues, 2.5)
        self.assertEqual(cues[0].start, 3.5)
        self.assertEqual(clamped, 0)
        cues, clamped = shift_cues(self.cues, -2.0)
        self.assertEqual(cues[0].start, 0.0)
        self.assertEqual(clamped, 1)

    def test_sync_linear(self):
        cues, m, b = sync_cues(self.cues, 5, 7.5, 598, 604)
        self.assertAlmostEqual(m, (604 - 7.5) / (598 - 5))
        self.assertAlmostEqual(m * 5 + b, 7.5)
        self.assertAlmostEqual(m * 598 + b, 604)

    def test_sync_same_anchor_rejected(self):
        with self.assertRaises(ValueError):
            sync_cues(self.cues, 5, 7, 5, 9)

    def test_split_resets_to_zero(self):
        cues = split_cues(self.cues, 14.0, 20.0)
        self.assertEqual(len(cues), 1)
        self.assertAlmostEqual(cues[0].start, 0.2)
        self.assertEqual(cues[0].text, "Clip cue")

    def test_split_clamps_partial(self):
        cues = split_cues([Cue(10, 20, "x")], 15, 25)
        self.assertEqual((cues[0].start, cues[0].end), (0.0, 5.0))

    def test_merge_offsets_and_sorts(self):
        merged = merge_cues(self.cues[:1], self.cues[:1], 600)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[1].start, 601.0)

    def test_tidy_trims_overlap_and_drops_empty(self):
        cues, changes = tidy_cues(
            [Cue(4, 6, "b"), Cue(1, 4.5, "a"), Cue(7, 8, "  ")])
        self.assertEqual([c.text for c in cues], ["a", "b"])
        self.assertEqual(cues[0].end, 4.0)
        self.assertTrue(any("trimmed" in c for c in changes))
        self.assertTrue(any("empty" in c for c in changes))
        self.assertTrue(any("sorted" in c for c in changes))

    def test_tidy_keeps_same_start_pair_and_reports(self):
        cues, changes = tidy_cues([Cue(1, 3, "a"), Cue(1, 2, "b")])
        self.assertEqual(len(cues), 2)
        self.assertTrue(any("by hand" in c for c in changes))

    def test_tidy_clean_file_no_changes(self):
        cues, changes = tidy_cues(self.cues)
        self.assertEqual(changes, [])
        self.assertEqual(len(cues), 3)

    def test_scale_fps_conversion(self):
        # 25 fps captions on a 23.976 fps release land later.
        cues = scale_cues([Cue(100, 102, "x")], 25 / 23.976)
        self.assertAlmostEqual(cues[0].start, 104.2709, places=3)
        self.assertEqual(cues[0].text, "x")

    def test_scale_rejects_non_positive(self):
        with self.assertRaises(ValueError):
            scale_cues(self.cues, 0)
        with self.assertRaises(ValueError):
            scale_cues(self.cues, -1.04)

    def test_extend_uses_gap_without_overlapping(self):
        cues, changes = extend_cues([Cue(1, 1.4, "a"), Cue(3, 5, "b")], 1.2)
        self.assertAlmostEqual(cues[0].end, 2.2)
        self.assertLess(cues[0].end, cues[1].start)
        self.assertTrue(any("extended" in c for c in changes))

    def test_extend_partial_gap_and_no_gap_reported(self):
        cues, changes = extend_cues(
            [Cue(1, 1.4, "a"), Cue(1.8, 3, "b"), Cue(3, 3.3, "c"),
             Cue(3.3, 5, "d")], 1.2)
        self.assertAlmostEqual(cues[0].end, 1.72)  # gap minus keep-gap
        self.assertEqual(cues[2].end, 3.3)         # no room, untouched
        self.assertTrue(any("no gap" in c for c in changes))

    def test_extend_last_cue_and_rejects_bad_minimum(self):
        cues, _ = extend_cues([Cue(10, 10.3, "end")], 1.0)
        self.assertAlmostEqual(cues[0].end, 11.0)
        with self.assertRaises(ValueError):
            extend_cues(self.cues, 0)

    def test_transcript_plain_and_timestamped(self):
        plain = transcript_text(self.cues)
        self.assertIn("Hello world", plain)
        self.assertIn("Second cue two lines", plain)
        stamped = transcript_text(self.cues, timestamps=True)
        self.assertTrue(stamped.startswith("[00:00:01] Hello world"))
        self.assertEqual(transcript_text([Cue(0, 1, "  ")]), "")


if __name__ == "__main__":
    unittest.main()
