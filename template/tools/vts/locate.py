"""Find the VTube Studio install folder:  python3 tools/vts/locate.py

find_vts() -> Path of the "VTube Studio" folder (the one holding "VTube Studio.exe"), or None.
Order: $VTS_DIR, then every Steam library listed in libraryfolders.vdf
(steamapps/common/VTube Studio).
"""
import os
import re
from pathlib import Path

STEAM_ROOTS = [
    "~/.local/share/Steam",
    "~/.steam/steam",
    "~/.var/app/com.valvesoftware.Steam/.local/share/Steam",
    "C:/Program Files (x86)/Steam",
    "C:/Program Files/Steam",
]
GAME = "VTube Studio"


def steam_roots():
    """Existing Steam root folders (deduplicated by real path)."""
    seen, out = set(), []
    for r in STEAM_ROOTS:
        p = Path(r).expanduser()
        if p.is_dir() and p.resolve() not in seen:
            seen.add(p.resolve())
            out.append(p)
    return out


def steam_libraries():
    """Every Steam library folder (the ones containing steamapps/), roots included."""
    libs = []
    for root in steam_roots():
        cands = [root]
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            text = vdf.read_text(errors="replace")
            cands += [Path(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', text)]
        for c in cands:
            if (c / "steamapps").is_dir() and c.resolve() not in {x.resolve() for x in libs}:
                libs.append(c)
    return libs


def find_vts():
    env = os.environ.get("VTS_DIR")
    if env:
        p = Path(env).expanduser()
        return p if p.is_dir() else None
    for lib in steam_libraries():
        p = lib / "steamapps" / "common" / GAME
        if (p / f"{GAME}.exe").is_file():       # skips leftover stub folders from uninstalls
            return p
    return None


if __name__ == "__main__":
    print(find_vts() or "VTube Studio not found (set VTS_DIR)")
