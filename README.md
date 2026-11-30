# ttyfetch

**System info with a text-art logo.** A small fetch for the terminal that draws
its logo with text characters, takes its colors from your theme and shows what
is playing. It shares its look with [ttyamp](https://github.com/matiasafur/ttyamp).

## Features

- Logo drawn with text in six styles: `halfblocks`, `pixels`, `ascii`,
  `ascii-color`, `braille`, `braille-color`
- Logos: the cover of what is playing, Ubuntu (with or without its tile),
  Hyprland, none, or any image — all recolored with your theme
- System and hardware info, RAM and disk bars, and a *now playing* block
  (MPRIS, via `playerctl`)
- Fits the window: logo on the side or on top, two columns in short and wide
  terminals, compact when there is little room
- `--live`: fills the window, follows resizes and updates what is playing
- No personal info: no user, hostname, machine model, monitors or IP

## Requirements

- Linux, Python 3.12+, a true-color terminal
- Optional: `playerctl` (now playing), `lspci` (GPU), Google Chrome or Chromium
  (only to draw the Hyprland logo the first time)

## Install

```sh
git clone https://github.com/matiasafur/ttyfetch.git
cd ttyfetch
python3 -m venv .venv
.venv/bin/pip install -e .
ln -s "$PWD/.venv/bin/ttyfetch" ~/.local/bin/ttyfetch
```

## Usage

```sh
ttyfetch                    # print once
ttyfetch --live             # fill the window and keep updating (q, Esc or Ctrl+C quit)
ttyfetch --cycle            # next logo: cover, ubuntu, ubuntu-bare, hyprland, none
ttyfetch --logo ~/image.png # any image, just this time
ttyfetch --style braille    # another drawing style
```

## Configuration

`~/.config/ttyfetch/config.toml`:

```toml
logo = "cover"       # cover | ubuntu | ubuntu-bare | hyprland | none | /path/to/image
style = ""           # empty: ttyamp's cover style if ttyamp is set up, else halfblocks
```

### Colors

ttyfetch reads `~/.config/ttyfetch/theme.json`, or ttyamp's
`~/.config/ttyamp/theme.json` if that is the one you have, so a theme switcher
can drive both. Hex colors without `#`:

```json
{"name": "Kanagawa", "bg": "1f1f28", "fg": "dcd7ba", "muted": "727169",
 "inactive": "363646", "surface": "2a2a37", "a1": "7e9cd8", "a2": "957fb8",
 "green": "98bb6c", "yellow": "e6c384", "red": "e46876", "sel": "2d4f67"}
```

Without either file ttyfetch uses Kanagawa colors.

### Logos

- `ubuntu` uses the icon your Ubuntu system already ships, recolored.
- `hyprland`: the Hyprland logo is not free to redistribute, so it is not in this
  repository. ttyfetch downloads it from the official Hyprland repository the
  first time you use it and keeps a recolored copy in `~/.cache/ttyfetch/`.

## License

[MIT](LICENSE)
