"""Quick tests for the parser, runnable with: ``python tests/test_parser.py``."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import mido
from text_to_midi import text_to_midi, midi_to_text, ParseError
from text_to_midi.parser import parse_pitch, parse_duration


def test_pitch():
    assert parse_pitch("C4") == 60
    assert parse_pitch("C#4") == 61
    assert parse_pitch("Db4") == 61
    assert parse_pitch("A4") == 69
    assert parse_pitch("C-1") == 0
    print("test_pitch OK")


def test_duration():
    assert parse_duration("q", 480) == 480
    assert parse_duration("h", 480) == 960
    assert parse_duration("q.", 480) == 720
    assert parse_duration("q3", 480) == 320  # triplet
    print("test_duration OK")


def test_simple_v2():
    text = """\
@tempo 120
@time 4/4
[Piano]
@channel 0
@program 0
C4 q D4 q E4 q F4 q
"""
    mf = text_to_midi(text)
    assert mf.type == 1
    assert len(mf.tracks) == 2  # conductor + 1
    note_ons = [m for m in mf.tracks[1] if m.type == "note_on" and m.velocity > 0]
    assert len(note_ons) == 4
    assert note_ons[0].note == 60
    print("test_simple_v2 OK")


def test_chord_and_rest():
    text = """\
@tempo 100
[Pf]
@channel 0
(C4 E4 G4) h r q D4 q
"""
    mf = text_to_midi(text)
    notes = [m for m in mf.tracks[1] if m.type == "note_on" and m.velocity > 0]
    assert len(notes) == 4  # 3 chord notes + 1 melody note
    print("test_chord_and_rest OK")


def test_tie():
    text = """\
[Pf]
@channel 0
C4 q~ C4 q D4 q
"""
    mf = text_to_midi(text)
    # The tied pair should produce only 1 note_on for C4 (and 1 for D4 = 2 total)
    on = [m for m in mf.tracks[1] if m.type == "note_on" and m.velocity > 0]
    off = [m for m in mf.tracks[1] if m.type == "note_off" or (m.type == "note_on" and m.velocity == 0)]
    assert len(on) == 2, on
    assert len(off) == 2, off
    print("test_tie OK")


def test_legacy():
    text = """\
note_on  channel=0 note=60 velocity=64 time=0
note_off channel=0 note=60 velocity=0  time=480
"""
    mf = text_to_midi(text)
    assert mf.type == 0
    print("test_legacy OK")


def test_roundtrip():
    text = """\
@tempo 120
@time 4/4
@ppq 480

[Piano]
@channel 0
@program 0
C4 q D4 q E4 q F4 q
(C4 E4 G4) h G4 h
"""
    mf = text_to_midi(text)
    with tempfile.NamedTemporaryFile(suffix=".mid", delete=False) as f:
        path = f.name
    try:
        mf.save(path)
        # reload + convert back
        mf2 = mido.MidiFile(path)
        text2 = midi_to_text(mf2)
        # re-parse should not raise
        mf3 = text_to_midi(text2)
        notes_a = [m.note for tr in mf.tracks for m in tr if m.type == "note_on" and m.velocity]
        notes_c = [m.note for tr in mf3.tracks for m in tr if m.type == "note_on" and m.velocity]
        assert notes_a == notes_c, (notes_a, notes_c)
    finally:
        os.unlink(path)
    print("test_roundtrip OK")


def test_parse_error():
    try:
        text_to_midi("@tempo 120\n[T]\n@channel 0\nZ4 q\n")
    except ParseError as e:
        assert e.line_no is not None
        print("test_parse_error OK")
        return
    raise AssertionError("expected ParseError")


def test_drum_channel():
    text = """\
@tempo 120
[Drums]
@channel 9
@program 0
C2 q D2 q E2 q F2 q
"""
    mf = text_to_midi(text)
    on = [m for m in mf.tracks[1] if m.type == "note_on" and m.velocity > 0]
    assert all(m.channel == 9 for m in on)
    print("test_drum_channel OK")


if __name__ == "__main__":
    test_pitch()
    test_duration()
    test_simple_v2()
    test_chord_and_rest()
    test_tie()
    test_legacy()
    test_roundtrip()
    test_parse_error()
    test_drum_channel()
    print("\nALL TESTS PASSED")
