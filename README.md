# CueClinic — Fix Out-of-Sync Subtitles, Audit SRT & WebVTT Captions Offline

**CueClinic** is a free, offline Python CLI that audits and fixes
`.srt` and `.vtt` caption files: subtitle shift, caption drift
correction, splitting captions for Shorts/Reels, merging chapter
subtitle files, and SRT ↔ WebVTT conversion. No upload, no account,
no dependencies — and your original file is never modified.

## The problem: captions break in different ways

- **Constant offset** — you added or trimmed an intro, so every cue is
  late (or early) by the same amount.
- **Steady drift** — a frame-rate mismatch (for example 25 fps vs
  23.976) makes captions start in sync and slide further out.
- **Clip with no captions** — you cut a 60-second Short/Reel from a
  long video, but the SRT still starts at `00:14:20`, so nothing shows.
- **Chapter files** — parts recorded separately all start at `00:00`
  and need merging with an offset.
- **Unreadable cues** — lines too long, more than two lines, cues too
  short to read, overlapping cues, numbering errors.

Most free tools only shift timestamps. CueClinic starts with an
**audit**, so you fix the problem you actually have.

## Quick start

Requires Python 3.9+. Nothing to install.

```bash
git clone https://github.com/Abrar892/cueclinic.git
cd cueclinic

# 1. Audit first — readability + timing report
python cueclinic.py audit examples/broken.srt

# 2. Fix a constant offset (intro added = captions late)
python cueclinic.py shift captions.srt --by +2.5

# 3. Fix drift with two anchor points (observed=target)
python cueclinic.py sync captions.srt \
  --first 00:00:05,000=00:00:07,500 \
  --last  00:09:58,000=00:10:04,000

# 4. Extract a clip for Shorts/Reels, reset to 00:00
python cueclinic.py split captions.srt --from 00:14:20 --to 00:15:20

# 5. Merge chapter files (second file starts at 10:00)
python cueclinic.py merge part1.srt part2.srt --offset 00:10:00

# 6. Convert SRT to WebVTT (or back)
python cueclinic.py convert captions.srt --to vtt

# 7. Tidy structure: sort cues, drop empties, trim overlaps
python cueclinic.py tidy captions.srt

# 8. Frame-rate conversion: 25 fps captions, 23.976 fps video
python cueclinic.py scale captions.srt --from-fps 25 --to-fps 23.976

# 9. Give too-short cues reading time from the gap after them
python cueclinic.py extend captions.srt --min-seconds 1.2

# 10. Plain-text transcript for a blog post or show notes
python cueclinic.py transcript captions.srt --timestamps
```

Add `--dry-run` to any fix to preview it without writing a file.
Every fix writes a **new** file next to the original
(`captions.shifted.srt`, `captions.clip.srt`, …) and refuses to
overwrite an existing file.

## What the audit checks

- Overlapping cues, cues that end before they start
- Lines over 42 characters, more than 2 lines per caption
  (common caption guidance aims for at most two short lines)
- Reading speed over 20 characters per second
- Cues on screen for under 0.8 seconds
- Long silent gaps, broken cue numbering, unparseable blocks
- `--json` output for scripts and CI checks

## Safety rules

- **Original untouched.** Fixes always write a new file.
- **Text preserved exactly.** English, Urdu and Roman Urdu cue text is
  never rewritten or reordered; RTL text stays as written.
- **No negative timecodes.** Shifting backwards clamps at `00:00:00`
  and tells you how many cues were clamped.
- **Honest limits.** CueClinic does not transcribe, translate, or
  judge whether words match the audio — you measure the offset, it
  applies the maths. Linear `sync` fixes steady drift; it cannot fix
  jumps caused by cuts in the middle of a video.

## FAQ

**How do I fix subtitles that are out of sync by a few seconds?**
Run `audit` first, then `shift --by +2.5` (or `-1.2`). Positive moves
captions later, negative moves them earlier.

**My subtitles drift further out the longer the video plays.**
That is frame-rate drift. If you know both frame rates, use
`scale --from-fps 25 --to-fps 23.976`. If you do not, note where an
early cue and a late cue *should* appear and use `sync` with those
two anchors.

**My caption file has overlapping and out-of-order cues.**
Run `tidy`: it sorts cues, drops empty ones, and trims an overlapping
cue's end back to the next cue's start — reporting every change and
never rewriting your words. Two cues starting at the same instant are
kept whole and flagged for a manual merge instead of being destroyed.

**Why do my Shorts/Reels show no captions from my SRT?**
The cues still carry long-video timestamps. Use `split --from … --to …`
to extract the clip's cues reset to `00:00`.

**Some captions flash by too fast to read. Can I fix that?**
Run `extend --min-seconds 1.2`: a too-short cue is extended into the
silence after it, always stopping before the next cue so it never
creates an overlap. If there is no gap, the cue is left unchanged and
reported — split or retime it by hand.

**Can I turn captions into a readable transcript?**
Yes: `transcript` writes plain text (one paragraph per cue, words
preserved exactly), and `--timestamps` adds `[HH:MM:SS]` stamps for
show notes and blog posts.

**Does it upload my files anywhere?**
No. It is a single offline Python file with zero dependencies.

## Tests

```bash
python -m unittest -v   # 24 tests
```

## License

MIT — see [LICENSE](LICENSE).
