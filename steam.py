"""Steam API lookup and local Steam library detection for Linux."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

STEAM_STORE_SEARCH_URL = "https://store.steampowered.com/api/storesearch/"
STEAM_APPDETAILS_URL = "https://store.steampowered.com/api/appdetails"
STEAMCMD_INFO_URL = "https://api.steamcmd.net/v1/info/{appid}"

USER_AGENT = "DiscordActivitySimulator/1.1 (Linux)"


@dataclass(frozen=True)
class SteamGameInfo:
    appid: int
    name: str
    installdir: str
    launch_executables: tuple[str, ...] = ()


@dataclass(frozen=True)
class SteamCheckResult:
    game: SteamGameInfo | None
    installed: bool = False
    installed_path: Path | None = None
    target_common_dir: Path | None = None
    api_error: str | None = None


def _normalize_title(text: str) -> str:
    """Normalize a game title for reliable comparison against Steam store names."""
    # Strip trailing platform tags like "(Linux)", "(Proton)", "(Proton/Win)"
    cleaned = re.sub(r"\s*\((?:linux|proton|win32|windows|proton/win)\)\s*$", "", text, flags=re.IGNORECASE)
    cleaned = cleaned.replace("™", "").replace("®", "").replace("©", "")
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    return cleaned


def _sanitize_installdir(raw: str) -> str:
    """Ensure installdir is a single safe directory name (no path traversal)."""
    cleaned = raw.strip().replace("\\", "/").strip("/")
    parts = [p for p in cleaned.split("/") if p and p not in (".", "..")]
    if not parts:
        raise ValueError("installdir inválido retornado pela API da Steam.")
    return parts[-1]


def _normalize_rel_exe(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/")
    cleaned = re.sub(r"^[A-Za-z]:", "", cleaned)
    parts = [p for p in cleaned.split("/") if p and p not in (".", "..")]
    return "/".join(parts)


def _fetch_json(url: str, timeout: int = 10) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def search_steam_store(term: str, timeout: int = 10) -> list[dict]:
    """Search Steam's public Store Search API for apps matching `term`."""
    query = urllib.parse.urlencode({"term": term, "l": "english", "cc": "US"})
    payload = _fetch_json(f"{STEAM_STORE_SEARCH_URL}?{query}", timeout=timeout)
    items = payload.get("items") or []
    return [i for i in items if isinstance(i, dict) and i.get("id") and i.get("name")]


def fetch_steam_app_info(appid: int, timeout: int = 10) -> SteamGameInfo | None:
    """Fetch `installdir` and `launch` executables for a Steam AppID."""
    name = ""
    installdir = ""
    launch_exes: list[str] = []

    # Primary source: SteamCMD public API (provides exact config.installdir and config.launch).
    try:
        payload = _fetch_json(STEAMCMD_INFO_URL.format(appid=appid), timeout=timeout)
        app_data = (payload.get("data") or {}).get(str(appid)) or {}
        common = app_data.get("common") or {}
        config = app_data.get("config") or {}
        name = (common.get("name") or "").strip()
        installdir = (config.get("installdir") or "").strip()

        launch_map = config.get("launch") or {}
        if isinstance(launch_map, dict):
            for entry in launch_map.values():
                if not isinstance(entry, dict):
                    continue
                exe = (entry.get("executable") or "").strip()
                if exe:
                    norm = _normalize_rel_exe(exe)
                    if norm and norm not in launch_exes:
                        launch_exes.append(norm)
    except Exception:
        pass

    # Fallback: official Steam Store appdetails API (confirms app exists and gives official name).
    if not name:
        try:
            query = urllib.parse.urlencode({"appids": str(appid), "l": "english"})
            payload = _fetch_json(f"{STEAM_APPDETAILS_URL}?{query}", timeout=timeout)
            entry = payload.get(str(appid)) or {}
            if entry.get("success") and isinstance(entry.get("data"), dict):
                name = (entry["data"].get("name") or "").strip()
        except Exception:
            pass

    if not name and not installdir:
        return None

    safe_dir = _sanitize_installdir(installdir or name)
    return SteamGameInfo(
        appid=int(appid),
        name=name or safe_dir,
        installdir=safe_dir,
        launch_executables=tuple(launch_exes),
    )


def _exe_stem_to_search_term(executable: str) -> str:
    """Convert an executable name like 'MonsterHunterWilds.exe' to 'Monster Hunter Wilds'."""
    stem = Path(executable.replace("\\", "/")).stem
    # Remove common engine/platform suffixes
    stem = re.sub(
        r"[-_ ]?(?:win64|win32|shipping|x86_64|x64|linux|bin|client)$",
        "",
        stem,
        flags=re.IGNORECASE,
    )
    # Split camelCase and separators
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", stem)
    spaced = re.sub(r"[._\-]+", " ", spaced).strip()
    return spaced


def lookup_steam_game(
    display_name: str | None = None,
    executable: str = "",
    steam_app_id: int | None = None,
    timeout: int = 10,
) -> SteamGameInfo | None:
    """Resolve whether a game exists on Steam and return its SteamGameInfo if found."""
    # 1. If we already know the Steam AppID, query its metadata directly.
    if steam_app_id is not None:
        return fetch_steam_app_info(steam_app_id, timeout=timeout)

    target_exe_base = Path(executable.replace("\\", "/")).name.lower() if executable else ""

    # 2. If we have a game display name, search Steam Store by title and require an exact match.
    if display_name and display_name.strip():
        clean_query = re.sub(
            r"\s*\((?:linux|proton|win32|windows|proton/win)\)\s*$",
            "",
            display_name.strip(),
            flags=re.IGNORECASE,
        )
        norm_query = _normalize_title(clean_query)
        if norm_query:
            items = search_steam_store(clean_query, timeout=timeout)
            for item in items:
                if _normalize_title(str(item["name"])) == norm_query:
                    return fetch_steam_app_info(int(item["id"]), timeout=timeout)

            # Secondary check: verify top 3 candidates against the target executable filename.
            if target_exe_base:
                for item in items[:3]:
                    info = fetch_steam_app_info(int(item["id"]), timeout=timeout)
                    if info and any(
                        Path(e).name.lower() == target_exe_base for e in info.launch_executables
                    ):
                        return info
        return None

    # 3. Manual executable only (no display name): infer search term and verify via launch executables.
    if target_exe_base:
        search_term = _exe_stem_to_search_term(executable)
        if len(search_term) < 2:
            return None
        items = search_steam_store(search_term, timeout=timeout)
        norm_term = _normalize_title(search_term)
        for item in items[:4]:
            info = fetch_steam_app_info(int(item["id"]), timeout=timeout)
            if not info:
                continue
            if any(Path(e).name.lower() == target_exe_base for e in info.launch_executables):
                return info
            if _normalize_title(info.name) == norm_term:
                return info

    return None


def _parse_libraryfolders_vdf(vdf_path: Path) -> list[Path]:
    """Extract all Steam library root paths declared in a libraryfolders.vdf file."""
    libraries: list[Path] = []
    try:
        text = vdf_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return libraries

    # Modern Steam format: "path" "/path/to/SteamLibrary"
    for match in re.finditer(r'"path"\s+"([^"]+)"', text, flags=re.IGNORECASE):
        raw = match.group(1).replace("\\\\", "\\")
        libraries.append(Path(raw))

    # Legacy Steam format: "1" "/path/to/SteamLibrary" or "1" "D:\\SteamLibrary"
    for match in re.finditer(r'"\d+"\s+"((?:/|[A-Za-z]:)[^"]+)"', text):
        raw = match.group(1).replace("\\\\", "\\")
        libraries.append(Path(raw))

    return libraries


def _find_windows_steam_roots() -> list[Path]:
    """Read Steam installation path from Windows registry + common install folders."""
    roots: list[Path] = []
    if sys.platform != "win32":
        return roots

    try:
        import winreg  # type: ignore[import-not-found]

        registry_locations = [
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ]
        for hive, subkey, value_name in registry_locations:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, value_name)
                    if isinstance(val, str) and val.strip():
                        roots.append(Path(val.strip()))
            except OSError:
                continue
    except Exception:
        pass

    for env_var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(env_var)
        if base:
            roots.append(Path(base) / "Steam")

    roots.extend([Path("C:/Program Files (x86)/Steam"), Path("C:/Program Files/Steam")])
    return roots


def find_steam_libraries(extra_roots: list[Path] | None = None) -> list[Path]:
    """Discover all local Steam library folders on Linux or Windows."""
    home = Path.home()
    candidate_roots: list[Path] = list(extra_roots or [])
    if sys.platform == "win32":
        candidate_roots.extend(_find_windows_steam_roots())
    else:
        candidate_roots.extend(
            [
                home / ".local" / "share" / "Steam",
                home / ".steam" / "steam",
                home / ".steam" / "root",
                home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
                home / "snap" / "steam" / "common" / ".local" / "share" / "Steam",
            ]
        )

    discovered: list[Path] = []
    seen_real: set[Path] = set()

    def _add_if_valid(lib_root: Path) -> None:
        steamapps = lib_root / "steamapps"
        if not steamapps.is_dir():
            return
        try:
            real_root = lib_root.resolve()
        except OSError:
            real_root = lib_root
        if real_root not in seen_real:
            seen_real.add(real_root)
            discovered.append(real_root)

    for root in candidate_roots:
        _add_if_valid(root)
        for vdf in (
            root / "steamapps" / "libraryfolders.vdf",
            root / "config" / "libraryfolders.vdf",
        ):
            if vdf.is_file():
                for lib in _parse_libraryfolders_vdf(vdf):
                    _add_if_valid(lib)

    return discovered


def check_local_steam_installation(
    game: SteamGameInfo,
    libraries: list[Path] | None = None,
    ignore_dirs: set[Path] | None = None,
) -> tuple[bool, Path | None, Path | None]:
    """Check whether `game` is already installed in any local Steam library.

    Returns (is_installed, installed_path, writable_common_dir).
    """
    libs = find_steam_libraries() if libraries is None else libraries
    ignored_resolved = set()
    for p in ignore_dirs or ():
        try:
            ignored_resolved.add(p.resolve())
        except OSError:
            ignored_resolved.add(p)

    writable_common: Path | None = None

    for lib in libs:
        steamapps = lib / "steamapps"
        common_dir = steamapps / "common"

        # 1. Official Steam manifest check (appmanifest_<appid>.acf)
        manifest = steamapps / f"appmanifest_{game.appid}.acf"
        if manifest.is_file():
            installed_dir = common_dir / game.installdir
            # Try reading the exact installdir recorded in the local manifest
            try:
                content = manifest.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r'"installdir"\s+"([^"]+)"', content, flags=re.IGNORECASE)
                if m:
                    installed_dir = common_dir / _sanitize_installdir(m.group(1))
            except OSError:
                pass
            return True, installed_dir if installed_dir.exists() else manifest, None

        # 2. Safety check: if steamapps/common/<installdir> already exists, treat as installed
        # so we NEVER overwrite or remove a pre-existing directory.
        existing_game_dir = common_dir / game.installdir
        if existing_game_dir.exists():
            try:
                real_existing = existing_game_dir.resolve()
            except OSError:
                real_existing = existing_game_dir
            if real_existing not in ignored_resolved:
                return True, existing_game_dir, None

        # Track the first existing writable steamapps/common directory for temporary simulation.
        if writable_common is None and common_dir.is_dir() and os.access(common_dir, os.W_OK):
            writable_common = common_dir

    return False, None, writable_common


def resolve_steam_executable_path(requested_exe: str, game: SteamGameInfo) -> str:
    """Resolve the relative executable path inside `installdir`.

    If the user only provided a bare filename (e.g. 'eldenring.exe') and Steam's
    launch metadata specifies a subdirectory (e.g. 'Game/eldenring.exe'), use the
    real Steam relative path so the folder structure matches the real game.
    """
    norm_req = _normalize_rel_exe(requested_exe)
    if "/" not in norm_req and game.launch_executables:
        req_lower = norm_req.lower()
        for launch_exe in game.launch_executables:
            if Path(launch_exe).name.lower() == req_lower:
                return launch_exe
    return norm_req


def check_steam_game(
    display_name: str | None = None,
    executable: str = "",
    steam_app_id: int | None = None,
    libraries: list[Path] | None = None,
    ignore_dirs: set[Path] | None = None,
    timeout: int = 10,
) -> SteamCheckResult:
    """Full Steam verification: query API and check local installation status."""
    try:
        game = lookup_steam_game(
            display_name=display_name,
            executable=executable,
            steam_app_id=steam_app_id,
            timeout=timeout,
        )
    except Exception as exc:
        return SteamCheckResult(game=None, api_error=str(exc))

    if game is None:
        return SteamCheckResult(game=None)

    installed, installed_path, writable_common = check_local_steam_installation(
        game, libraries=libraries, ignore_dirs=ignore_dirs
    )
    return SteamCheckResult(
        game=game,
        installed=installed,
        installed_path=installed_path,
        target_common_dir=writable_common,
    )
