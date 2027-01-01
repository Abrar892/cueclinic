# Changelog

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
