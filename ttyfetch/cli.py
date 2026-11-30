"""ttyfetch: system info with a text-art logo, theme colors,
progress-style bars and what is playing (MPRIS). Pairs with ttyamp. No personal info: no user, hostname,
machine model, monitors or IP.

Usage: ttyfetch [--logo cover|ubuntu|ubuntu-bare|hyprland|none|PATH] [--style STYLE] [--cycle] [--live]
Config: ~/.config/ttyfetch/config.toml  (logo = "cover", style = "")
"""

import argparse
import hashlib
import io
import os
import platform
import re
import shutil
import subprocess
import time
import tomllib
import urllib.request
from pathlib import Path

from PIL import Image, ImageChops
from rich.console import Console
from rich.text import Text

from ttyfetch import art as cover
from ttyfetch import palette as theme
from ttyfetch.textfit import clean

CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ttyfetch"
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ttyfetch" / "config.toml"
UBUNTU_ICON = Path("/usr/share/icons/hicolor/256x256/apps/ubuntu-initial-setup.png")
LOGOS = ["cover", "ubuntu", "ubuntu-bare", "hyprland", "none"]   # --cycle order; any image path also works
TERMINALS = {"alacritty", "kitty", "foot", "wezterm-gui", "wezterm", "ghostty", "gnome-terminal-",
             "konsole", "xterm", "st", "urxvt", "tilix", "terminator", "warp"}
INFO_MAX = 54


# ── System info ────────────────────────────────────────────────
def run(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def os_name() -> str:
    try:
        info = dict(re.findall(r'^(\w+)="?([^"\n]*)"?', Path("/etc/os-release").read_text(), re.M))
        return f"{info.get('NAME', 'Linux')} {info.get('VERSION_ID', '')}".strip()
    except OSError:
        return platform.system()


def kernel() -> str:
    return re.sub(r"-(generic|amd64|arch\d*|lts)$", "", platform.release())


def wm() -> str:
    m = re.search(r"Hyprland\s+v?(\S+)", run("hyprctl", "version"))
    if m:
        return f"Hyprland {m.group(1)}"
    return os.environ.get("XDG_CURRENT_DESKTOP", "") or os.environ.get("DESKTOP_SESSION", "")


def terminal() -> str:
    if os.environ.get("TERM_PROGRAM"):
        return os.environ["TERM_PROGRAM"]
    pid = os.getppid()
    for _ in range(12):
        try:
            name = Path(f"/proc/{pid}/comm").read_text().strip()
            if name in TERMINALS or name.rstrip("-") in TERMINALS:
                return name.rstrip("-").replace("-gui", "")
            pid = int(Path(f"/proc/{pid}/stat").read_text().split(")")[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
        if pid <= 1:
            break
    return os.environ.get("TERM", "")


def shell() -> str:
    sh = os.path.basename(os.environ.get("SHELL", "sh"))
    m = re.search(r"(\d+\.\d+(?:\.\d+)?)", run(sh, "--version").splitlines()[0] if run(sh, "--version") else "")
    return f"{sh} {m.group(1)}" if m else sh


def packages() -> tuple[int, str]:
    counts = {}
    try:
        counts["dpkg"] = Path("/var/lib/dpkg/status").read_text(errors="replace").count("Status: install ok installed")
    except OSError:
        pass
    if shutil.which("snap"):
        counts["snap"] = max(0, len(run("snap", "list").splitlines()) - 1)
    if shutil.which("flatpak"):
        counts["flatpak"] = len(run("flatpak", "list", "--app").splitlines())
    counts = {k: v for k, v in counts.items() if v}
    return sum(counts.values()), " · ".join(f"{k} {v}" for k, v in counts.items())


def uptime() -> str:
    try:
        s = int(float(Path("/proc/uptime").read_text().split()[0]))
    except OSError:
        return ""
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    return " ".join(p for p in (f"{d}d" if d else "", f"{h}h" if h else "", f"{m}m") if p)


def cpu() -> str:
    try:
        name = re.search(r"model name\s*:\s*(.+)", Path("/proc/cpuinfo").read_text()).group(1)
    except (OSError, AttributeError):
        name = platform.processor()
    name = re.sub(r"\((R|TM)\)|CPU|Processor|with Radeon.*|@.*|\d+-Core", "", name)
    return f"{' '.join(name.split())} · {os.cpu_count()} threads"


def gpu() -> str:
    names = []
    for line in run("lspci").splitlines():
        if re.search(r"VGA compatible|3D controller|Display controller", line):
            brackets = re.findall(r"\[([^\]]+)\]", line)
            names.append((("NVIDIA" in line or "Radeon RX" in line), brackets[-1] if brackets else line.split(": ", 1)[-1]))
    names.sort(key=lambda n: not n[0])          # discrete first
    return names[0][1] if names else ""


def memory() -> tuple[float, float]:
    info = dict(re.findall(r"(\w+):\s+(\d+)", Path("/proc/meminfo").read_text()))
    total, avail = int(info["MemTotal"]) / 1048576, int(info["MemAvailable"]) / 1048576
    return total - avail, total


def disk() -> tuple[float, float]:
    u = shutil.disk_usage("/")
    return u.used / 1024 ** 3, u.total / 1024 ** 3


def now_playing() -> dict | None:
    fmt = "{{status}}\t{{title}}\t{{artist}}\t{{album}}\t{{mpris:artUrl}}\t{{position}}\t{{mpris:length}}"
    out = run("playerctl", "-p", "spotify", "metadata", "--format", fmt)
    parts = out.split("\t")
    if len(parts) != 7 or not parts[1]:
        return None
    status, title, artist, album, art, pos, length = parts
    to_s = lambda v: int(v) / 1e6 if v.isdigit() else 0.0
    return {"playing": status == "Playing", "title": title, "artist": artist, "album": album,
            "art": art, "pos": to_s(pos), "length": to_s(length)}


# ── Logo ───────────────────────────────────────────────────────
def download(url: str, timeout: float = 5) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "ttyfetch"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def cached_cover(url: str) -> Image.Image | None:
    """Album cover of what is playing, cached by URL (ttyamp's cache is reused)."""
    if not url:
        return None
    name = hashlib.sha1(url.encode()).hexdigest() + ".jpg"
    shared = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ttyamp" / "covers" / name
    path = shared if shared.exists() else CACHE / "covers" / name
    try:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(download(url, 3))
        return Image.open(io.BytesIO(path.read_bytes())).convert("RGB")
    except Exception:
        return None


def flatten(img: Image.Image, bg: str) -> Image.Image:
    """Transparent logos over the theme background."""
    img = img.convert("RGBA")
    base = Image.new("RGBA", img.size, "#" + bg)
    base.alpha_composite(img)
    return base.convert("RGB")


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def luminance(rgb: tuple[int, int, int]) -> float:
    def ch(v: int) -> float:
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: tuple, b: tuple) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _to_oklab(rgb):
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in rgb)
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def _from_oklab(lab):
    L, a, b = lab
    l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
           -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
           -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)
    def enc(v):
        v = max(0.0, min(1.0, v))
        return round(255 * (v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055))
    return tuple(enc(v) for v in rgb)


def mix(c1, c2, t: float):
    """Mix two colors in OkLab, like Hyprland does for its border gradients."""
    a, b = _to_oklab(c1), _to_oklab(c2)
    return _from_oklab(tuple(x + (y - x) * t for x, y in zip(a, b)))


def border_gradient(size: tuple[int, int], pal: dict) -> Image.Image:
    """The Hyprland active-border gradient: a1 to a2 at 45 degrees
    (col.active_border = rgb(a1) rgb(a2) 45deg), from bottom left to top right."""
    w, h = size
    c1, c2 = hex_rgb(pal["a1"]), hex_rgb(pal["a2"])
    small = Image.new("RGB", (64, 64))
    px = small.load()
    for y in range(64):
        for x in range(64):
            t = (x + (63 - y)) / 126            # 0 at bottom left, 1 at top right
            px[x, y] = mix(c1, c2, t)
    return small.resize((w, h), Image.BILINEAR)


def mid_color(pal: dict) -> tuple[int, int, int]:
    return mix(hex_rgb(pal["a1"]), hex_rgb(pal["a2"]), 0.5)


def themed_ubuntu(pal: dict, tile: bool = True) -> Image.Image | None:
    """The Ubuntu icon in theme colors, like the original (orange tile, white
    symbol): the tile with the window-border gradient and the symbol in the text
    or background color, whichever reads better. Without the tile, the symbol
    alone with the gradient."""
    try:
        img = Image.open(UBUNTU_ICON).convert("RGBA")
    except OSError:
        return None
    bg, fg, mid = hex_rgb(pal["bg"]), hex_rgb(pal["fg"]), mid_color(pal)
    on_tile = fg if contrast(fg, mid) >= contrast(bg, mid) else bg
    grad = border_gradient(img.size, pal)
    alpha = img.getchannel("A")
    # the symbol is white: its weakest channel is high, unlike the orange tile and its edge
    rgb = img.convert("RGB")
    r, g, b = rgb.split()
    weakest = ImageChops.darker(ImageChops.darker(r, g), b)
    symbol = weakest.point(lambda v: max(0, min(255, (v - 150) * 255 // 90)))   # tile → 0, symbol → 255
    base = Image.new("RGB", img.size, bg)
    if tile:
        base.paste(grad, mask=alpha)
    sym_mask = Image.composite(symbol, Image.new("L", img.size, 0), alpha)
    base.paste(Image.new("RGB", img.size, on_tile) if tile else grad, mask=sym_mask)
    if not tile:   # no tile: crop to the symbol
        box = sym_mask.point(lambda v: 255 if v > 60 else 0).getbbox()
        if box:
            m = max(box[2] - box[0], box[3] - box[1]) // 7
            base = base.crop((box[0] - m, box[1] - m, box[2] + m, box[3] + m))
    return base


HYPR_SVG = "https://raw.githubusercontent.com/hyprwm/Hyprland/main/assets/logo/header.svg"


def hyprland_mask() -> Image.Image | None:
    """Shape of the Hyprland drop, as a mask. The logo is not free to redistribute
    (all rights reserved), so it is downloaded from the official repo on first use
    and only kept in the local cache. Rendering the SVG needs headless Chrome/Chromium."""
    mask_path = CACHE / "hyprland-mask.png"
    if mask_path.exists():
        return Image.open(mask_path).convert("L")
    browser = next((b for b in ("google-chrome", "chromium", "chromium-browser") if shutil.which(b)), None)
    if not browser:
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    try:
        svg = CACHE / "hyprland-header.svg"
        if not svg.exists():
            svg.write_bytes(download(HYPR_SVG, 10))
        html = CACHE / "hyprland.html"
        html.write_text(f'<html><body style="margin:0;background:#fff"><img src="{svg.name}" '
                        'style="width:1006px;height:347px"></body></html>')
        png = CACHE / "hyprland-render.png"
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                        "--window-size=1006,347", f"--screenshot={png}", html.as_uri()],
                       capture_output=True, timeout=60)
        img = Image.open(png).convert("RGB")
    except Exception:
        return None
    # the drop is the left part; the logo is cyan/blue on white, so 255 - red is its shape
    left = img.crop((0, 0, img.width * 32 // 100, img.height))
    mask = left.getchannel("R").point(lambda v: 255 - v)
    box = mask.point(lambda v: 255 if v > 60 else 0).getbbox()
    if box:
        mask = mask.crop(box)
    side = max(mask.size) * 125 // 100                     # square canvas with a margin
    canvas = Image.new("L", (side, side), 0)
    canvas.paste(mask, ((side - mask.width) // 2, (side - mask.height) // 2))
    canvas.save(mask_path)
    for f in ("hyprland.html", "hyprland-render.png"):
        (CACHE / f).unlink(missing_ok=True)
    return canvas


def themed_hyprland(pal: dict) -> Image.Image | None:
    """The Hyprland drop with the window-border gradient (a1 to a2, 45 degrees)."""
    mask = hyprland_mask()
    if mask is None:
        return None
    bg = hex_rgb(pal["bg"])
    grad = border_gradient(mask.size, pal)
    base = Image.new("RGB", mask.size, bg)
    base.paste(grad, mask=mask)
    return base


def logo_image(kind: str, playing: dict | None, pal: dict) -> Image.Image | None:
    if kind == "none":
        return None
    if kind == "cover":
        img = cached_cover(playing["art"]) if playing else None
        return img or logo_image("ubuntu", None, pal)
    if kind == "ubuntu":
        return themed_ubuntu(pal, tile=True)
    if kind == "ubuntu-bare":
        return themed_ubuntu(pal, tile=False)
    if kind == "hyprland":
        return themed_hyprland(pal) or themed_ubuntu(pal, tile=True)
    try:
        return flatten(Image.open(Path(os.path.expanduser(kind))), pal["bg"])
    except OSError:
        return None


# ── Rendering ──────────────────────────────────────────────────
def bar(width: int, frac: float, fill: str, empty: str) -> Text:
    done = round(width * max(0.0, min(frac, 1.0)))
    return Text("━" * done, fill) + Text("─" * (width - done), empty)


def fmt_time(s: float) -> str:
    s = int(s)
    return f"{s // 60}:{s % 60:02d}"


def gather_static() -> dict:
    """Things that do not change while ttyfetch runs (packages is the slow one)."""
    total, detail = packages()
    return {"os": os_name(), "kernel": kernel(), "wm": wm(), "term": terminal(), "shell": shell(),
            "pkgs": total, "pkgs_detail": detail, "cpu": cpu(), "gpu": gpu()}


def info_sections(width: int, c, st: dict, playing: dict | None, theme_name: str, compact: bool) -> list[list[Text]]:
    """Blocks of lines: title, system, hardware, now playing (and the palette)."""
    key_w = 8
    val_w = max(10, width - key_w)

    def row(key: str, value: Text | str, style: str = "") -> Text:
        t = Text(f"{key:<{key_w}}", f"{c('a1')}")
        v = value if isinstance(value, Text) else Text(clean(str(value)), style or c("fg"))
        v.truncate(val_w, overflow="ellipsis")
        return t + v

    def header(name: str) -> Text:
        t = Text(name, f"bold {c('a2')}") + Text(" ")
        return t + Text("─" * max(0, width - len(name) - 1), c("inactive"))

    used_m, total_m = memory()
    used_d, total_d = disk()
    bw = min(14, max(6, val_w - 18))

    title = Text("ttyfetch", f"bold {c('fg')}") + Text(f"  ·  {theme_name}", c("muted"))
    title.truncate(width, overflow="ellipsis")
    blocks = [[title],
              [header("system"),
               row("os", st["os"]), row("kernel", st["kernel"]), row("wm", st["wm"]),
               row("term", st["term"]), row("shell", st["shell"]),
               row("pkgs", Text(str(st["pkgs"]), c("fg")) + Text(f"  {st['pkgs_detail']}", c("muted"))),
               row("uptime", uptime())],
              [header("hardware"),
               row("cpu", st["cpu"]), row("gpu", st["gpu"]),
               row("ram", bar(bw, used_m / total_m, c("a1"), c("inactive")) + Text(f"  {used_m:.1f} / {total_m:.1f} GiB", c("muted"))),
               row("disk", bar(bw, used_d / total_d, c("a1"), c("inactive")) + Text(f"  {used_d:.0f} / {total_d:.0f} GiB", c("muted")))]]
    if playing:
        icon = Text("‖ " if playing["playing"] else "▶ ", f"bold {c('green') if playing['playing'] else c('yellow')}")
        times = f"  {fmt_time(playing['pos'])} / {fmt_time(playing['length'])}"
        prog = bar(max(6, width - len(times) - 2), playing["pos"] / playing["length"] if playing["length"] else 0,
                   c("a1"), c("inactive"))
        np_title = icon + Text(clean(playing["title"]), f"bold {c('fg')}")
        sub = Text("  " + clean(f"{playing['artist']} — {playing['album']}"), c("a1"))
        for t in (np_title, sub):
            t.truncate(width, overflow="ellipsis")
        blocks.append([header("now playing"), np_title, sub, Text("  ") + prog + Text(times, c("muted"))])
    if not compact:
        dots = Text("")
        for k in ("fg", "a1", "a2", "green", "yellow", "red", "muted", "inactive"):
            dots += Text("● ", c(k))
        blocks.append([dots])
    return blocks


def stack(blocks: list[list[Text]], compact: bool) -> list[Text]:
    out: list[Text] = []
    for i, b in enumerate(blocks):
        if i and not compact:
            out.append(Text(""))
        out += b
    return out


def info_block(avail_w: int, avail_h: int, c, st, playing, theme_name) -> tuple[list[Text], int]:
    """Info lines that fit avail_w x avail_h: one column, compact, or two columns."""
    w1 = max(10, min(INFO_MAX, avail_w))
    for compact in (False, True):
        lines = stack(info_sections(w1, c, st, playing, theme_name, compact), compact)
        if len(lines) <= avail_h:
            return lines, w1
    col_w = min(INFO_MAX, (avail_w - GAP) // 2)
    if col_w >= INFO_MIN:                      # wide and short: two columns
        for compact in (False, True):
            blocks = info_sections(col_w, c, st, playing, theme_name, compact)
            left, right = [blocks[0], blocks[1]], blocks[2:]
            a, b = stack(left, compact), stack(right, compact)
            if max(len(a), len(b)) <= avail_h or compact:
                rows = []
                for i in range(max(len(a), len(b))):
                    r = (a[i].copy() if i < len(a) else Text(""))
                    r.pad_right(col_w - r.cell_len)
                    r.append(" " * GAP)
                    if i < len(b):
                        r.append_text(b[i])
                    rows.append(r)
                return rows[:avail_h], col_w * 2 + GAP
    return lines[:avail_h], w1


INFO_MIN = 34     # narrowest useful info column
GAP = 4           # space between logo and info
PAD = 2           # left margin


def render(w: int, h: int, c, st: dict, playing: dict | None, img, style: str, theme_name: str,
           fill: bool) -> Text:
    """Lay out logo + info for a w x h window, like ttyamp's player panel: the logo
    goes left or on top, whichever makes it bigger, and everything fits the window.
    fill: use the whole window (live mode) instead of hugging the info block."""
    ink, acc = c("inactive"), c("a1")
    inner = w - PAD * 2

    # candidate 1: logo on the left
    side_cols = 0
    if img is not None:
        guess, _ = info_block(max(INFO_MIN, inner // 2), h, c, st, playing, theme_name)
        side_rows = h if fill else len(guess)
        side_cols = min(side_rows * 2, inner - GAP - INFO_MIN)
        side_cols -= side_cols % 2
    # candidate 2: logo on top
    top_cols = 0
    if img is not None:
        stacked, _ = info_block(inner, h, c, st, playing, theme_name)
        top_rows = h - len(stacked) - 1
        top_cols = min(inner, top_rows * 2, 999 if fill else len(stacked) * 2)
        top_cols -= top_cols % 2

    rows: list[Text] = []
    if img is not None and side_cols >= 12 and side_cols >= top_cols:
        art = list(cover.render(img, side_cols, side_cols // 2, ink, style, acc).split("\n"))
        size = art[0].cell_len
        info, info_w = info_block(inner - GAP - size, h, c, st, playing, theme_name)
        a_top = max(0, (len(info) - len(art)) // 2)
        i_top = max(0, (len(art) - len(info)) // 2)
        for i in range(max(len(art) + a_top, len(info) + i_top)):
            r = Text()
            j = i - a_top
            r.append_text(art[j] if 0 <= j < len(art) else Text(" " * size))
            r.append(" " * GAP)
            k = i - i_top
            if 0 <= k < len(info):
                r.append_text(info[k])
            rows.append(r)
        block_w = size + GAP + info_w
    elif img is not None and top_cols >= 12:
        art = list(cover.render(img, top_cols, top_cols // 2, ink, style, acc).split("\n"))
        info, info_w = info_block(inner, h - len(art) - 1, c, st, playing, theme_name)
        rows = art + [Text("")] + info
        block_w = max(art[0].cell_len, info_w)
    else:
        rows, block_w = info_block(inner, h, c, st, playing, theme_name)

    rows = rows[:h]
    left = " " * (max(PAD, (w - block_w) // 2) if fill else PAD)
    out = Text(no_wrap=True, overflow="crop")
    if fill:
        out.append("\n" * max(0, (h - len(rows)) // 2))
    for i, r in enumerate(rows):
        out.append(left)
        out.append_text(r)
        if i < len(rows) - 1:
            out.append("\n")
    return out


def ttyamp_cover_style() -> str:
    """Use ttyamp's cover style when ttyamp is configured, so both match."""
    path = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ttyamp" / "config.toml"
    try:
        style = tomllib.loads(path.read_text()).get("cover_style", "halfblocks")
    except (OSError, tomllib.TOMLDecodeError):
        style = "halfblocks"
    return style if style in cover.STYLES else "halfblocks"


def load_config() -> dict:
    try:
        return tomllib.loads(CONFIG.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def save_config(cfg: dict) -> None:
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(f'{k} = "{v}"' for k, v in cfg.items())
    CONFIG.write_text("# ttyfetch settings\n# logo: cover | ubuntu | ubuntu-bare | hyprland | none | /path/to/image\n"
                      "# style: halfblocks | pixels | ascii | ascii-color | braille | braille-color (empty = ttyamp's)\n" + body + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(prog="ttyfetch", description="System info with a text-art logo.")
    ap.add_argument("--logo", help="cover | ubuntu | ubuntu-bare | hyprland | none | path to an image")
    ap.add_argument("--style", choices=cover.STYLES, help="logo drawing style")
    ap.add_argument("--cycle", action="store_true", help="switch to the next logo and save it")
    ap.add_argument("--live", action="store_true", help="fill the window and keep updating (q, Esc or Ctrl+C quit)")
    args = ap.parse_args()

    cfg = load_config()
    logo = cfg.get("logo", "cover")
    if args.cycle:
        logo = LOGOS[(LOGOS.index(logo) + 1) % len(LOGOS)] if logo in LOGOS else LOGOS[0]
        cfg["logo"] = logo
        save_config(cfg)
    logo = args.logo or logo
    style = args.style or cfg.get("style") or ttyamp_cover_style()

    pal = theme.load()
    c = lambda k: "#" + pal[k]
    console = Console(highlight=False)
    st = gather_static()

    if not args.live:
        playing = now_playing()
        img = logo_image(logo, playing, pal)
        w, h = console.size
        console.print(render(w, max(8, h - 2), c, st, playing, img, style, pal.get("name", ""), fill=False), crop=True)
        return

    live_mode(console, st, logo, style)


def live_mode(console: Console, st: dict, logo: str, style: str) -> None:
    """Fill the window, follow resizes and theme changes, update now playing.
    q / Esc / Ctrl+C quit. Ctrl+Z restores the terminal before suspending."""
    import select
    import signal
    import sys
    import termios
    import tty
    from rich.live import Live

    stdin = sys.stdin
    saved = termios.tcgetattr(stdin) if stdin.isatty() else None
    live = Live(console=console, screen=True, auto_refresh=False)

    def enter() -> None:
        if saved:
            tty.setcbreak(stdin)                 # read q / Esc without Enter
        live.start()

    def leave() -> None:
        live.stop()                              # back to the normal screen, cursor visible
        console.show_cursor(True)
        if saved:
            termios.tcsetattr(stdin, termios.TCSADRAIN, saved)

    def on_suspend(signum, frame) -> None:      # Ctrl+Z
        leave()
        signal.signal(signal.SIGTSTP, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGTSTP)     # really stop here; resumes on fg
        signal.signal(signal.SIGTSTP, on_suspend)
        enter()

    signal.signal(signal.SIGTSTP, on_suspend)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    art_url, img = None, None
    enter()
    try:
        while True:
            pal = theme.load()
            c = lambda k, pal=pal: "#" + pal[k]
            playing = now_playing()
            url = playing["art"] if playing else ""
            if url != art_url or img is None:
                art_url, img = url, logo_image(logo, playing, pal)
            w, h = console.size
            live.update(render(w, h, c, st, playing, img, style, pal.get("name", ""), fill=True), refresh=True)
            ready = select.select([stdin], [], [], 1)[0] if saved else time.sleep(1)
            if ready and stdin.read(1) in ("q", "Q", "\x1b"):
                break
    except KeyboardInterrupt:
        pass
    finally:
        leave()
