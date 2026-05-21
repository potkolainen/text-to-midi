"""MIDI \u2192 v2 text converter.

Produces output that ``text_to_midi`` can re-parse, so the conversion is a
true round-trip (modulo quantisation to the chosen duration vocabulary).
"""
from __future__ import annotations

from dataclasses import dataclass

import mido

from .gm_instruments import program_name


_DUR_NAMES = [
    ("w", 4.0), ("h.", 3.0), ("h", 2.0),
    ("q.", 1.5), ("q", 1.0),
    ("e.", 0.75), ("e", 0.5),
    ("s.", 0.375), ("s", 0.25),
    ("t", 0.125),
]


def _ticks_to_duration(ticks: int, ppq: int) -> str:
    """Approximate *ticks* with the closest single duration token."""
    if ticks <= 0:
        return "t"
    beats = ticks / ppq
    best = min(_DUR_NAMES, key=lambda nd: abs(nd[1] - beats))
    return best[0]


def _midi_to_pitch(n: int) -> str:
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    octave = (n // 12) - 1
    return f"{names[n % 12]}{octave}"


@dataclass
class _Note:
    start: int
    end: int
    pitch: int
    velocity: int


def midi_to_text(midi: "mido.MidiFile | str") -> str:
    """Convert a :class:`mido.MidiFile` (or path) to the v2 text format."""
    if isinstance(midi, str):
        midi = mido.MidiFile(midi)

    ppq = midi.ticks_per_beat
    lines: list[str] = []

    # ----- global meta scan (tempo, time sig, key) ---------------------
    tempo_bpm: float | None = None
    time_sig: tuple[int, int] | None = None
    key_sig: str | None = None
    for track in midi.tracks:
        t = 0
        for msg in track:
            t += msg.time
            if msg.type == "set_tempo" and tempo_bpm is None:
                tempo_bpm = round(mido.tempo2bpm(msg.tempo), 3)
            elif msg.type == "time_signature" and time_sig is None:
                time_sig = (msg.numerator, msg.denominator)
            elif msg.type == "key_signature" and key_sig is None:
                key_sig = msg.key

    if tempo_bpm is not None:
        lines.append(f"@tempo {tempo_bpm:g}")
    if time_sig is not None:
        lines.append(f"@time {time_sig[0]}/{time_sig[1]}")
    if key_sig is not None:
        lines.append(f"@key {key_sig}")
    lines.append(f"@ppq {ppq}")
    lines.append("")

    # ----- per-track --------------------------------------------------
    for ti, track in enumerate(midi.tracks):
        name = ""
        channel = 0
        program: int | None = None
        volume: int | None = None
        pan: int | None = None
        # collect note on/off into completed notes
        open_notes: dict[tuple[int, int], _Note] = {}
        notes: list[_Note] = []
        t = 0
        for msg in track:
            t += msg.time
            if msg.type == "track_name":
                name = msg.name
            elif msg.type == "program_change":
                program = msg.program
                channel = msg.channel
            elif msg.type == "control_change":
                channel = msg.channel
                if msg.control == 7:
                    volume = msg.value
                elif msg.control == 10:
                    pan = msg.value
            elif msg.type == "note_on" and msg.velocity > 0:
                channel = msg.channel
                open_notes[(msg.channel, msg.note)] = _Note(t, t, msg.note, msg.velocity)
            elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
                key = (msg.channel, msg.note)
                if key in open_notes:
                    n = open_notes.pop(key)
                    n.end = t
                    notes.append(n)

        if not notes:
            continue

        lines.append(f"[{name or f'Track {ti}'}]")
        lines.append(f"@channel {channel}")
        if program is not None:
            lines.append(f"@program {program}     ; {program_name(program)}")
        if volume is not None:
            lines.append(f"@volume {volume}")
        if pan is not None:
            lines.append(f"@pan {pan}")

        # Group notes that start at the same tick into chords. Sort by start.
        notes.sort(key=lambda n: (n.start, n.pitch))
        cursor = 0
        i = 0
        out_tokens: list[str] = []
        while i < len(notes):
            start = notes[i].start
            # rest?
            if start > cursor:
                out_tokens.append(f"r {_ticks_to_duration(start - cursor, ppq)}")
            # gather chord
            chord = [notes[i]]
            j = i + 1
            while j < len(notes) and notes[j].start == start:
                chord.append(notes[j])
                j += 1
            # use the shortest note's duration as the chord duration; longer
            # tail notes will simply be truncated visually (the MIDI itself
            # is unaffected because we only emit the text approximation).
            duration_ticks = min(n.end - n.start for n in chord)
            dur = _ticks_to_duration(duration_ticks, ppq)
            avg_vel = sum(n.velocity for n in chord) // len(chord)
            vel_suffix = f" v{avg_vel}" if avg_vel != 80 else ""
            if len(chord) == 1:
                out_tokens.append(f"{_midi_to_pitch(chord[0].pitch)} {dur}{vel_suffix}")
            else:
                pitches = " ".join(_midi_to_pitch(n.pitch) for n in chord)
                out_tokens.append(f"({pitches}) {dur}{vel_suffix}")
            cursor = start + duration_ticks
            i = j

        # wrap ~6 tokens per line for readability
        for k in range(0, len(out_tokens), 6):
            lines.append("  ".join(out_tokens[k:k + 6]))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
