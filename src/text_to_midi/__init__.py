"""Text \u2194 MIDI converter v2.

Public API:
    text_to_midi(text) -> mido.MidiFile
    midi_to_text(midi) -> str
"""
from .parser import text_to_midi, ParseError
from .midi_to_text import midi_to_text

__all__ = ["text_to_midi", "midi_to_text", "ParseError"]
__version__ = "2.0.0"
