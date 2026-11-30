"""Colors: ~/.config/ttyfetch/theme.json, else ttyamp's theme.json, else Kanagawa.

A theme switcher can write either file; ttyfetch follows it on every run.
Hex colors without "#": bg fg muted inactive surface a1 a2 green yellow red sel name
"""

import json
import os
from pathlib import Path

_cfg = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
CANDIDATES = [_cfg / "ttyfetch" / "theme.json", _cfg / "ttyamp" / "theme.json"]

DEFAULT = {
    "name": "Kanagawa", "bg": "1f1f28", "fg": "dcd7ba", "muted": "727169",
    "inactive": "363646", "surface": "2a2a37", "a1": "7e9cd8", "a2": "957fb8",
    "green": "98bb6c", "yellow": "e6c384", "red": "e46876", "sel": "2d4f67",
}


def load() -> dict:
    for path in CANDIDATES:
        try:
            return {**DEFAULT, **json.loads(path.read_text())}
        except (OSError, ValueError):
            continue
    return dict(DEFAULT)
