# Text to MIDI 2.0

A modern, token-efficient text ⇄ MIDI converter designed to work well with LLMs
(ChatGPT, Claude, local models, …). Successor to
[`potkolainen/text-to-midi`](https://github.com/potkolainen/text-to-midi).

## Why a rewrite?

The original `MIDIconverter.py` had three real problems:

1. **MIDI length felt "limited"** — not by the script, but by the format.
   It used the raw `mido` event format (`note_on` + `note_off` pair per note),
   which burns LLM output tokens *fast*. ChatGPT runs out of response budget
   long before the song is over.
2. **SMF Type 0 only** — one track, no channels, no instruments. A full
   composition could not be expressed.
3. **The UI was rough** — black/grey Tk widgets, no theming.

This rewrite addresses each point:

| Problem | Fix |
| --- | --- |
| LLM token waste | Compact note-list format (`C4 q`, chords, rests, dotted, ties) — ~5× denser than the old event format |
| Single track | Native **SMF Type 1** with per-track channel, GM program, volume, pan |
| Bad UI | Clean dark minimalist GUI (`customtkinter`) |
| Hard to share | **Google Colab notebook** included — no install needed |
| One-way only | **MIDI → text** reverse converter, for round-tripping into the LLM |

## Install

```bash
pip install -e .                # installs the `text_to_midi` package + deps
python -m text_to_midi          # launch GUI
```

> Plain `pip install -r requirements.txt` only pulls dependencies — the
> package itself still needs `pip install -e .` (or `pip install .`) so
> `python -m text_to_midi` can find it.

Or open [`notebooks/text_to_midi.ipynb`](notebooks/text_to_midi.ipynb) on
Google Colab — no local Python needed.

## The text format (v2)

Designed to be obvious to read and cheap in tokens.

```
@tempo 120
@time 4/4
@key C
@ppq 480

[Piano]
@channel 0
@program 0          ; GM: Acoustic Grand Piano
@volume 100
@pan 64
C4 q   D4 q   E4 q   F4 q
G4 h           (C4 E4 G4) h
r q    B3 e   C4 e   D4 h

[Strings]
@channel 1
@program 48         ; GM: String Ensemble 1
C3 w
G3 w
```

### Tokens

| Token | Meaning |
| --- | --- |
| `@tempo N` | Tempo in BPM (global or per-track) |
| `@time N/D` | Time signature |
| `@key NAME` | Key signature, e.g. `C`, `Gm`, `F#`, `Bbm` |
| `@ppq N` | Ticks per quarter note (default 480) |
| `[Name]` | Start a new track |
| `@channel 0..15` | MIDI channel for this track (9 = drums) |
| `@program 0..127` | GM program (instrument) |
| `@volume 0..127` | CC7 |
| `@pan 0..127` | CC10 (64 = centre) |
| `C4 q` | Note + duration |
| `(C4 E4 G4) q` | Chord |
| `r q` | Rest |
| `C4 q v90` | Note with velocity 90 (default 80) |
| `C4 q.` | Dotted (×1.5) |
| `C4 q3` | Triplet (×2/3) |
| `C4 q~ C4 q` | Tie (notes joined) |
| `; comment` or `# comment` | Ignored |

### Durations

`w` whole · `h` half · `q` quarter · `e` eighth · `s` sixteenth · `t` 32nd.

### Pitch

Scientific pitch notation: `C4` is middle C. Sharps `C#4`, flats `Db4`.

### Backward compatibility

The original `note_on` / `note_off` / `control_change` event format from
v1 is still parsed (auto-detected), so old prompts keep working.

## CLI

```bash
python -m text_to_midi.cli  text  song.txt  song.mid
python -m text_to_midi.cli  midi  song.mid  song.txt
```

## ChatGPT prompt

A ready-to-paste prompt that teaches the model the format and the SMF Type 1
rules lives in [`PROMPT.md`](PROMPT.md).

## License

MIT.
