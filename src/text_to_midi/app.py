"""Clean dark minimalistic GUI for text \u2194 MIDI conversion.

Uses ``customtkinter`` for a modern look. Falls back gracefully if MIDI
output cannot be written (file is left untouched, error shown in status bar).
"""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox

try:
    import customtkinter as ctk
except ImportError:  # pragma: no cover - hard requirement
    print("customtkinter is required.  pip install customtkinter", file=sys.stderr)
    raise

import mido

from . import text_to_midi, midi_to_text, ParseError
from .prompts import CHATGPT_PROMPT


# --- Theme ----------------------------------------------------------------

BG       = "#101114"
PANEL    = "#161821"
PANEL_HI = "#1d2030"
INK      = "#e8ecf2"
INK_DIM  = "#7a8294"
ACCENT   = "#7c9cff"
ERROR    = "#ff6b6b"
OK       = "#5ad19a"
MONO     = ("JetBrains Mono", "Menlo", "Consolas", "Courier New")

EXAMPLE = """\
@tempo 110
@time 4/4
@key C
@ppq 480

[Piano]
@channel 0
@program 0          ; Acoustic Grand Piano
@volume 100
C4 q   D4 q   E4 q   F4 q
G4 h           (C4 E4 G4) h
r q    B3 e   C4 e   D4 h

[Strings]
@channel 1
@program 48         ; String Ensemble 1
@volume 85
C3 w
G3 w
"""


# --------------------------------------------------------------------------


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")
        self._configure_window()
        self._build_ui()
        self.text.insert("1.0", EXAMPLE)
        self._set_status("Ready", OK)

    # ---- layout ---------------------------------------------------------

    def _configure_window(self) -> None:
        self.title("Text \u2194 MIDI")
        self.geometry("1100x720")
        self.minsize(720, 480)
        self.configure(fg_color=BG)
        # one main column; toolbar + editor + status
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

    def _build_ui(self) -> None:
        self._build_toolbar()
        self._build_editor()
        self._build_statusbar()

    def _build_toolbar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0, height=56)
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_columnconfigure(99, weight=1)

        title = ctk.CTkLabel(bar, text="Text \u2194 MIDI",
                             font=("Inter", 16, "bold"),
                             text_color=INK)
        title.grid(row=0, column=0, padx=(18, 24), pady=12, sticky="w")

        def _btn(col: int, label: str, command, *, primary: bool = False) -> ctk.CTkButton:
            kw = dict(
                width=132, height=32, corner_radius=8,
                font=("Inter", 12, "bold" if primary else "normal"),
                fg_color=ACCENT if primary else PANEL_HI,
                hover_color="#9ab0ff" if primary else "#272b3d",
                text_color="#0a0c14" if primary else INK,
                border_width=0,
            )
            b = ctk.CTkButton(bar, text=label, command=command, **kw)
            b.grid(row=0, column=col, padx=4, pady=12)
            return b

        _btn(1, "Open .txt",      self._open_text)
        _btn(2, "Open .mid",      self._open_midi)
        _btn(3, "Load example",   self._load_example)
        _btn(4, "Copy prompt",    self._copy_prompt)
        # right-aligned actions
        spacer = ctk.CTkLabel(bar, text="", fg_color=PANEL)
        spacer.grid(row=0, column=99, sticky="ew")
        _btn(100, "MIDI \u2192 text",  self._midi_to_text_action)
        _btn(101, "Save .mid",      self._save_midi, primary=True)

    def _build_editor(self) -> None:
        wrapper = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        wrapper.grid(row=1, column=0, sticky="nsew", padx=18, pady=(14, 6))
        wrapper.grid_rowconfigure(0, weight=1)
        wrapper.grid_columnconfigure(0, weight=1)

        self.text = ctk.CTkTextbox(
            wrapper,
            fg_color=PANEL,
            text_color=INK,
            border_width=0,
            corner_radius=12,
            font=(MONO[0], 13),
            wrap="none",
            undo=True,
        )
        self.text.grid(row=0, column=0, sticky="nsew")
        # IMPORTANT: no character limit. The original v1 was perceived as
        # "limited" mostly because the format itself was wasteful. There is
        # zero cap here.

    def _build_statusbar(self) -> None:
        self.status = ctk.CTkLabel(
            self, text="", anchor="w",
            font=(MONO[0], 11), text_color=INK_DIM,
            fg_color=PANEL, corner_radius=0, height=28,
        )
        self.status.grid(row=2, column=0, sticky="ew")

    # ---- actions --------------------------------------------------------

    def _set_status(self, msg: str, color: str = INK_DIM) -> None:
        self.status.configure(text=f"  {msg}", text_color=color)

    def _open_text(self) -> None:
        path = filedialog.askopenfilename(
            title="Open text file",
            filetypes=[("Text", "*.txt *.md"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            data = Path(path).read_text(encoding="utf-8")
        except OSError as e:
            self._set_status(f"Open failed: {e}", ERROR)
            return
        self.text.delete("1.0", "end")
        self.text.insert("1.0", data)
        self._set_status(f"Loaded {os.path.basename(path)}", OK)

    def _open_midi(self) -> None:
        path = filedialog.askopenfilename(
            title="Open MIDI file",
            filetypes=[("MIDI", "*.mid *.midi"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            mf = mido.MidiFile(path)
            text = midi_to_text(mf)
        except (OSError, ValueError, IOError) as e:
            self._set_status(f"Read failed: {e}", ERROR)
            return
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self._set_status(f"Imported {os.path.basename(path)}", OK)

    def _load_example(self) -> None:
        self.text.delete("1.0", "end")
        self.text.insert("1.0", EXAMPLE)
        self._set_status("Example loaded", OK)

    def _copy_prompt(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(CHATGPT_PROMPT)
        self.update()
        self._set_status("ChatGPT prompt copied to clipboard", OK)

    def _save_midi(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save MIDI file",
            defaultextension=".mid",
            filetypes=[("MIDI", "*.mid")],
        )
        if not path:
            return
        if not path.lower().endswith((".mid", ".midi")):
            path += ".mid"
        body = self.text.get("1.0", "end")
        try:
            mf = text_to_midi(body)
            mf.save(path)
        except ParseError as e:
            self._set_status(str(e), ERROR)
            return
        except (OSError, ValueError) as e:
            self._set_status(f"Save failed: {e}", ERROR)
            traceback.print_exc()
            return
        n_tracks = len(mf.tracks)
        n_notes = sum(1 for tr in mf.tracks for m in tr if m.type == "note_on" and m.velocity)
        self._set_status(
            f"Saved {os.path.basename(path)} \u2014 SMF type {mf.type}, "
            f"{n_tracks} tracks, {n_notes} notes",
            OK,
        )

    def _midi_to_text_action(self) -> None:
        """In-place: replace the editor with v2 text from a chosen MIDI file."""
        self._open_midi()


def main() -> None:
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
