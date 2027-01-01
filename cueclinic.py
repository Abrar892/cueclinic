#!/usr/bin/env python3
"""CueClinic - audit and fix SRT / WebVTT caption files, offline.

Captions break in different ways: a constant offset (intro added or
trimmed), steady drift (frame-rate mismatch), a clip carved out of a
long video whose cues still start at 00:14:20, chapter files that all
start at 00:00, and quiet readability problems (lines too long, cues
too short to read, overlaps). Each needs a different fix.

CueClinic leads with an audit, then offers the fixes in one offline
CLI. No upload, no account, no dependencies. The original file is
never modified - every fix writes a new file. Cue text is preserved
exactly (English, Urdu, Roman Urdu); RTL text is never reordered.

It does not transcribe or translate, and it cannot judge whether the
words match the audio - you measure the offset, it applies the maths.
Linear sync cannot fix jumps caused by mid-video cuts.

Usage:
  python cueclinic.py audit captions.srt [--json]
  python cueclinic.py shift captions.srt --by +2.5
  python cueclinic.py sync captions.srt --first 00:00:05,000=00:00:07,500 \
                                        --last  00:09:58,000=00:10:04,000
  python cueclinic.py split captions.srt --from 00:14:20 --to 00:15:20
  python cueclinic.py merge part1.srt part2.srt --offset 00:10:00
  python cueclinic.py convert captions.srt --to vtt
  python cueclinic.py tidy captions.srt
  python cueclinic.py scale captions.srt --from-fps 25 --to-fps 23.976
  python cueclinic.py extend captions.srt --min-seconds 1.2
  python cueclinic.py transcript captions.srt --timestamps

Add --dry-run to preview any fix without writing a file.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

__version__ = "1.2.0"

# Readability thresholds (common caption guidance: at most two short
# lines per caption; these are warnings, never automatic rewrites).
MAX_LINE_CHARS = 42
MAX_LINES = 2
MAX_CPS = 20.0          # characters per second
MIN_CUE_SECONDS = 0.8
LONG_GAP_SECONDS = 10.0

_TIME_RE = re.compile(
    r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
_ARROW_RE = re.compile(r"(.+?)\s*-->\s*(.+)")


@dataclass
class Cue:
    start: float          # seconds
    end: float            # seconds
    text: str             # preserved exactly, lines joined by \n
    settings: str = ""    # WebVTT cue settings, kept verbatim

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class CaptionFile:
    cues: list = field(default_factory=list)
    fmt: str = "srt"      # "srt" or "vtt"
    problems: list = field(default_factory=list)  # parse-level issues


# ---------------------------------------------------------------- time

def parse_time(value: str) -> float:
    """Parse HH:MM:SS,mmm / MM:SS.mmm / plain seconds into seconds."""
    value = value.strip()
    m = _TIME_RE.fullmatch(value)
    if m:
        h = int(m.group(1) or 0)
        mins, secs = int(m.group(2)), int(m.group(3))
        ms = int(m.group(4).ljust(3, "0"))
        return h * 3600 + mins * 60 + secs + ms / 1000.0
    # HH:MM:SS or MM:SS without milliseconds
    parts = value.split(":")
    if len(parts) in (2, 3) and all(p.isdigit() for p in parts):
        nums = [int(p) for p in parts]
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    return float(value)  # plain seconds; raises ValueError if junk


def format_time(seconds: float, fmt: str = "srt") -> str:
    seconds = max(0.0, seconds)
    total_ms = int(round(seconds * 1000))
    ms, rem = total_ms % 1000, total_ms // 1000
    secs, rem = rem % 60, rem // 60
    mins, hours = rem % 60, rem // 60
    sep = "," if fmt == "srt" else "."
    return f"{hours:02d}:{mins:02d}:{secs:02d}{sep}{ms:03d}"


# --------------------------------------------------------------- parse

def parse_captions(raw: str) -> CaptionFile:
    """Parse SRT or WebVTT text. BOM/CRLF tolerant; text kept exact."""
    text = raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    result = CaptionFile()
    blocks = re.split(r"\n\s*\n", text.strip("\n"))
    first = blocks[0].strip() if blocks else ""
    if first.startswith("WEBVTT"):
        result.fmt = "vtt"
        blocks = blocks[1:]
        # Drop VTT metadata blocks (NOTE / STYLE / REGION).
        blocks = [b for b in blocks
                  if not b.strip().split("\n")[0].strip()
                  .startswith(("NOTE", "STYLE", "REGION"))]
    expected_index = 1
    for block in blocks:
        lines = [ln for ln in block.split("\n")]
        while lines and not lines[0].strip():
            lines.pop(0)
        if not lines:
            continue
        # Optional SRT index / VTT cue identifier line.
        if "-->" not in lines[0]:
            ident = lines.pop(0).strip()
            if result.fmt == "srt":
                if not ident.isdigit():
                    result.problems.append(
                        f"cue near '{ident[:30]}': missing/invalid number")
                elif int(ident) != expected_index:
                    result.problems.append(
                        f"numbering: expected {expected_index}, found {ident}")
                    expected_index = int(ident)
                expected_index += 1
        if not lines or "-->" not in lines[0]:
            result.problems.append(
                f"unparseable block skipped: {block.strip()[:40]!r}")
            continue
        m = _ARROW_RE.match(lines[0].strip())
        start_s, rest = m.group(1).strip(), m.group(2).strip()
        end_token, _, settings = rest.partition(" ")
        try:
            start = parse_time(start_s)
            end = parse_time(end_token)
        except ValueError:
            result.problems.append(
                f"bad timecode skipped: {lines[0].strip()[:60]!r}")
            continue
        cue_text = "\n".join(lines[1:]).strip("\n")
        result.cues.append(Cue(start, end, cue_text, settings.strip()))
    return result


def load(path: Path) -> CaptionFile:
    return parse_captions(path.read_text(encoding="utf-8-sig",
                                         errors="replace"))


def render(cues: list, fmt: str) -> str:
    out = []
    if fmt == "vtt":
        out.append("WEBVTT\n")
    for i, cue in enumerate(cues, 1):
        if fmt == "srt":
            out.append(str(i))
        line = (f"{format_time(cue.start, fmt)} --> "
                f"{format_time(cue.end, fmt)}")
        if fmt == "vtt" and cue.settings:
            line += " " + cue.settings
        out.append(line)
        out.append(cue.text)
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


# --------------------------------------------------------------- audit

def audit(cap: CaptionFile) -> dict:
    cues = cap.cues
    issues = list(cap.problems)
    overlaps = long_lines = many_lines = fast = short = gaps = 0
    negative = 0
    for i, cue in enumerate(cues):
        n = i + 1
        if cue.duration <= 0:
            negative += 1
            issues.append(f"cue {n}: ends at/before it starts "
                          f"({format_time(cue.start)} --> "
                          f"{format_time(cue.end)})")
        lines = cue.text.split("\n") if cue.text else []
        if len(lines) > MAX_LINES:
            many_lines += 1
            issues.append(f"cue {n}: {len(lines)} lines "
                          f"(guidance: at most {MAX_LINES})")
        for ln in lines:
            if len(ln) > MAX_LINE_CHARS:
                long_lines += 1
                issues.append(f"cue {n}: line of {len(ln)} chars "
                              f"(guidance: at most {MAX_LINE_CHARS})")
                break
        if 0 < cue.duration < MIN_CUE_SECONDS:
            short += 1
            issues.append(f"cue {n}: only {cue.duration:.2f}s on screen "
                          f"(under {MIN_CUE_SECONDS}s is hard to read)")
        chars = len(cue.text.replace("\n", " "))
        if cue.duration > 0 and chars / cue.duration > MAX_CPS:
            fast += 1
            issues.append(f"cue {n}: {chars / cue.duration:.0f} chars/sec "
                          f"(over {MAX_CPS:.0f} is hard to read)")
        if i + 1 < len(cues):
            nxt = cues[i + 1]
            if nxt.start < cue.end:
                overlaps += 1
                issues.append(f"cue {n} overlaps cue {n + 1} by "
                              f"{cue.end - nxt.start:.2f}s")
            elif nxt.start - cue.end > LONG_GAP_SECONDS:
                gaps += 1
                issues.append(f"gap of {nxt.start - cue.end:.1f}s "
                              f"after cue {n}")
    duration = max((c.end for c in cues), default=0.0)
    return {
        "format": cap.fmt,
        "cues": len(cues),
        "duration_seconds": round(duration, 3),
        "duration": format_time(duration),
        "overlaps": overlaps,
        "non_positive_durations": negative,
        "long_lines": long_lines,
        "too_many_lines": many_lines,
        "too_fast_cps": fast,
        "too_short_cues": short,
        "long_gaps": gaps,
        "issues": issues,
        "healthy": not issues,
    }


def print_audit(report: dict, name: str) -> None:
    print(f"CueClinic audit - {name}")
    print(f"  format {report['format'].upper()}   cues {report['cues']}"
          f"   last cue ends {report['duration']}")
    if report["healthy"]:
        print("  No readability or timing problems found.")
        return
    print(f"  {len(report['issues'])} issue(s):")
    for issue in report["issues"]:
        print(f"   - {issue}")


# ---------------------------------------------------------------- fixes

def shift_cues(cues: list, by: float):
    """Constant offset. Returns (new cues, clamped count)."""
    out, clamped = [], 0
    for cue in cues:
        start, end = cue.start + by, cue.end + by
        if start < 0:
            clamped += 1
            end = max(0.0, end)
            start = 0.0
            if end <= start:
                end = start  # keep zero-length visible in audit, not hidden
        out.append(Cue(start, end, cue.text, cue.settings))
    return out, clamped


def sync_cues(cues: list, first_obs: float, first_target: float,
              last_obs: float, last_target: float):
    """Two-point linear retime for drift: t' = m*t + b."""
    if last_obs == first_obs:
        raise ValueError("first and last anchor times must differ")
    m = (last_target - first_target) / (last_obs - first_obs)
    b = first_target - m * first_obs
    out = [Cue(max(0.0, m * c.start + b), max(0.0, m * c.end + b),
               c.text, c.settings) for c in cues]
    return out, m, b


def split_cues(cues: list, start: float, end: float):
    """Cues overlapping [start, end], reset so the clip starts at 00:00.
    Partially-overlapping cues are clamped to the clip window."""
    out = []
    for cue in cues:
        if cue.end <= start or cue.start >= end:
            continue
        out.append(Cue(max(cue.start, start) - start,
                       min(cue.end, end) - start,
                       cue.text, cue.settings))
    return out


def merge_cues(first: list, second: list, offset: float):
    shifted, _ = shift_cues(second, offset)
    merged = list(first) + shifted
    merged.sort(key=lambda c: (c.start, c.end))
    return merged


def tidy_cues(cues: list):
    """Structural cleanup that never rewrites words: sort by start,
    drop cues with no text, and trim an overlapping cue's end back to
    the next cue's start. A cue that would be trimmed to nothing
    (two cues starting together) is kept whole and reported instead
    of being silently destroyed. Returns (cues, changes list)."""
    changes = []
    kept = []
    for cue in cues:
        if cue.text.strip():
            kept.append(Cue(cue.start, cue.end, cue.text, cue.settings))
        else:
            changes.append(
                f"dropped empty cue at {format_time(cue.start)}")
    ordered = sorted(kept, key=lambda c: (c.start, c.end))
    if [id(c) for c in ordered] != [id(c) for c in kept]:
        changes.append("sorted cues into start-time order")
    for i in range(len(ordered) - 1):
        cue, nxt = ordered[i], ordered[i + 1]
        if nxt.start < cue.end:
            if nxt.start > cue.start:
                changes.append(
                    f"trimmed cue ending {format_time(cue.end)} back to "
                    f"{format_time(nxt.start)} (overlap "
                    f"{cue.end - nxt.start:.2f}s)")
                cue.end = nxt.start
            else:
                changes.append(
                    f"kept overlapping cues both starting "
                    f"{format_time(cue.start)} - merge them by hand")
    return ordered, changes


def extend_cues(cues: list, min_seconds: float, keep_gap: float = 0.08):
    """Give too-short cues reading time by extending their end into
    the silence after them. A cue is never extended into the next
    cue: at least `keep_gap` seconds stay between captions, so the
    fix cannot create an overlap. Cues with no room are kept as-is
    and reported, never silently left or merged. The last cue can
    always be extended. Returns (cues, changes list)."""
    if min_seconds <= 0:
        raise ValueError("minimum duration must be positive")
    ordered = sorted(
        (Cue(c.start, c.end, c.text, c.settings) for c in cues),
        key=lambda c: (c.start, c.end))
    changes = []
    for i, cue in enumerate(ordered):
        if cue.duration >= min_seconds:
            continue
        wanted_end = cue.start + min_seconds
        limit = (ordered[i + 1].start - keep_gap
                 if i + 1 < len(ordered) else wanted_end)
        new_end = min(wanted_end, limit)
        if new_end > cue.end:
            changes.append(
                f"extended cue at {format_time(cue.start)} from "
                f"{cue.duration:.2f}s to {new_end - cue.start:.2f}s"
                + ("" if new_end >= wanted_end
                   else " (all the gap there was)"))
            cue.end = new_end
        else:
            changes.append(
                f"cue at {format_time(cue.start)} is only "
                f"{cue.duration:.2f}s with no gap after it - "
                f"left unchanged, split or retime it by hand")
    return ordered, changes


def scale_cues(cues: list, factor: float):
    """Multiply every timestamp by a factor. Frame-rate conversion is
    the common case: captions timed against a 25 fps cut drift on a
    23.976 fps release because each frame is shown longer, so events
    land later by 25/23.976. factor = from_fps / to_fps."""
    if factor <= 0:
        raise ValueError("scale factor must be positive")
    return [Cue(c.start * factor, c.end * factor, c.text, c.settings)
            for c in cues]


def transcript_text(cues: list, timestamps: bool = False) -> str:
    """Plain-text transcript from captions: one paragraph per cue,
    lines joined with a space, words preserved exactly (Urdu/Roman
    Urdu included). Optional [HH:MM:SS] start stamp per cue for
    show notes and blog posts. Empty cues are skipped."""
    lines = []
    for cue in sorted(cues, key=lambda c: (c.start, c.end)):
        text = " ".join(part.strip() for part in cue.text.split("\n")
                        if part.strip())
        if not text:
            continue
        if timestamps:
            stamp = format_time(cue.start, "vtt").split(".")[0]
            lines.append(f"[{stamp}] {text}")
        else:
            lines.append(text)
    return "\n\n".join(lines) + ("\n" if lines else "")


# ------------------------------------------------------------------ CLI

def _out_path(src: Path, suffix: str, fmt: str, explicit) -> Path:
    if explicit:
        return Path(explicit)
    return src.with_name(f"{src.stem}.{suffix}.{fmt}")


def _write(cues, fmt, out: Path, dry_run: bool, note: str) -> int:
    if dry_run:
        print(f"[dry-run] {note}")
        print(f"[dry-run] would write {len(cues)} cues to {out}")
        if cues:
            print(f"[dry-run] first cue {format_time(cues[0].start, fmt)}"
                  f" --> {format_time(cues[0].end, fmt)}")
            print(f"[dry-run] last cue  {format_time(cues[-1].start, fmt)}"
                  f" --> {format_time(cues[-1].end, fmt)}")
        return 0
    if out.exists():
        print(f"Refusing to overwrite existing file: {out}", file=sys.stderr)
        return 2
    out.write_text(render(cues, fmt), encoding="utf-8")
    print(f"{note}")
    print(f"Wrote {len(cues)} cues to {out} (original untouched)")
    return 0


def _anchor(value: str):
    obs, sep, target = value.partition("=")
    if not sep:
        raise argparse.ArgumentTypeError(
            "anchor must look like OBSERVED=TARGET, "
            "e.g. 00:00:05,000=00:00:07,500")
    return parse_time(obs), parse_time(target)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="cueclinic",
        description="Audit and fix SRT/WebVTT captions offline. "
                    "Originals are never modified.")
    p.add_argument("--version", action="version",
                   version=f"CueClinic {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("file")
        sp.add_argument("-o", "--out", help="output file (default: new "
                        "file next to the original)")
        sp.add_argument("--dry-run", action="store_true",
                        help="preview only, write nothing")

    sp = sub.add_parser("audit", help="readability + timing report")
    sp.add_argument("file")
    sp.add_argument("--json", action="store_true")

    sp = sub.add_parser("shift", help="constant offset (intro added/trimmed)")
    common(sp)
    sp.add_argument("--by", required=True,
                    help="seconds, e.g. +2.5 or -1.2")

    sp = sub.add_parser("sync", help="two-point linear retime (drift)")
    common(sp)
    sp.add_argument("--first", required=True, type=_anchor,
                    help="OBSERVED=TARGET for an early cue")
    sp.add_argument("--last", required=True, type=_anchor,
                    help="OBSERVED=TARGET for a late cue")

    sp = sub.add_parser("split", help="extract a clip, reset to 00:00")
    common(sp)
    sp.add_argument("--from", dest="start", required=True)
    sp.add_argument("--to", dest="end", required=True)

    sp = sub.add_parser("merge", help="join chapter files with an offset")
    sp.add_argument("files", nargs=2)
    sp.add_argument("--offset", required=True,
                    help="where the second file starts, e.g. 00:10:00")
    sp.add_argument("-o", "--out")
    sp.add_argument("--dry-run", action="store_true")

    sp = sub.add_parser("convert", help="SRT <-> WebVTT")
    common(sp)
    sp.add_argument("--to", required=True, choices=["srt", "vtt"])

    sp = sub.add_parser("tidy", help="sort cues, drop empties, "
                        "trim overlaps (words never rewritten)")
    common(sp)

    sp = sub.add_parser("scale", help="frame-rate drift conversion "
                        "(e.g. 25 fps captions on a 23.976 fps video)")
    common(sp)
    sp.add_argument("--from-fps", type=float,
                    help="frame rate the captions were timed against")
    sp.add_argument("--to-fps", type=float,
                    help="frame rate of the video you have now")
    sp.add_argument("--factor", type=float,
                    help="or give the time multiplier directly")

    sp = sub.add_parser("extend", help="give too-short cues reading "
                        "time using the gap after them (never "
                        "overlaps the next cue)")
    common(sp)
    sp.add_argument("--min-seconds", type=float, default=1.0,
                    help="minimum on-screen time (default 1.0)")

    sp = sub.add_parser("transcript", help="plain-text transcript "
                        "from captions (blog posts, notes, search)")
    common(sp)
    sp.add_argument("--timestamps", action="store_true",
                    help="prefix each cue with [HH:MM:SS]")

    args = p.parse_args(argv)

    if args.cmd == "merge":
        a, b = Path(args.files[0]), Path(args.files[1])
        cap_a, cap_b = load(a), load(b)
        merged = merge_cues(cap_a.cues, cap_b.cues, parse_time(args.offset))
        out = _out_path(a, "merged", cap_a.fmt, args.out)
        return _write(merged, cap_a.fmt, out, args.dry_run,
                      f"Merged {len(cap_a.cues)} + {len(cap_b.cues)} cues "
                      f"(second file offset by {args.offset}).")

    src = Path(args.file)
    if not src.exists():
        print(f"No such file: {src}", file=sys.stderr)
        return 2
    cap = load(src)

    if args.cmd == "audit":
        report = audit(cap)
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            print_audit(report, src.name)
        return 0 if report["healthy"] else 1

    if args.cmd == "shift":
        by = float(args.by)
        cues, clamped = shift_cues(cap.cues, by)
        note = f"Shifted by {by:+.3f}s."
        if clamped:
            note += (f" {clamped} cue(s) clamped at 00:00:00 "
                     f"(never writes negative timecodes).")
        return _write(cues, cap.fmt,
                      _out_path(src, "shifted", cap.fmt, args.out),
                      args.dry_run, note)

    if args.cmd == "sync":
        cues, m, b = sync_cues(cap.cues, *args.first, *args.last)
        note = (f"Linear retime t' = {m:.6f}*t {b:+.3f}s. "
                f"Fixes steady drift; cannot fix jumps from mid-video cuts.")
        return _write(cues, cap.fmt,
                      _out_path(src, "synced", cap.fmt, args.out),
                      args.dry_run, note)

    if args.cmd == "split":
        start, end = parse_time(args.start), parse_time(args.end)
        if end <= start:
            print("--to must be after --from", file=sys.stderr)
            return 2
        cues = split_cues(cap.cues, start, end)
        return _write(cues, cap.fmt,
                      _out_path(src, "clip", cap.fmt, args.out),
                      args.dry_run,
                      f"Extracted {args.start} to {args.end}, "
                      f"reset to 00:00:00 for Shorts/Reels.")

    if args.cmd == "tidy":
        cues, changes = tidy_cues(cap.cues)
        note = ("Tidied: " + "; ".join(changes) + "." if changes
                else "Already tidy - no structural changes needed.")
        return _write(cues, cap.fmt,
                      _out_path(src, "tidy", cap.fmt, args.out),
                      args.dry_run, note)

    if args.cmd == "scale":
        if args.factor is not None:
            factor = args.factor
            note = f"Scaled all timestamps by {factor:.6f}."
        elif args.from_fps and args.to_fps:
            if args.from_fps <= 0 or args.to_fps <= 0:
                print("frame rates must be positive", file=sys.stderr)
                return 2
            factor = args.from_fps / args.to_fps
            note = (f"Frame-rate conversion {args.from_fps:g} -> "
                    f"{args.to_fps:g} fps (timestamps x{factor:.6f}). "
                    f"Fixes steady drift from a frame-rate mismatch.")
        else:
            print("scale needs --from-fps and --to-fps, or --factor",
                  file=sys.stderr)
            return 2
        try:
            cues = scale_cues(cap.cues, factor)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return _write(cues, cap.fmt,
                      _out_path(src, "scaled", cap.fmt, args.out),
                      args.dry_run, note)

    if args.cmd == "extend":
        try:
            cues, changes = extend_cues(cap.cues, args.min_seconds)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        note = ("Extended: " + "; ".join(changes) + "." if changes
                else f"Every cue already lasts at least "
                     f"{args.min_seconds:g}s - nothing to extend.")
        return _write(cues, cap.fmt,
                      _out_path(src, "extended", cap.fmt, args.out),
                      args.dry_run, note)

    if args.cmd == "transcript":
        text = transcript_text(cap.cues, args.timestamps)
        out = _out_path(src, "transcript", "txt", args.out)
        if args.dry_run:
            print(f"[dry-run] would write {len(text.split())} words "
                  f"to {out}")
            print(text[:400])
            return 0
        if out.exists():
            print(f"Refusing to overwrite existing file: {out}",
                  file=sys.stderr)
            return 2
        out.write_text(text, encoding="utf-8")
        print(f"Wrote transcript ({len(text.split())} words) to {out} "
              f"(original untouched)")
        return 0

    if args.cmd == "convert":
        return _write(cap.cues, args.to,
                      _out_path(src, "converted", args.to, args.out),
                      args.dry_run,
                      f"Converted {cap.fmt.upper()} to {args.to.upper()}, "
                      f"text preserved exactly.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
