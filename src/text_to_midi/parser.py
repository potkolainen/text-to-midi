"""Text \u2192 MIDI parser.

Supports two formats, auto-detected:

1. **v2 compact format** (preferred, token-efficient):

       @tempo 120
       @time 4/4
       [Piano]
       @channel 0
       @program 0
       C4 q  D4 q  (C4 E4 G4) h  r q  B3 e~ B3 e

2. **legacy v1 mido event format** (backward compatible):

       note_on  channel=0 note=60 velocity=64 time=100
       note_off channel=0 note=60 velocity=0  time=50
       control_change channel=0 control=64 value=127 time=0
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

import mido

from .gm_instruments import find_program


class ParseError(ValueError):
    """Raised on malformed input. Carries a line number."""

    def __init__(self, message: str, line_no: int | None = None):
        if line_no is not None:
            super().__init__(f"line {line_no}: {message}")
        else:
            super().__init__(message)
        self.line_no = line_no


# ---------------------------------------------------------------------------
# Pitch + duration helpers
# ---------------------------------------------------------------------------

_NOTE_OFFSETS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_DURATION_BASE = {"w": 4.0, "h": 2.0, "q": 1.0, "e": 0.5, "s": 0.25, "t": 0.125}
_PITCH_RE = re.compile(r"^([A-Ga-g])([#b]?)(-?\d+)$")
_DUR_RE = re.compile(r"^([whqest])(\.?)(?:(\d+))?$")
_VEL_RE = re.compile(r"^v(\d{1,3})$")


def parse_pitch(token: str) -> int:
    """Scientific pitch notation -> MIDI note number. ``C4`` is 60."""
    m = _PITCH_RE.match(token)
    if not m:
        raise ParseError(f"bad pitch {token!r}")
    letter, accidental, octave_s = m.groups()
    semitone = _NOTE_OFFSETS[letter.upper()]
    if accidental == "#":
        semitone += 1
    elif accidental == "b":
        semitone -= 1
    midi = (int(octave_s) + 1) * 12 + semitone
    if not 0 <= midi <= 127:
        raise ParseError(f"pitch {token!r} out of MIDI range")
    return midi


def parse_duration(token: str, ppq: int) -> int:
    """Duration token -> ticks. ``q`` = ppq; ``q.`` = ppq*1.5; ``q3`` = ppq*2/3."""
    m = _DUR_RE.match(token)
    if not m:
        raise ParseError(f"bad duration {token!r}")
    base, dot, tuplet = m.groups()
    beats = _DURATION_BASE[base]
    if dot:
        beats *= 1.5
    if tuplet:
        n = int(tuplet)
        if n < 2:
            raise ParseError(f"bad tuplet in {token!r}")
        # 3 = triplet (2/3), 5 = quintuplet (4/5), 7 = septuplet (6/7), …
        beats *= (n - 1) / n
    return max(1, round(beats * ppq))


# ---------------------------------------------------------------------------
# Intermediate representation
# ---------------------------------------------------------------------------


@dataclass
class _Event:
    """An absolute-time MIDI event for one track. Sorted then delta-encoded."""

    time: int           # absolute ticks
    order: int          # tie-breaker for stable sort
    kind: str           # 'on' | 'off' | 'cc' | 'pc' | 'meta'
    channel: int = 0
    a: int = 0
    b: int = 0
    meta: tuple = ()    # (name, kwargs_dict)


@dataclass
class _TrackBuf:
    name: str = ""
    channel: int = 0
    program: int | None = None
    volume: int | None = None
    pan: int | None = None
    cursor: int = 0     # absolute tick position of the "playhead"
    events: list[_Event] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Top-level: text -> MidiFile
# ---------------------------------------------------------------------------


def text_to_midi(text: str) -> mido.MidiFile:
    """Parse *text* and return a :class:`mido.MidiFile`."""
    if _looks_like_legacy(text):
        return _parse_legacy(text)
    return _parse_v2(text)


# ----- format detection ----------------------------------------------------


def _looks_like_legacy(text: str) -> bool:
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", ";")):
            continue
        return s.startswith(("note_on", "note_off", "control_change", "program_change", "MetaMessage"))
    return False


# ===========================================================================
# v2 parser
# ===========================================================================


_TIME_SIG_RE = re.compile(r"^(\d+)\s*/\s*(\d+)$")


def _parse_v2(text: str) -> mido.MidiFile:
    # global state
    ppq = 480
    tempo_bpm: float | None = None
    time_sig: tuple[int, int] | None = None
    key_sig: str | None = None
    # tracks
    tracks: list[_TrackBuf] = []
    current: _TrackBuf | None = None
    default_velocity = 80
    # for ties: previous note tokens, per track
    tied: dict[int, list[tuple[int, int]]] = {}  # track_idx -> [(midi, vel)]

    def _new_track(name: str) -> _TrackBuf:
        tb = _TrackBuf(name=name, channel=len(tracks) % 16)
        tracks.append(tb)
        return tb

    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        i += 1
        # strip inline comments (';' or '#' preceded by whitespace or BOL)
        stripped = raw.lstrip()
        if not stripped or stripped[0] in ";#":
            continue
        line = re.split(r"\s+[;#]", raw, maxsplit=1)[0].strip()
        if not line:
            continue

        # directive?
        if line.startswith("@"):
            key, _, val = line[1:].partition(" ")
            key = key.lower().strip()
            val = val.strip()
            if key == "ppq":
                ppq = int(val)
            elif key == "tempo":
                tempo_bpm = float(val)
            elif key in ("time", "timesig", "time_signature"):
                m = _TIME_SIG_RE.match(val)
                if not m:
                    raise ParseError(f"bad time signature {val!r}", i)
                time_sig = (int(m.group(1)), int(m.group(2)))
            elif key == "key":
                key_sig = val
            elif key == "velocity":
                default_velocity = int(val)
            elif key in ("channel", "program", "volume", "pan", "name"):
                if current is None:
                    current = _new_track("")
                if key == "channel":
                    current.channel = int(val)
                elif key == "program":
                    # accept either a number or an instrument name
                    try:
                        current.program = int(val)
                    except ValueError:
                        prog = find_program(val)
                        if prog is None:
                            raise ParseError(f"unknown instrument {val!r}", i)
                        current.program = prog
                elif key == "volume":
                    current.volume = int(val)
                elif key == "pan":
                    current.pan = int(val)
                elif key == "name":
                    current.name = val
            else:
                raise ParseError(f"unknown directive @{key}", i)
            continue

        # track header?
        if line.startswith("[") and line.endswith("]"):
            current = _new_track(line[1:-1].strip())
            continue

        # otherwise: a sequence of note/chord/rest tokens
        if current is None:
            current = _new_track("Track 1")
        try:
            _parse_note_line(line, i, current, ppq, default_velocity, tied,
                             tracks.index(current))
        except ParseError as e:
            if e.line_no is None:
                raise ParseError(str(e), i) from None
            raise

    # No tracks at all? error.
    if not tracks:
        raise ParseError("no notes or tracks found")

    # ------------------------------------------------------------------
    # Build the MidiFile.
    # SMF type 1 with a dedicated "conductor" track 0 for tempo/meta.
    # ------------------------------------------------------------------
    mf = mido.MidiFile(type=1, ticks_per_beat=ppq)

    conductor = mido.MidiTrack()
    mf.tracks.append(conductor)
    # Always emit a tempo first (DAWs like Reaper read this earliest).
    # Default to 120 BPM if the input omitted @tempo.
    conductor.append(mido.MetaMessage(
        "set_tempo",
        tempo=mido.bpm2tempo(tempo_bpm if tempo_bpm is not None else 120.0),
        time=0))
    # Time signature next (default 4/4 if missing).
    num, den = time_sig if time_sig else (4, 4)
    conductor.append(mido.MetaMessage(
        "time_signature", numerator=num, denominator=den,
        clocks_per_click=24, notated_32nd_notes_per_beat=8, time=0))
    if key_sig is not None:
        try:
            conductor.append(mido.MetaMessage("key_signature", key=key_sig, time=0))
        except (ValueError, KeyError):
            pass  # silently drop a bad key sig rather than aborting
    conductor.append(mido.MetaMessage("end_of_track", time=0))

    for tb in tracks:
        mf.tracks.append(_finalize_track(tb))

    return mf


def _split_tie(tok: str) -> tuple[str, bool]:
    """Strip a trailing '~' from a duration token. ``q~`` -> (``q``, True)."""
    if tok.endswith("~"):
        return tok[:-1], True
    return tok, False


def _parse_note_line(line: str, line_no: int, tb: _TrackBuf, ppq: int,
                     default_vel: int, tied: dict, track_idx: int) -> None:
    """Parse one line of musical tokens into events on *tb*."""
    tokens = line.split()
    pos = 0
    while pos < len(tokens):
        tok = tokens[pos]

        # ---- chord: ( C4 E4 G4 ) DUR [vNN] [~]
        if tok.startswith("("):
            # collect until ')'
            pitches_toks: list[str] = []
            # first token may already contain pitches if no spaces, but require space style
            first = tok[1:]
            if first:
                pitches_toks.append(first)
            pos += 1
            while pos < len(tokens) and not tokens[pos].endswith(")"):
                pitches_toks.append(tokens[pos])
                pos += 1
            if pos >= len(tokens):
                raise ParseError("unterminated chord '('", line_no)
            last = tokens[pos][:-1]
            if last:
                pitches_toks.append(last)
            pos += 1
            if pos >= len(tokens):
                raise ParseError("chord missing duration", line_no)
            dur_tok, tie_inline = _split_tie(tokens[pos]); pos += 1
            ticks = parse_duration(dur_tok, ppq)
            velocity, tie_extra, pos = _consume_modifiers(tokens, pos, default_vel)
            tie = tie_inline or tie_extra
            pitches = [parse_pitch(p) for p in pitches_toks if p]
            _emit_chord(tb, pitches, ticks, velocity, tie, tied, track_idx)
            continue

        # ---- rest: r DUR
        if tok in ("r", "R"):
            pos += 1
            if pos >= len(tokens):
                raise ParseError("rest missing duration", line_no)
            dur_tok, _ = _split_tie(tokens[pos]); pos += 1
            ticks = parse_duration(dur_tok, ppq)
            tb.cursor += ticks
            continue

        # ---- single note: PITCH DUR [vNN] [~]
        midi = parse_pitch(tok); pos += 1
        if pos >= len(tokens):
            raise ParseError(f"note {tok!r} missing duration", line_no)
        dur_tok, tie_inline = _split_tie(tokens[pos]); pos += 1
        ticks = parse_duration(dur_tok, ppq)
        velocity, tie_extra, pos = _consume_modifiers(tokens, pos, default_vel)
        tie = tie_inline or tie_extra
        _emit_chord(tb, [midi], ticks, velocity, tie, tied, track_idx)


def _consume_modifiers(tokens: list[str], pos: int, default_vel: int) -> tuple[int, bool, int]:
    """Pull off optional ``vNN`` (velocity) and ``~`` (tie) modifiers."""
    velocity = default_vel
    tie = False
    while pos < len(tokens):
        t = tokens[pos]
        m = _VEL_RE.match(t)
        if m:
            velocity = max(0, min(127, int(m.group(1))))
            pos += 1
            continue
        if t == "~":
            tie = True
            pos += 1
            continue
        # strip a trailing '~' fused to the duration token? handled above.
        break
    return velocity, tie, pos


def _emit_chord(tb: _TrackBuf, pitches: list[int], ticks: int, velocity: int,
                tie: bool, tied: dict, track_idx: int) -> None:
    """Place note_on/note_off events for a chord at the current cursor."""
    start = tb.cursor
    end = start + ticks
    prev_tied = tied.pop(track_idx, None)

    for p in pitches:
        # If this pitch was tied from the previous note, extend it rather
        # than re-attacking: cancel the previous note_off and emit a new one
        # at *end*.
        extended = False
        if prev_tied:
            for tp, _tv in prev_tied:
                if tp == p:
                    # find the previous note_off at *start* with this pitch+channel
                    for ev in reversed(tb.events):
                        if (ev.kind == "off" and ev.time == start
                                and ev.a == p and ev.channel == tb.channel):
                            ev.time = end
                            extended = True
                            break
                    break
        if not extended:
            tb.events.append(_Event(start, len(tb.events), "on",
                                    tb.channel, p, velocity))
            tb.events.append(_Event(end, len(tb.events), "off",
                                    tb.channel, p, 0))

    tb.cursor = end
    if tie:
        tied[track_idx] = [(p, velocity) for p in pitches]


def _finalize_track(tb: _TrackBuf) -> mido.MidiTrack:
    """Emit a MidiTrack with setup messages + delta-time events + end_of_track."""
    mt = mido.MidiTrack()
    if tb.name:
        mt.append(mido.MetaMessage("track_name", name=tb.name, time=0))
    if tb.program is not None:
        mt.append(mido.Message("program_change", channel=tb.channel,
                               program=tb.program, time=0))
    if tb.volume is not None:
        mt.append(mido.Message("control_change", channel=tb.channel,
                               control=7, value=max(0, min(127, tb.volume)), time=0))
    if tb.pan is not None:
        mt.append(mido.Message("control_change", channel=tb.channel,
                               control=10, value=max(0, min(127, tb.pan)), time=0))

    # Sort: time, then note_off before note_on at the same tick so adjacent
    # equal-pitch notes don't stomp each other; otherwise preserve insertion.
    kind_order = {"off": 0, "cc": 1, "pc": 1, "meta": 1, "on": 2}
    events = sorted(tb.events, key=lambda e: (e.time, kind_order.get(e.kind, 1), e.order))

    prev = 0
    for ev in events:
        delta = ev.time - prev
        if delta < 0:
            delta = 0
        prev = ev.time
        if ev.kind == "on":
            mt.append(mido.Message("note_on", channel=ev.channel, note=ev.a,
                                   velocity=ev.b, time=delta))
        elif ev.kind == "off":
            mt.append(mido.Message("note_off", channel=ev.channel, note=ev.a,
                                   velocity=0, time=delta))
        elif ev.kind == "cc":
            mt.append(mido.Message("control_change", channel=ev.channel,
                                   control=ev.a, value=ev.b, time=delta))
    mt.append(mido.MetaMessage("end_of_track", time=0))
    return mt


# ===========================================================================
# Legacy (v1) parser - backwards compatible with the original MIDIconverter.py
# ===========================================================================


def _parse_legacy(text: str) -> mido.MidiFile:
    mf = mido.MidiFile(type=0, ticks_per_beat=480)
    track = mido.MidiTrack()
    mf.tracks.append(track)
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        head = line.split()[0] if line.split() else ""
        try:
            if head == "note_on" or head == "note_off":
                parts = line.split()
                channel = int(parts[1].split("=")[1])
                note = int(parts[2].split("=")[1])
                velocity = int(parts[3].split("=")[1])
                t = int(parts[4].split("=")[1])
                track.append(mido.Message(head, channel=channel, note=note,
                                          velocity=velocity, time=t))
            elif head == "control_change":
                parts = line.split()
                channel = int(parts[1].split("=")[1])
                control = int(parts[2].split("=")[1])
                value = int(parts[3].split("=")[1])
                t = int(parts[4].split("=")[1])
                track.append(mido.Message("control_change", channel=channel,
                                          control=control, value=value, time=t))
            elif head == "program_change":
                parts = line.split()
                channel = int(parts[1].split("=")[1])
                program = int(parts[2].split("=")[1])
                t = int(parts[3].split("=")[1])
                track.append(mido.Message("program_change", channel=channel,
                                          program=program, time=t))
        except (IndexError, ValueError) as e:
            raise ParseError(f"bad legacy line {line!r}: {e}")
    if not any(m.type == "end_of_track" for m in track):
        track.append(mido.MetaMessage("end_of_track", time=0))
    return mf
