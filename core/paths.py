"""
Totopia Extractor - Shared path helpers.
Locates Totopia installations and provides portable default paths so the
project does not depend on machine-specific absolute paths.
"""

import os
import re
import string
from typing import List

STREAMING_ASSETS_SUBDIRS = (
    os.path.join("Totopia_Data", "StreamingAssets"),
    os.path.join("Totopia_EarlyAccess_Data", "StreamingAssets"),
    "StreamingAssets",
)


def project_root() -> str:
    """Returns the repository root directory (parent of core/)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_output_dir() -> str:
    """Returns the default extraction output folder (<repo>/Output)."""
    return os.path.join(project_root(), "Output")


def has_streaming_assets(path: str) -> bool:
    """Returns True if *path* looks like a Totopia installation directory."""
    if not path or not os.path.isdir(path):
        return False
    return any(os.path.isdir(os.path.join(path, sub)) for sub in STREAMING_ASSETS_SUBDIRS)


def _fixed_drive_roots() -> List[str]:
    """Returns root paths ('C:\\', ...) of local fixed drives on Windows."""
    if os.name != "nt":
        return []
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        mask = kernel32.GetLogicalDrives()
        roots = []
        for index, letter in enumerate(string.ascii_uppercase):
            if mask & (1 << index):
                root = f"{letter}:\\"
                # DRIVE_FIXED == 3 (skip removable, network and optical drives)
                if kernel32.GetDriveTypeW(root) == 3:
                    roots.append(root)
        return roots
    except Exception:
        return []


def _steam_common_dirs() -> List[str]:
    """Returns Steam 'steamapps/common' directories found via the Windows registry."""
    if os.name != "nt":
        return []
    steam_roots: List[str] = []
    try:
        import winreg

        for hive, subkey, value_name in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    value, _ = winreg.QueryValueEx(key, value_name)
                    if value:
                        steam_roots.append(os.path.normpath(value))
            except OSError:
                continue
    except ImportError:
        return []

    common_dirs: List[str] = []
    for root in dict.fromkeys(steam_roots):
        library_dirs = [root]
        vdf_path = os.path.join(root, "steamapps", "libraryfolders.vdf")
        try:
            with open(vdf_path, "r", encoding="utf-8", errors="ignore") as handle:
                vdf_text = handle.read()
            for match in re.finditer(r'"path"\s+"([^"]+)"', vdf_text):
                library_dirs.append(match.group(1).replace("\\\\", "\\"))
        except OSError:
            pass
        for library in library_dirs:
            common = os.path.join(library, "steamapps", "common")
            if os.path.isdir(common):
                common_dirs.append(common)
    return list(dict.fromkeys(common_dirs))


def _scan_games_root(root: str, found: List[str]) -> None:
    """Finds Totopia* folders (and one nested level) inside a games root directory."""
    if not os.path.isdir(root):
        return
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return
    for name in entries:
        if not name.lower().startswith("totopia"):
            continue
        full = os.path.join(root, name)
        if not os.path.isdir(full):
            continue
        if has_streaming_assets(full):
            candidates = [full]
        else:
            # Wrapper folders such as "Totopia Playtest" contain the actual game in a subfolder
            candidates = []
            try:
                candidates = [
                    os.path.join(full, sub)
                    for sub in sorted(os.listdir(full))
                    if os.path.isdir(os.path.join(full, sub))
                ]
            except OSError:
                pass
        for candidate in candidates:
            if has_streaming_assets(candidate):
                normalized = os.path.abspath(candidate)
                if normalized not in found:
                    found.append(normalized)


def _build_rank(path: str) -> int:
    """Heuristic ordering preferring desktop release builds over Early Access / Android."""
    lowered = path.lower()
    if "playtest" in lowered or "release" in lowered:
        return 0
    if "early" in lowered:
        return 1
    if "android" in lowered:
        return 2
    return 3


def find_game_dirs() -> List[str]:
    """
    Returns candidate Totopia installation directories that contain StreamingAssets.

    Detection order:
    1. TOTOPIA_GAME_DIR environment variable (always first when valid).
    2. Common games folders (%USERPROFILE%\\Games and <Drive>:\\Games).
    3. Steam library folders (steamapps\\common) discovered from the registry.
    """
    env_dir = os.environ.get("TOTOPIA_GAME_DIR", "").strip()
    first = [os.path.abspath(env_dir)] if has_streaming_assets(env_dir) else []

    found: List[str] = []
    scan_roots = [os.path.join(os.path.expanduser("~"), "Games")]
    scan_roots.extend(os.path.join(root, "Games") for root in _fixed_drive_roots())
    scan_roots.extend(_steam_common_dirs())

    seen_roots = set()
    for root in scan_roots:
        key = os.path.normcase(os.path.abspath(root))
        if key in seen_roots:
            continue
        seen_roots.add(key)
        _scan_games_root(root, found)

    found.sort(key=_build_rank)
    for path in first:
        if path not in found:
            found.insert(0, path)
    return found


def detect_game_dir() -> str:
    """Returns the best auto-detected Totopia game directory, or an empty string."""
    matches = find_game_dirs()
    return matches[0] if matches else ""
