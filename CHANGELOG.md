# Changelog

## v1.2.0 — 2027-01-01
- `extend`: give too-short cues a minimum on-screen time
  (`--min-seconds`, default 1.0) by extending into the following
  gap, always stopping 0.08s before the next cue so no overlap is
  created; cues with no gap are left unchanged and reported.
- `transcript`: plain-text transcript from captions, one paragraph
  per cue, words preserved exactly; `--timestamps` adds
  `[HH:MM:SS]` stamps for show notes and blog posts.
- 4 new tests (24 total).

## v1.1.0 — 2027-01-01
- `tidy`: sort cues into start-time order, drop empty cues, trim
  overlapping cue ends back to the next start; every change reported,
  same-start pairs kept whole and flagged, words never rewritten.
- `scale`: frame-rate drift conversion (`--from-fps`/`--to-fps`, e.g.
  25 -> 23.976) or a direct `--factor`; non-positive values rejected.
- 5 new tests (20 total).

## v1.0.0 — 2027-01-01
- Audit: overlaps, long lines, >2 lines, CPS, too-short cues,
  long gaps, numbering/format errors; plain report + `--json`.
- Shift: constant offset with clamp-at-zero reporting.
- Sync: two-point linear retime for frame-rate drift.
- Split: extract a clip's cues reset to 00:00 for Shorts/Reels.
- Merge: join chapter files with an offset.
- Convert: SRT <-> WebVTT, cue text preserved exactly.
- `--dry-run` preview on every fix; originals never modified;
  refuses to overwrite existing output files.
- 15 unit tests, zero dependencies, Python 3.9+.
