"""Standalone Standard MIDI File validator.

Walks the binary against the SMF 1.0 specification and reports every problem
it finds. Use when a DAW (Reaper, Cubase, \u2026) refuses to import a file but
the file *looks* fine.

Usage:
    python -m text_to_midi.validate path/to/file.mid
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path


def _read_vlq(data: bytes, i: int) -> tuple[int, int]:
    v = 0
    start = i
    for _ in range(4):
        if i >= len(data):
            raise ValueError(f"VLQ runs past EOF at offset {start}")
        b = data[i]; i += 1
        v = (v << 7) | (b & 0x7F)
        if not (b & 0x80):
            return v, i
    raise ValueError(f"VLQ longer than 4 bytes at offset {start}")


def validate(path: str) -> list[str]:
    raw = Path(path).read_bytes()
    problems: list[str] = []

    if len(raw) < 14:
        problems.append("file is shorter than a MIDI header (14 bytes)")
        return problems

    if raw[:4] != b"MThd":
        problems.append(f"missing 'MThd' header (got {raw[:4]!r})")
        return problems

    hdr_len = struct.unpack(">I", raw[4:8])[0]
    if hdr_len != 6:
        problems.append(f"MThd length should be 6, got {hdr_len}")
    fmt, ntrks, division = struct.unpack(">HHH", raw[8:14])
    if fmt not in (0, 1, 2):
        problems.append(f"unknown format {fmt}")
    if division & 0x8000:
        problems.append("SMPTE time division is rare; some DAWs may refuse it")
    print(f"  format={fmt} tracks={ntrks} ppq={division}")

    pos = 14
    seen_tracks = 0
    while pos < len(raw):
        if raw[pos:pos+4] != b"MTrk":
            problems.append(f"expected 'MTrk' at offset {pos}, got {raw[pos:pos+4]!r}")
            break
        tlen = struct.unpack(">I", raw[pos+4:pos+8])[0]
        body_start = pos + 8
        body_end = body_start + tlen
        if body_end > len(raw):
            problems.append(
                f"track {seen_tracks} claims {tlen} bytes but only "
                f"{len(raw) - body_start} remain in file")
            break
        msgs, eot = _scan_track(raw, body_start, body_end, seen_tracks, problems)
        if not eot:
            problems.append(f"track {seen_tracks}: no end_of_track (FF 2F 00) meta event")
        print(f"  track {seen_tracks}: {tlen} bytes, {msgs} messages, EOT={'yes' if eot else 'NO'}")
        seen_tracks += 1
        pos = body_end

    if seen_tracks != ntrks:
        problems.append(f"header says {ntrks} tracks, but {seen_tracks} MTrk chunks found")

    if pos < len(raw):
        problems.append(f"{len(raw) - pos} trailing bytes after last track")

    return problems


def _scan_track(raw: bytes, start: int, end: int, idx: int,
                problems: list[str]) -> tuple[int, bool]:
    i = start
    running_status: int | None = None
    msgs = 0
    saw_eot = False
    while i < end:
        try:
            _delta, i = _read_vlq(raw, i)
        except ValueError as e:
            problems.append(f"track {idx}: {e}")
            return msgs, saw_eot
        if i >= end:
            problems.append(f"track {idx}: event truncated at {i}")
            return msgs, saw_eot
        status = raw[i]
        if status < 0x80:
            if running_status is None:
                problems.append(f"track {idx}: data byte {status:#x} with no running status at {i}")
                return msgs, saw_eot
            status = running_status
        else:
            i += 1
            if status < 0xF0:
                running_status = status
            else:
                running_status = None
        kind = status & 0xF0
        if status == 0xFF:
            if i + 1 >= end:
                problems.append(f"track {idx}: meta truncated")
                return msgs, saw_eot
            meta_type = raw[i]; i += 1
            try:
                length, i = _read_vlq(raw, i)
            except ValueError as e:
                problems.append(f"track {idx}: bad meta length: {e}")
                return msgs, saw_eot
            if i + length > end:
                problems.append(f"track {idx}: meta payload exceeds track")
                return msgs, saw_eot
            if meta_type == 0x2F:
                if length != 0:
                    problems.append(f"track {idx}: end_of_track length must be 0, got {length}")
                if i != end:
                    problems.append(
                        f"track {idx}: end_of_track at offset {i-3} but track "
                        f"declared end is {end} ({end - i} bytes unread)")
                saw_eot = True
            i += length
        elif status in (0xF0, 0xF7):  # sysex
            try:
                length, i = _read_vlq(raw, i)
            except ValueError as e:
                problems.append(f"track {idx}: bad sysex length: {e}")
                return msgs, saw_eot
            i += length
        else:
            data_bytes = 1 if kind in (0xC0, 0xD0) else 2
            if i + data_bytes > end:
                problems.append(f"track {idx}: channel event truncated")
                return msgs, saw_eot
            i += data_bytes
        msgs += 1
    return msgs, saw_eot


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    rc = 0
    for path in argv:
        print(f"=== {path} ===")
        try:
            problems = validate(path)
        except OSError as e:
            print(f"  error: {e}")
            rc = 1
            continue
        if problems:
            rc = 1
            for p in problems:
                print(f"  PROBLEM: {p}")
        else:
            print("  OK \u2014 file matches the SMF specification.")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
