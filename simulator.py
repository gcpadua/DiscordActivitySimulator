"""Core logic for simulating a game/application process for Discord on Linux."""

from __future__ import annotations

import atexit
import ctypes
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from steam import (
    SteamCheckResult,
    SteamGameInfo,
    check_steam_game,
    resolve_steam_executable_path,
)

DISCORD_DETECTABLE_URL = "https://discord.com/api/v10/applications/detectable"
if sys.platform == "win32":
    _BASE_CACHE = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
else:
    _BASE_CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
CACHE_DIR = _BASE_CACHE / "discord-activity-simulator"
STUB_BINARY = CACHE_DIR / ("stub_bin.exe" if sys.platform == "win32" else "stub_bin")
DETECTABLE_CACHE = CACHE_DIR / "detectable.json"
ACTIVE_TEMP_STATE = CACHE_DIR / "active_temp.json"
RUN_BASE_DIR = CACHE_DIR / "run"

# Tiny standalone ELF binary that sleeps with 0% CPU and exits cleanly on SIGTERM/SIGINT.
# Using a real ELF binary (instead of a symlink or shell/python script) ensures that
# /proc/<pid>/exe, /proc/<pid>/cmdline and /proc/<pid>/comm all match the target game,
# including Windows/Proton ".exe" filenames.
_STUB_C_SOURCE = r"""
#include <signal.h>
#include <unistd.h>

static volatile sig_atomic_t keep_running = 1;

static void on_signal(int sig) {
    (void)sig;
    keep_running = 0;
}

int main(void) {
    signal(SIGTERM, on_signal);
    signal(SIGINT, on_signal);
    while (keep_running) {
        pause();
    }
    return 0;
}
"""


@dataclass(frozen=True)
class KnownApp:
    name: str
    executable: str
    platform: str = "win32"  # "win32" (Windows/Proton) or "linux"
    arguments: str = ""
    steam_app_id: int | None = None


class GameAlreadyInstalledError(Exception):
    """Raised when a Steam game is already installed locally and simulation must not run."""

    def __init__(self, steam_game: SteamGameInfo, installed_path: Path | None = None) -> None:
        self.steam_game = steam_game
        self.installed_path = installed_path
        path_info = f"\nLocal detectado: {installed_path}" if installed_path else ""
        super().__init__(
            f"O jogo \"{steam_game.name}\" (Steam AppID {steam_game.appid}) já está instalado na Steam."
            f"{path_info}\nNenhuma alteração foi feita."
        )


# Built-in curated list of popular games (works immediately offline).
BUILTIN_APPS: list[KnownApp] = [
    KnownApp("Fortnite", "FortniteGame/Binaries/Win64/FortniteClient-Win64-Shipping.exe", "win32"),
    KnownApp("Monster Hunter Wilds", "MonsterHunterWilds.exe", "win32", steam_app_id=2246340),
    KnownApp("Monster Hunter: World", "MonsterHunterWorld.exe", "win32", steam_app_id=582010),
    KnownApp("Monster Hunter Rise", "MonsterHunterRise.exe", "win32", steam_app_id=1446780),
    KnownApp("Elden Ring", "Game/eldenring.exe", "win32", steam_app_id=1245620),
    KnownApp("Counter-Strike 2 (Linux)", "game/bin/linuxsteamrt64/cs2", "linux", steam_app_id=730),
    KnownApp("Counter-Strike 2 (Proton)", "game/bin/win64/cs2.exe", "win32", steam_app_id=730),
    KnownApp("Cyberpunk 2077", "bin/x64/Cyberpunk2077.exe", "win32", steam_app_id=1091500),
    KnownApp("Baldur's Gate 3", "bin/bg3.exe", "win32", steam_app_id=1086940),
    KnownApp("Grand Theft Auto V", "GTA5.exe", "win32", steam_app_id=271590),
    KnownApp("Red Dead Redemption 2", "RDR2.exe", "win32", steam_app_id=1174180),
    KnownApp("The Witcher 3: Wild Hunt", "bin/x64/witcher3.exe", "win32", steam_app_id=292030),
    KnownApp("VALORANT", "ShooterGame/Binaries/Win64/VALORANT-Win64-Shipping.exe", "win32"),
    KnownApp("League of Legends", "League of Legends.exe", "win32"),
    KnownApp("Marvel Rivals", "Marvel/Binaries/Win64/Marvel-Win64-Shipping.exe", "win32", steam_app_id=2767030),
    KnownApp("Helldivers 2", "bin/helldivers2.exe", "win32", steam_app_id=553850),
    KnownApp("Apex Legends", "r5apex.exe", "win32", steam_app_id=1172470),
    KnownApp("Overwatch 2", "Overwatch.exe", "win32", steam_app_id=2357570),
    KnownApp("Rocket League", "Binaries/Win64/RocketLeague.exe", "win32", steam_app_id=252950),
    KnownApp("Genshin Impact", "GenshinImpact.exe", "win32"),
    KnownApp("Hollow Knight (Linux)", "hollow_knight.x86_64", "linux", steam_app_id=367520),
    KnownApp("Hollow Knight (Proton)", "hollow_knight.exe", "win32", steam_app_id=367520),
    KnownApp("Stardew Valley (Linux)", "Stardew Valley", "linux", steam_app_id=413150),
    KnownApp("Stardew Valley (Proton)", "Stardew Valley.exe", "win32", steam_app_id=413150),
    KnownApp("Terraria (Linux)", "Terraria.bin.x86_64", "linux", steam_app_id=105600),
    KnownApp("Terraria (Proton)", "Terraria.exe", "win32", steam_app_id=105600),
    KnownApp("Palworld", "Pal/Binaries/Win64/Palworld-Win64-Shipping.exe", "win32", steam_app_id=1623730),
    KnownApp("Dark Souls III", "Game/DarkSoulsIII.exe", "win32", steam_app_id=374320),
    KnownApp("Sekiro: Shadows Die Twice", "sekiro.exe", "win32", steam_app_id=814380),
    KnownApp("Resident Evil 4", "re4.exe", "win32", steam_app_id=2050650),
    KnownApp("Hades II", "Ship/Hades2.exe", "win32", steam_app_id=1145350),
    KnownApp("Minecraft", "javaw.exe", "win32"),
    KnownApp("Roblox", "RobloxPlayerBeta.exe", "win32"),
    KnownApp("Visual Studio Code", "code", "linux"),
    KnownApp("Blender", "blender", "linux", steam_app_id=365670),
]


@dataclass
class RunningSimulation:
    display_name: str
    executable: str
    full_path: Path
    run_dir: Path
    process: subprocess.Popen
    started_at: float
    steam_game: SteamGameInfo | None = None
    uses_steam_dir: bool = False


def normalize_executable_path(raw_path: str) -> str:
    """Normalize a user-supplied executable name or relative path safely."""
    cleaned = raw_path.strip().strip('"').strip("'")
    if not cleaned:
        raise ValueError("Informe o nome do executável.")

    # Convert Windows backslashes and strip optional drive prefix (e.g. C:\...)
    cleaned = cleaned.replace("\\", "/")
    cleaned = re.sub(r"^[A-Za-z]:", "", cleaned)

    parts = [p for p in cleaned.split("/") if p and p not in (".", "..")]
    if not parts:
        raise ValueError("Caminho de executável inválido.")

    return "/".join(parts)


def _extract_steam_app_id(item: dict) -> int | None:
    """Extract Steam AppID from Discord's third_party_skus if present."""
    for sku in item.get("third_party_skus") or []:
        if not isinstance(sku, dict):
            continue
        if (sku.get("distributor") or "").lower() == "steam":
            raw_id = str(sku.get("id") or "").strip()
            if raw_id.isdigit():
                return int(raw_id)
    return None


def parse_detectable_payload(raw_items: list[dict]) -> list[KnownApp]:
    """Convert Discord's /applications/detectable JSON into KnownApp entries."""
    apps: list[KnownApp] = []
    seen: set[tuple[str, str]] = set()

    for item in raw_items:
        name = (item.get("name") or "").strip()
        executables = item.get("executables") or []
        if not name or not executables:
            continue

        steam_app_id = _extract_steam_app_id(item)

        # Keep linux and win32 (Proton) executables; ignore macOS-only entries.
        candidates = [
            e for e in executables
            if e.get("os") in ("linux", "win32") and e.get("name")
        ]
        if not candidates:
            continue

        # Prefer non-launcher executables when available.
        non_launchers = [e for e in candidates if not e.get("is_launcher")]
        chosen_pool = non_launchers or candidates

        # Pick at most one best linux and one best win32 executable per game.
        by_os: dict[str, dict] = {}
        for exe in chosen_pool:
            exe_os = exe["os"]
            if exe_os not in by_os:
                by_os[exe_os] = exe

        # Prefer win32 (most Discord entries) or linux; label clearly if both exist.
        has_both = "linux" in by_os and "win32" in by_os
        for exe_os in ("win32", "linux"):
            exe = by_os.get(exe_os)
            if not exe:
                continue
            try:
                exe_path = normalize_executable_path(exe["name"])
            except ValueError:
                continue
            label = f"{name} ({'Linux' if exe_os == 'linux' else 'Proton/Win'})" if has_both else name
            key = (label.lower(), exe_path.lower())
            if key in seen:
                continue
            seen.add(key)
            apps.append(
                KnownApp(
                    name=label,
                    executable=exe_path,
                    platform=exe_os,
                    arguments=(exe.get("arguments") or "").strip(),
                    steam_app_id=steam_app_id,
                )
            )

    apps.sort(key=lambda a: a.name.lower())
    return apps


def load_cached_discord_apps() -> list[KnownApp]:
    """Load previously fetched Discord detectable apps from local cache, if any."""
    if not DETECTABLE_CACHE.is_file():
        return []
    try:
        data = json.loads(DETECTABLE_CACHE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return parse_detectable_payload(data)
    except Exception:
        return []
    return []


def fetch_discord_apps(timeout: int = 20) -> list[KnownApp]:
    """Fetch Discord's official detectable games list and cache it locally."""
    req = urllib.request.Request(
        DISCORD_DETECTABLE_URL,
        headers={"User-Agent": "DiscordActivitySimulator/1.1 (Linux)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw_bytes = resp.read()

    data = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(data, list):
        raise ValueError("Resposta inesperada da API do Discord.")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    DETECTABLE_CACHE.write_bytes(raw_bytes)
    return parse_detectable_payload(data)


def merge_app_lists(primary: list[KnownApp], extra: list[KnownApp]) -> list[KnownApp]:
    """Merge built-in curated apps (kept on top or deduplicated) with fetched Discord apps."""
    if not extra:
        return list(primary)

    merged: list[KnownApp] = list(primary)
    seen_exes = {(a.name.lower(), a.executable.lower()) for a in primary}
    for app in extra:
        key = (app.name.lower(), app.executable.lower())
        if key not in seen_exes:
            seen_exes.add(key)
            merged.append(app)
    return merged


def find_known_app_by_executable(raw_exe: str, apps: list[KnownApp]) -> KnownApp | None:
    """Match a manually typed executable against known apps to recover game name / Steam AppID."""
    try:
        norm = normalize_executable_path(raw_exe).lower()
    except ValueError:
        return None
    base = Path(norm).name

    for app in apps:
        if app.executable.lower() == norm:
            return app
    for app in apps:
        if Path(app.executable).name.lower() == base:
            return app
    return None


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class ActivitySimulator:
    """Spawns and manages a real Linux ELF process named after a target game executable."""

    def __init__(self) -> None:
        self._current: RunningSimulation | None = None
        self._uses_sleep_fallback = False
        self._cleanup_stale_temp_dir()
        atexit.register(self.stop)

    @property
    def current(self) -> RunningSimulation | None:
        if self._current and self._current.process.poll() is not None:
            self._cleanup_dir(self._current.run_dir)
            self._clear_active_temp_state()
            self._current = None
        return self._current

    def active_temp_dirs(self) -> set[Path]:
        """Return temporary directories currently owned by this simulator."""
        sim = self.current
        return {sim.run_dir} if sim else set()

    def _cleanup_stale_temp_dir(self) -> None:
        """Clean up a leftover temporary directory if a previous run crashed abruptly."""
        if not ACTIVE_TEMP_STATE.is_file():
            return
        try:
            data = json.loads(ACTIVE_TEMP_STATE.read_text(encoding="utf-8"))
            pid = int(data.get("pid", 0))
            created_dir = Path(data.get("run_dir", ""))
            if created_dir and not _is_pid_running(pid):
                self._cleanup_dir(created_dir)
                self._clear_active_temp_state()
        except Exception:
            self._clear_active_temp_state()

    @staticmethod
    def _save_active_temp_state(pid: int, run_dir: Path) -> None:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            ACTIVE_TEMP_STATE.write_text(
                json.dumps({"pid": pid, "run_dir": str(run_dir)}),
                encoding="utf-8",
            )
        except OSError:
            pass

    @staticmethod
    def _clear_active_temp_state() -> None:
        try:
            ACTIVE_TEMP_STATE.unlink(missing_ok=True)
        except OSError:
            pass

    def _ensure_stub_binary(self) -> tuple[Path, str]:
        """Return (path_to_binary, mode) where mode is 'stub', 'sleep', 'self_dummy', or 'python_dummy'."""
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

        # Windows: reuse the frozen executable with --dummy (or pythonw/python in dev mode)
        # so zero external compiler is ever required on Windows.
        if sys.platform == "win32":
            if getattr(sys, "frozen", False):
                return Path(sys.executable), "self_dummy"
            python_exe = Path(sys.executable)
            pythonw = python_exe.with_name("pythonw.exe")
            return (pythonw if pythonw.is_file() else python_exe), "python_dummy"

        # Linux: first check for pre-compiled stub bundled inside PyInstaller/AppImage.
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            bundled = Path(meipass) / "stub_bin"
            if bundled.is_file():
                return bundled, "stub"

        local_bundled = Path(__file__).resolve().parent / "stub_bin"
        if local_bundled.is_file() and os.access(local_bundled, os.X_OK):
            return local_bundled, "stub"

        if STUB_BINARY.is_file() and os.access(STUB_BINARY, os.X_OK):
            return STUB_BINARY, "stub"

        compiler = shutil.which("cc") or shutil.which("gcc")
        if compiler:
            src_path = CACHE_DIR / "stub.c"
            src_path.write_text(_STUB_C_SOURCE, encoding="utf-8")
            result = subprocess.run(
                [compiler, "-O2", "-s", str(src_path), "-o", str(STUB_BINARY)],
                capture_output=True,
                text=True,
            )
            src_path.unlink(missing_ok=True)
            if result.returncode == 0 and STUB_BINARY.is_file():
                STUB_BINARY.chmod(0o755)
                return STUB_BINARY, "stub"

        sleep_bin = shutil.which("sleep")
        if sleep_bin:
            return Path(sleep_bin).resolve(), "sleep"

        if getattr(sys, "frozen", False):
            return Path(sys.executable), "self_dummy"

        raise RuntimeError(
            "Não foi possível preparar o binário simulado (instale gcc ou coreutils/sleep)."
        )

    def start(
        self,
        executable: str,
        display_name: str | None = None,
        arguments: str = "",
        steam_app_id: int | None = None,
        steam_result: SteamCheckResult | None = None,
        check_steam: bool = True,
    ) -> RunningSimulation:
        """Check Steam installation status, then start a new simulated process."""
        rel_path = normalize_executable_path(executable)

        # 1. Verify against Steam API + local Steam libraries BEFORE modifying anything.
        if steam_result is None and check_steam:
            steam_result = check_steam_game(
                display_name=display_name,
                executable=rel_path,
                steam_app_id=steam_app_id,
                ignore_dirs=self.active_temp_dirs(),
            )

        if steam_result and steam_result.installed and steam_result.game is not None:
            raise GameAlreadyInstalledError(steam_result.game, steam_result.installed_path)

        # 2. Safe to stop any previous simulation now.
        self.stop()

        stub_path, stub_mode = self._ensure_stub_binary()
        self._uses_sleep_fallback = stub_mode == "sleep"

        steam_game = steam_result.game if steam_result else None
        uses_steam_dir = False

        # 3. Create the temporary directory structure (matching real Steam layout when on Steam).
        if steam_game is not None:
            effective_rel_exe = resolve_steam_executable_path(rel_path, steam_game)
            if sys.platform == "win32" and not effective_rel_exe.lower().endswith(".exe"):
                effective_rel_exe += ".exe"
            if steam_result and steam_result.target_common_dir is not None:
                run_dir = steam_result.target_common_dir / steam_game.installdir
                try:
                    # Atomic exist_ok=False guarantees we NEVER touch an existing game folder.
                    run_dir.mkdir(parents=False, exist_ok=False)
                except FileExistsError as exc:
                    raise GameAlreadyInstalledError(steam_game, run_dir) from exc
                target_path = run_dir / effective_rel_exe
                uses_steam_dir = True
            else:
                # Steam not installed locally: still mirror steamapps/common/<installdir>/...
                run_dir = RUN_BASE_DIR / f"session_{os.getpid()}_{int(time.time() * 1000)}"
                target_path = run_dir / "steamapps" / "common" / steam_game.installdir / effective_rel_exe
        else:
            effective_rel_exe = rel_path
            if sys.platform == "win32" and not effective_rel_exe.lower().endswith(".exe"):
                effective_rel_exe += ".exe"
            run_dir = RUN_BASE_DIR / f"session_{os.getpid()}_{int(time.time() * 1000)}"
            target_path = run_dir / effective_rel_exe

        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            # Copy the actual binary (NOT a symlink) so the OS exposes target_path as process image.
            shutil.copy2(stub_path, target_path)
            if sys.platform != "win32":
                target_path.chmod(0o755)

            cmd: list[str] = [str(target_path)]
            if stub_mode == "sleep":
                cmd.append("infinity")
            elif stub_mode == "self_dummy":
                cmd.append("--dummy")
            elif stub_mode == "python_dummy":
                cmd.extend(["-c", "import time\nwhile True: time.sleep(60)"])

            if stub_mode in ("stub", "self_dummy") and arguments.strip():
                try:
                    cmd.extend(shlex.split(arguments))
                except ValueError:
                    cmd.extend(arguments.split())

            popen_kwargs: dict = {
                "cwd": str(target_path.parent),
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            }
            if sys.platform == "win32":
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            else:
                popen_kwargs["start_new_session"] = True

            process = subprocess.Popen(cmd, **popen_kwargs)
        except Exception:
            self._cleanup_dir(run_dir)
            raise

        self._save_active_temp_state(process.pid, run_dir)

        label = (
            (display_name or "").strip()
            or (steam_game.name if steam_game else "")
            or Path(effective_rel_exe).name
        )
        self._current = RunningSimulation(
            display_name=label,
            executable=effective_rel_exe,
            full_path=target_path,
            run_dir=run_dir,
            process=process,
            started_at=time.time(),
            steam_game=steam_game,
            uses_steam_dir=uses_steam_dir,
        )
        return self._current

    def stop(self) -> None:
        """Stop the currently simulated process and clean up temporary files."""
        sim = self._current
        self._current = None
        if not sim:
            return

        proc = sim.process
        if proc.poll() is None:
            if sys.platform == "win32":
                # Kill entire process tree (important for PyInstaller onefile bootloader + child)
                # so the copied .exe is unlocked before deleting the temporary folder.
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                        timeout=5,
                    )
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
            else:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                except Exception:
                    proc.terminate()

                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except Exception:
                        proc.kill()
                    proc.wait(timeout=2)

        self._cleanup_dir(sim.run_dir)
        self._clear_active_temp_state()

    @staticmethod
    def _cleanup_dir(path: Path) -> None:
        # On Windows, file handles can linger a few milliseconds after process termination.
        attempts = 6 if sys.platform == "win32" else 1
        for attempt in range(attempts):
            try:
                if path.exists():
                    shutil.rmtree(path)
                return
            except OSError:
                if attempt + 1 < attempts:
                    time.sleep(0.25)
                else:
                    shutil.rmtree(path, ignore_errors=True)
