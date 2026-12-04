"""GEF <-> kitty integration.

This is the kitty counterpart to GEF's built-in ``tmux-setup`` command. GEF
renders its context by writing to a pty when ``context.redirect`` points at a
``/dev/pts/N`` device (see ``bufferize`` in gef.py). tmux hands such a pty to
GEF via ``#{pane_tty}``; kitty's remote control does not expose it, so the
helper window reports its own tty instead.

Usage:
    kitty-setup        # or the `gef-kitty` alias

Requires kitty remote control (``allow_remote_control`` plus a reachable
``KITTY_LISTEN_ON``, both inherited from the kitty window running GDB).
"""

from __future__ import annotations

import atexit
import os
import pathlib
import shlex
import shutil
import subprocess
import tempfile
import time
from typing import TYPE_CHECKING, ClassVar

import gdb

if TYPE_CHECKING:
    from gef import *


@register
class GefKittySetupCommand(GenericCommand):
    """Setup a comfortable kitty debugging environment using kitty remote control.

    Opens a window docked to the right of the current kitty window, discovers
    the pty backing it, and redirects GEF's context there.
    """

    _cmdline_ = "kitty-setup"
    _syntax_ = _cmdline_
    _aliases_: ClassVar[list[str]] = ["gef-kitty"]

    def __init__(self) -> None:
        super().__init__()

    def do_invoke(self, argv: list[str]) -> None:
        if not os.getenv("KITTY_WINDOW_ID") or not os.getenv("KITTY_LISTEN_ON"):
            warn("Not in a kitty session with remote control enabled")
            return

        try:
            self.kitty_setup()
        except Exception as e:  # noqa: BLE001 - surface setup failures to the user
            err(f"kitty-setup failed: {e}")
        return

    def kitty_setup(self) -> None:
        kitty = str(which("kitty"))

        tmpdir = tempfile.mkdtemp(prefix="gef-kitty-")
        ttyfile = pathlib.Path(tmpdir) / "tty"
        pty = ""

        try:
            window_id = subprocess.check_output(
                [
                    kitty,
                    "@",
                    "launch",
                    "--keep-focus",
                    "--type=window-dock",
                    "--dock-edge=right",
                    "--dock-size=50%",
                    "--title=GEF context",
                    "sh",
                    "-c",
                    f"tty > {shlex.quote(str(ttyfile))}; exec sleep infinity",
                ],
                text=True,
            ).strip()

            atexit.register(self._close_window, kitty, window_id)

            # `kitty @ launch` does not report the pty; ask the child for it.
            for _ in range(100):
                if ttyfile.exists():
                    pty = ttyfile.read_text().strip()
                    if pty:
                        break
                time.sleep(0.02)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

        if not pty.startswith("/dev/pts/") or not os.access(pty, os.W_OK):
            err(f"No usable pty for kitty window {window_id} (got {pty!r})")
            self._close_window(kitty, window_id)
            return

        ok(f"kitty window {window_id} ready, redirecting context to '{pty}'")
        gdb.execute(f"gef config context.redirect {pty}")
        ok("Done!")
        return

    @staticmethod
    def _close_window(kitty: str, window_id: str) -> None:
        subprocess.run(
            [kitty, "@", "close-window", "--match", f"id:{window_id}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
