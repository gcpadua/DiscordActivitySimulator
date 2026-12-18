# Discord Activity Simulator

A lightweight Python application (with a `tkinter` GUI) that simulates a running game or application process — native Linux, Windows/Proton (`.exe`), or native Windows — so Discord detects it and displays it on your profile.

## Features

- **Manual executable input**: enter any executable name or relative path (e.g., `MonsterHunterWilds.exe` or `FortniteGame/Binaries/Win64/FortniteClient-Win64-Shipping.exe`) and click **Start**.
- **Built-in known applications list**: ships with popular games ready to use offline (Fortnite, Monster Hunter Wilds, Elden Ring, CS2, Cyberpunk 2077, Baldur's Gate 3, etc.).
- **Full official Discord game list**: fetch thousands of detectable games directly from Discord's public API (`applications/detectable`), cached locally.
- **Automatic Steam verification**:
  - Before starting, queries the public Steam API (`store.steampowered.com` + `api.steamcmd.net`) to check whether the game exists on Steam and retrieves its real `installdir` and executable layout.
  - Scans your local Steam libraries (`libraryfolders.vdf`, `appmanifest_<appid>.acf`, and `steamapps/common/`):
    - **If the game is already installed**: displays a warning with the detected AppID/path and **does nothing** (no folders created, no files modified, no dummy process launched).
    - **If the game exists on Steam and is NOT installed**: creates a temporary folder structure matching the real game under `steamapps/common/<installdir>/...`, launches the dummy executable there, and **removes the temporary folder** automatically when you stop or close the app.
    - **If the game is not on Steam** (e.g., Fortnite, VALORANT): runs inside the application's temporary cache directory.

---

## Download (Pre-built Executables)

Download ready-to-run standalone binaries from the [Releases](https://github.com/gcpadua/DiscordActivitySimulator/releases) page — no Python or external dependencies required:

- **Linux (`x86_64`)**: `DiscordActivitySimulator-x86_64.AppImage`
  ```bash
  chmod +x DiscordActivitySimulator-x86_64.AppImage
  ./DiscordActivitySimulator-x86_64.AppImage
  ```
- **Windows (`x64`)**: `DiscordActivitySimulator-Windows-x64.exe` (just double-click to run).

---

## Running from Source

No third-party Python packages (`pip`) are required — the app relies strictly on the Python 3 standard library + `tkinter`.

### Linux

Make sure your distribution's `tk` package is installed, then run `app.py`:

```bash
# Arch / Manjaro / CachyOS
sudo pacman -S tk

# Ubuntu / Debian
sudo apt install python3-tk

# Fedora
sudo dnf install python3-tkinter
```

```bash
git clone https://github.com/gcpadua/DiscordActivitySimulator.git
cd DiscordActivitySimulator
python3 app.py
```

### Windows

Install [Python 3](https://www.python.org/downloads/) (with **Add Python to PATH** and **tcl/tk and IDLE** enabled), then run:

```powershell
git clone https://github.com/gcpadua/DiscordActivitySimulator.git
cd DiscordActivitySimulator
py -3 app.py
```

---

## Building from Source

The repository includes build scripts to automate packaging on both Linux and Windows, as well as a **GitHub Actions workflow** (`.github/workflows/release.yml`) that automatically builds both binaries and publishes a GitHub Release whenever a `v*` tag (e.g., `v0.1.2`) is pushed:

```bash
git tag v0.1.2
git push origin v0.1.2
```

### Build for Linux (`x86_64` AppImage)

**Prerequisites:** `python3`, `tkinter` (`tk`), `gcc` (or `cc`), and `curl`.

#### Using the automated script (recommended)

```bash
chmod +x buildAppimage.sh
./buildAppimage.sh
```

To automatically clean up temporary build directories (`.build-tools/` and `.build-venv/`) after building:

```bash
./buildAppimage.sh --clean
```

The output binary will be created at:

```text
dist/DiscordActivitySimulator-x86_64.AppImage
```

#### Manual steps (optional)

1. Compile the minimal `stub_bin` binary from the C source in `simulator.py` using `gcc -O2 -s`.
2. Create a virtual environment and install PyInstaller:
   ```bash
   python3 -m venv .build-venv
   .build-venv/bin/pip install pyinstaller
   ```
3. Bundle the application (`--onedir`) including `stub_bin`:
   ```bash
   .build-venv/bin/pyinstaller --noconfirm --clean --onedir --windowed \
     --name DiscordActivitySimulator --add-binary stub_bin:. app.py
   ```
4. Assemble `AppDir` (`AppRun`, `.desktop`, `256x256` PNG icon) and package it with [`appimagetool`](https://github.com/AppImage/appimagetool/releases).

---

### Build for Windows (`x64` `.exe`)

**Prerequisites:** Windows 10/11 (64-bit) with [Python 3](https://www.python.org/downloads/) installed (including `pip` and `tcl/tk`).

#### Using the automated script (recommended)

Open **PowerShell** in the project directory and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\buildExe.ps1
```

To automatically remove temporary build files afterwards:

```powershell
powershell -ExecutionPolicy Bypass -File .\buildExe.ps1 -Clean
```

The output binary will be created at:

```text
dist\DiscordActivitySimulator-Windows-x64.exe
```

#### Manual steps (optional)

```powershell
py -3 -m venv .build-venv-win
.\.build-venv-win\Scripts\python.exe -m pip install pyinstaller
.\.build-venv-win\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name DiscordActivitySimulator-Windows-x64 app.py
```

---

## How It Works

- **Linux & Proton games (`.exe`)**:
  - On Linux, Discord scans `/proc/<pid>/exe` and `/proc/<pid>/cmdline` and matches process paths against its database of detectable executables (both `linux` and `win32`).
  - Instead of symlinks or scripts, this tool uses a real, tiny native ELF binary (`stub_bin`, ~16 KB, 0% CPU using `pause()`) copied to the exact target executable path — including `.exe` filenames, since the Linux kernel executes ELF binaries regardless of file extension.
  - The Linux AppImage already bundles a pre-compiled `stub_bin`.
- **Windows**:
  - The frozen executable copies itself to the temporary target game path and launches in hidden headless mode (`--dummy` with `CREATE_NO_WINDOW`), requiring no compiler on the machine.
  - On stop, it terminates the full process tree (`taskkill /F /T`) and safely deletes the temporary directory.

## Notes for Discord on Linux

- Make sure **User Settings → Activity Privacy → Display current activity as a status message** is enabled in Discord.
- **Flatpak Discord**: Flatpak's default sandbox restricts access to host `/proc` entries, breaking automatic process detection. Native distribution packages (`.deb`, `.rpm`, Arch package) or clients like Vesktop/arRPC are recommended for Linux game detection.
