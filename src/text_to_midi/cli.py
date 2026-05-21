"""Command-line interface.

Usage:
    python -m text_to_midi.cli text  input.txt  output.mid
    python -m text_to_midi.cli midi  input.mid  output.txt
"""
from __future__ import annotations

import sys
from pathlib import Path

import mido

from . import text_to_midi, midi_to_text, ParseError


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 3 or argv[0] not in ("text", "midi"):
        print(__doc__, file=sys.stderr)
        return 2

    mode, src, dst = argv
    src_p, dst_p = Path(src), Path(dst)

    try:
        if mode == "text":
            mf = text_to_midi(src_p.read_text(encoding="utf-8"))
            mf.save(str(dst_p))
        else:
            text = midi_to_text(mido.MidiFile(str(src_p)))
            dst_p.write_text(text, encoding="utf-8")
    except ParseError as e:
        print(f"parse error: {e}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(f"wrote {dst_p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
