# Totopia Asset Studio & Extractor

A desktop suite and command-line toolkit for extracting, browsing (in-memory VFS), and previewing assets — 3D models, textures, audio, and configuration files — from the **Totopia** Unity packages (`JNFS` / `JNTE` format, Early Access and Steam Playtest builds).

> **Disclaimer:** This is an unofficial, fan-made research and modding tool. It is not affiliated with, endorsed by, or associated with the developers or publishers of Totopia. This repository does not include game assets or game binaries. You must own a legitimate copy of the game to use this tool, and you are responsible for complying with the game's terms of service and applicable law.

---

## Features

### Totopia Asset Studio (`studio.py`, PySide6) — Recommended

- **Vector SVG iconography** — clean interface with Feather/Lucide-style SVG icons rendered via QtSvg (no emojis).
- **Asset library & instant search** — search tens of thousands of assets in real time with category filters (3D Models, Textures, Audio, Configs) and favorites.
- **In-archive VFS explorer** — inspect files directly inside the `data.*` packages in memory without extracting gigabytes to disk, and extract individual entries on demand.
- **3D model viewer** — renders `.obj` meshes with Blinn-Phong specular shading, ground spatial grid, 360° orbit/pan/zoom, wireframe mode, continuous turntable spin, and camera reset.
- **Audio player with live waveform** — interactive waveform with click-to-seek, continuous loop (BGM loop), previous/next track navigation, and volume control.
- **Texture inspector** — RGBA/RGB/R/G/B/Alpha channel isolation, green-channel inversion for DirectX ↔ OpenGL normal maps, zoom/pan, and alpha checkerboard.
- **Config inspector** — monospace viewer for TextAsset, JSON, XML, and script files with copy-to-clipboard.
- **Drag & drop export** — drag assets from the table directly into Windows Explorer, Blender, or Photoshop; copy textures to the clipboard or batch-export selected files.
- **Favorites** — star assets for quick access, persisted in `favorites.json`.
- **Multi-threaded batch extractor** — configurable parallelism (2–16 threads), progress bar, live log, per-category statistics, and safe stop.

### Legacy GUI (`gui.py`, Tkinter)

A lightweight Tkinter interface covering the core extraction workflow (models, textures, audio, and raw Unity files).

### Command-line interface (`cli.py`)

Automated and scriptable extractions with multi-threading.

---

## Requirements

- Windows 10/11
- Python 3.10+ (tested with Python 3.14)
- Python packages:

```powershell
pip install -r requirements.txt
```

### Runtime components (not included in the repository)

To keep the repository free of copyrighted game binaries and large third-party executables, the required native components are not tracked by Git. Place your own copies in the `bin/` directory:

```
bin/
├── unity/
│   ├── UnityPlayer.dll    # Clean UnityPlayer.dll containing the JNTE/ZSTD routines
│   └── baselib.dll        # Dependency loaded alongside UnityPlayer.dll
└── audio/
    ├── bnkextr.exe        # Wwise SoundBank unpacker
    └── vgmstream-cli.exe  # Plus the DLLs it requires
```

Resolution order / fallbacks:

- **UnityPlayer.dll**: `bin/unity/UnityPlayer.dll` → `TOTOPIA_UNITYPLAYER_DLL` environment variable → `UnityPlayer.dll` inside an auto-detected Totopia installation.
- **Audio tools**: `bin/audio/` → same tool names available on `PATH`. If `vgmstream-cli` is unavailable, audio streams are kept as raw `.wem` files instead of `.wav`.
- **Game folder auto-detection**: `TOTOPIA_GAME_DIR` environment variable → `%USERPROFILE%\Games` and `<Drive>:\Games` folders → Steam library folders (`steamapps\common`). You can always pick the folder manually in the GUI or pass `--game-dir` to the CLI.

> **Steam Playtest note:** the protected Steam Playtest `UnityPlayer.dll` imports `gpShell.dll` (ByteDance Game Protector) and may fail to load outside the game launcher. If that happens, use a clean `UnityPlayer.dll` from a compatible build (such as the Early Access version) in `bin/unity/`. See [MAINTENANCE.md](MAINTENANCE.md) for details.

---

## Quick Start

```powershell
git clone https://github.com/<your-username>/<your-repo>.git
cd <your-repo>
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 1. Totopia Asset Studio (recommended)

```powershell
python studio.py
```

Or double-click **`run_studio.bat`**.

Typical workflow:

1. Open the **Batch Extractor** tab, confirm the game and output folders, select the categories, and start the extraction.
2. Browse the extracted files in the **Asset Library** tab (search, filter, preview, favorite, drag out, or export).
3. Use the **VFS Explorer** tab to inspect raw archive entries directly, without extracting everything first.

### 2. Legacy Tkinter GUI

```powershell
python gui.py
```

Or double-click **`run.bat`**.

### 3. Command-line interface (CLI)

```powershell
# Extract everything with 4 threads (default)
python cli.py

# Extract with 8 parallel worker threads
python cli.py --threads 8

# Extract only 3D models
python cli.py --models

# Extract only textures and sprites
python cli.py --textures

# Extract only audio (Wwise converted to WAV)
python cli.py --audio

# Extract text tables and configurations (.json/.xml/.txt)
python cli.py --configs

# Dump raw decompressed Unity files (.assets / .dat)
python cli.py --raw

# Extract from a specific archive (e.g. data.1) with a 100-entry limit for testing
python cli.py --game-dir "D:\Path\To\Totopia" --archive data.1 --limit 100

# Show all options
python cli.py --help
```

When no category flag is given (or `--all` is used), models, textures, audio, and configs are extracted. Raw Unity files are exported only when `--raw` is passed (it can be combined with any category flag).

---

## Output Structure (`Output/`)

```
Output/
├── models/       # 3D meshes exported as Wavefront OBJ (.obj) with original names
├── textures/     # Decoded textures and sprites with alpha (.png)
├── audio/        # Sound effects, voice lines, and music as 16-bit PCM WAV (.wav)
├── configs/      # Balance tables, dialogue, and scripts (.json, .xml, .txt)
└── raw/          # Optional (--raw): decompressed Unity .assets and .dat files
```

`Output/` is listed in `.gitignore` and is never committed.

---

## Project Structure

```
Totopia Extractor/
├── studio.py               # Totopia Asset Studio (PySide6 GUI)
├── gui.py                  # Legacy Tkinter GUI
├── cli.py                  # Command-line extractor
├── core/
│   ├── archive_parser.py   # .idx / .data archive parser
│   ├── decompressor.py     # JNTE container + native ZSTD bridge
│   ├── asset_processor.py  # Unity SerializedFile processing (models, textures, configs)
│   ├── audio_converter.py  # Wwise SoundBank / WEM to WAV pipeline
│   ├── icons.py            # SVG vector icon renderer
│   └── paths.py            # Game/Output folder auto-detection helpers
├── tools/
│   └── find_rvas.py        # Locates ZSTD RVAs and magic bytes in UnityPlayer.dll
├── bin/                    # Local runtime components (ignored by Git; see Requirements)
├── Output/                 # Generated output (ignored by Git)
├── requirements.txt
├── README.md
└── MAINTENANCE.md
```

---

## Maintenance & Reverse Engineering

If the game receives an update (new Steam patch, changed encryption keys, shifted DLL RVAs, or a Unity engine upgrade), see the technical guide:

- **[MAINTENANCE.md](MAINTENANCE.md)** — file format specifications (`JNFS` / `JNTE`), decompression internals, audio pipeline, and a step-by-step diagnostic playbook.

To automatically locate updated RVAs and magic bytes after a game patch:

```powershell
python tools/find_rvas.py "D:\Path\To\UnityPlayer.dll"
```

The script analyzes the DLL in seconds and prints a ready-to-paste snippet for `core/decompressor.py`.

---

## Legal

This project is provided for educational and interoperability purposes. Totopia and all related assets, trademarks, and binaries belong to their respective owners. Third-party tools referenced by this project (such as UnityPy, vgmstream, and bnkextr) are the property of their respective authors and are governed by their own licenses. Do not redistribute game assets or game binaries with this project.
