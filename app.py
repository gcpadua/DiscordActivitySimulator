#!/usr/bin/env python3
"""Simple Tkinter GUI to simulate running games/apps so Discord detects them on Linux/Proton."""

from __future__ import annotations

import signal
import sys
import threading
import time
from pathlib import Path

# Fast headless dummy mode used when the frozen Windows/Linux executable is copied
# under a target game's filename (e.g. MonsterHunterWilds.exe --dummy).
if "--dummy" in sys.argv:
    _stop_dummy = False

    def _on_dummy_sig(*_args) -> None:
        global _stop_dummy
        _stop_dummy = True

    for _sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if _sig is not None:
            try:
                signal.signal(_sig, _on_dummy_sig)
            except Exception:
                pass

    try:
        while not _stop_dummy:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    raise SystemExit(0)

try:
    import tkinter as tk
    from tkinter import messagebox
except ImportError as exc:
    sys.stderr.write(
        f"Erro ao importar tkinter: {exc}\n"
        "Instale o pacote Tk do sistema:\n"
        "  Arch / Manjaro / CachyOS: sudo pacman -S tk\n"
        "  Ubuntu / Debian:          sudo apt install python3-tk\n"
        "  Fedora:                   sudo dnf install python3-tkinter\n"
    )
    raise SystemExit(1) from exc

from simulator import (
    BUILTIN_APPS,
    ActivitySimulator,
    GameAlreadyInstalledError,
    KnownApp,
    fetch_discord_apps,
    find_known_app_by_executable,
    load_cached_discord_apps,
    merge_app_lists,
    normalize_executable_path,
)
from steam import SteamCheckResult, check_steam_game

MAX_VISIBLE_ITEMS = 300

# Discord-inspired dark palette
BG = "#1e1f22"
CARD_BG = "#2b2d31"
INPUT_BG = "#111214"
BORDER = "#3f4147"
FG = "#f2f3f5"
MUTED = "#949ba4"
SECTION = "#b5bac1"
ACCENT = "#5865f2"
ACCENT_ACTIVE = "#4752c4"
DANGER = "#da373c"
DANGER_ACTIVE = "#a1282c"
BTN_BG = "#4e5058"
BTN_ACTIVE = "#6d6f78"
GREEN = "#23a559"


class MainApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Discord Activity Simulator")
        self.root.geometry("600x620")
        self.root.minsize(480, 480)
        self.root.configure(bg=BG)

        self.simulator = ActivitySimulator()
        self._all_apps: list[KnownApp] = merge_app_lists(
            BUILTIN_APPS, load_cached_discord_apps()
        )
        self._visible_apps: list[KnownApp] = []
        self._selected_app: KnownApp | None = None
        self._checking_steam = False
        self._fetching_discord = False
        self._closing = False

        self._build_ui()
        self._refresh_list()
        self._update_status_ui()
        self._schedule_tick()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        container = tk.Frame(self.root, bg=BG)
        container.pack(fill=tk.BOTH, expand=True, padx=16, pady=14)

        # --- Status card ---
        status_card = tk.Frame(
            container,
            bg=CARD_BG,
            highlightbackground=BORDER,
            highlightthickness=1,
            padx=12,
            pady=10,
        )
        status_card.pack(fill=tk.X, pady=(0, 12))

        status_left = tk.Frame(status_card, bg=CARD_BG)
        status_left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.status_title = tk.Label(
            status_left,
            text="●  Parado",
            bg=CARD_BG,
            fg=MUTED,
            font=("Sans", 11, "bold"),
            anchor="w",
        )
        self.status_title.pack(fill=tk.X)

        self.status_detail = tk.Label(
            status_left,
            text="Selecione um jogo da lista ou informe o nome do executável e clique em Iniciar.",
            bg=CARD_BG,
            fg=MUTED,
            font=("Sans", 9),
            anchor="w",
            justify=tk.LEFT,
            wraplength=440,
        )
        self.status_detail.pack(fill=tk.X, pady=(2, 0))

        self.stop_btn = tk.Button(
            status_card,
            text="Parar",
            command=self._stop_simulation,
            bg=DANGER,
            fg="#ffffff",
            activebackground=DANGER_ACTIVE,
            activeforeground="#ffffff",
            disabledforeground="#72767d",
            relief=tk.FLAT,
            bd=0,
            padx=16,
            pady=7,
            font=("Sans", 10, "bold"),
            cursor="hand2",
            state=tk.DISABLED,
        )
        self.stop_btn.pack(side=tk.RIGHT, padx=(10, 0))

        # --- Manual executable input ---
        tk.Label(
            container,
            text="EXECUTÁVEL PARA SIMULAR (LINUX OU .EXE WINDOWS/PROTON)",
            bg=BG,
            fg=SECTION,
            font=("Sans", 8, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 4))

        exe_row = tk.Frame(container, bg=BG)
        exe_row.pack(fill=tk.X, pady=(0, 12))

        self.exe_var = tk.StringVar()
        self.exe_entry = tk.Entry(
            exe_row,
            textvariable=self.exe_var,
            bg=INPUT_BG,
            fg=FG,
            insertbackground=FG,
            relief=tk.FLAT,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            highlightthickness=1,
            font=("Sans", 10),
        )
        self.exe_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 8))
        self.exe_entry.bind("<Key>", self._on_manual_edit)
        self.exe_entry.bind("<Return>", lambda _e: self._start_simulation())

        self.start_btn = tk.Button(
            exe_row,
            text="Iniciar",
            command=self._start_simulation,
            bg=ACCENT,
            fg="#ffffff",
            activebackground=ACCENT_ACTIVE,
            activeforeground="#ffffff",
            disabledforeground="#b5bac1",
            relief=tk.FLAT,
            bd=0,
            width=12,
            pady=6,
            font=("Sans", 10, "bold"),
            cursor="hand2",
        )
        self.start_btn.pack(side=tk.RIGHT)

        # --- Known applications section ---
        known_header = tk.Frame(container, bg=BG)
        known_header.pack(fill=tk.X, pady=(0, 6))

        self.known_label = tk.Label(
            known_header,
            text="APLICATIVOS CONHECIDOS",
            bg=BG,
            fg=SECTION,
            font=("Sans", 8, "bold"),
            anchor="w",
        )
        self.known_label.pack(side=tk.LEFT)

        self.sync_btn = tk.Button(
            known_header,
            text="Baixar lista completa do Discord",
            command=self._fetch_full_list,
            bg=BTN_BG,
            fg="#ffffff",
            activebackground=BTN_ACTIVE,
            activeforeground="#ffffff",
            disabledforeground="#72767d",
            relief=tk.FLAT,
            bd=0,
            padx=10,
            pady=4,
            font=("Sans", 9, "bold"),
            cursor="hand2",
        )
        self.sync_btn.pack(side=tk.RIGHT)

        # Search box
        search_row = tk.Frame(container, bg=BG)
        search_row.pack(fill=tk.X, pady=(0, 8))

        tk.Label(
            search_row,
            text="Filtrar:",
            bg=BG,
            fg=MUTED,
            font=("Sans", 9),
        ).pack(side=tk.LEFT, padx=(0, 6))

        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_args: self._refresh_list())
        self.search_entry = tk.Entry(
            search_row,
            textvariable=self.search_var,
            bg=INPUT_BG,
            fg=FG,
            insertbackground=FG,
            relief=tk.FLAT,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            highlightthickness=1,
            font=("Sans", 10),
        )
        self.search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)

        # Scrollable list
        list_frame = tk.Frame(
            container,
            bg=CARD_BG,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        list_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        scrollbar = tk.Scrollbar(list_frame, orient=tk.VERTICAL)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.app_listbox = tk.Listbox(
            list_frame,
            bg=CARD_BG,
            fg=FG,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
            activestyle="none",
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            font=("Sans", 10),
            yscrollcommand=scrollbar.set,
        )
        self.app_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=4, pady=4)
        scrollbar.config(command=self.app_listbox.yview)

        self.app_listbox.bind("<<ListboxSelect>>", self._on_item_selected)
        self.app_listbox.bind("<Double-Button-1>", self._on_item_double_clicked)

        # --- Footer hint ---
        self.footer_label = tk.Label(
            container,
            text=(
                "Jogos da Steam são verificados automaticamente: se já estiverem instalados, "
                "um aviso é exibido sem alterar nada; se não, a estrutura temporária é criada e removida ao parar."
            ),
            bg=BG,
            fg=MUTED,
            font=("Sans", 9),
            anchor="w",
            justify=tk.LEFT,
            wraplength=560,
        )
        self.footer_label.pack(fill=tk.X)

    def _on_manual_edit(self, event=None) -> None:
        if event is not None and event.keysym in ("Return", "Tab", "Shift_L", "Shift_R"):
            return
        self._selected_app = None

    def _get_selected_app_from_listbox(self) -> KnownApp | None:
        selection = self.app_listbox.curselection()
        if not selection:
            return None
        idx = selection[0]
        if 0 <= idx < len(self._visible_apps):
            return self._visible_apps[idx]
        return None

    def _on_item_selected(self, _event=None) -> None:
        app = self._get_selected_app_from_listbox()
        if app is not None:
            self._selected_app = app
            self.exe_var.set(app.executable)

    def _on_item_double_clicked(self, _event=None) -> None:
        if self._checking_steam:
            return
        self._on_item_selected()
        self._start_simulation()

    def _refresh_list(self) -> None:
        query = self.search_var.get().strip().lower()
        if query:
            matches = [
                a for a in self._all_apps
                if query in a.name.lower() or query in a.executable.lower()
            ]
        else:
            matches = self._all_apps

        self._visible_apps = matches[:MAX_VISIBLE_ITEMS]
        self.app_listbox.delete(0, tk.END)

        for app in self._visible_apps:
            tag = "Linux" if app.platform == "linux" else "Win/Proton"
            steam_badge = " • Steam" if app.steam_app_id else ""
            self.app_listbox.insert(
                tk.END, f" {app.name}  [{tag}{steam_badge}]  —  {app.executable}"
            )

        total = len(matches)
        if total > MAX_VISIBLE_ITEMS:
            self.known_label.config(
                text=f"APLICATIVOS CONHECIDOS (MOSTRANDO {MAX_VISIBLE_ITEMS} DE {total} — FILTRE PARA REFINAR)"
            )
        else:
            self.known_label.config(text=f"APLICATIVOS CONHECIDOS ({total})")

    def _set_checking_state(self, checking: bool) -> None:
        self._checking_steam = checking
        self.start_btn.config(
            state=tk.DISABLED if checking else tk.NORMAL,
            text="Verificando..." if checking else "Iniciar",
        )
        if checking:
            self.footer_label.config(text="Consultando a API da Steam e bibliotecas locais...")

    def _start_simulation(self) -> None:
        if self._checking_steam:
            return

        raw_exe = self.exe_var.get().strip()
        if not raw_exe:
            messagebox.showwarning(
                "Executável vazio",
                "Digite o nome do executável ou selecione um jogo da lista.",
                parent=self.root,
            )
            return

        try:
            normalized_exe = normalize_executable_path(raw_exe)
        except ValueError as exc:
            messagebox.showwarning("Executável inválido", str(exc), parent=self.root)
            return

        matched_app: KnownApp | None = None
        if self._selected_app and self._selected_app.executable == raw_exe:
            matched_app = self._selected_app
        else:
            matched_app = find_known_app_by_executable(normalized_exe, self._all_apps)

        display_name = matched_app.name if matched_app else None
        arguments = matched_app.arguments if matched_app else ""
        steam_app_id = matched_app.steam_app_id if matched_app else None
        ignore_dirs = self.simulator.active_temp_dirs()

        self._set_checking_state(True)

        def _worker() -> None:
            result = check_steam_game(
                display_name=display_name,
                executable=normalized_exe,
                steam_app_id=steam_app_id,
                ignore_dirs=ignore_dirs,
            )
            if not self._closing:
                self.root.after(
                    0,
                    lambda: self._on_steam_check_finished(
                        normalized_exe, display_name, arguments, steam_app_id, result
                    ),
                )

        threading.Thread(target=_worker, daemon=True).start()

    def _on_steam_check_finished(
        self,
        raw_exe: str,
        display_name: str | None,
        arguments: str,
        steam_app_id: int | None,
        steam_result: SteamCheckResult,
    ) -> None:
        if self._closing:
            return

        self._set_checking_state(False)

        if steam_result.installed and steam_result.game is not None:
            installed_info = (
                f"\nPasta detectada: {steam_result.installed_path}"
                if steam_result.installed_path
                else ""
            )
            self.footer_label.config(
                text=f"Aviso: {steam_result.game.name} já está instalado na Steam. Nenhuma ação executada."
            )
            messagebox.showwarning(
                "Jogo já instalado na Steam",
                f'O jogo "{steam_result.game.name}" (AppID {steam_result.game.appid}) '
                f"já está instalado na sua Steam.{installed_info}\n\n"
                "Nenhuma pasta temporária foi criada e nada foi iniciado.",
                parent=self.root,
            )
            self._update_status_ui()
            return

        try:
            sim = self.simulator.start(
                raw_exe,
                display_name=display_name,
                arguments=arguments,
                steam_app_id=steam_app_id,
                steam_result=steam_result,
            )
        except GameAlreadyInstalledError as exc:
            self.footer_label.config(
                text=f"Aviso: {exc.steam_game.name} já está instalado na Steam."
            )
            messagebox.showwarning("Jogo já instalado na Steam", str(exc), parent=self.root)
            self._update_status_ui()
            return
        except Exception as exc:
            messagebox.showerror("Erro ao iniciar simulação", str(exc), parent=self.root)
            self._update_status_ui()
            return

        if sim.steam_game and sim.uses_steam_dir:
            self.footer_label.config(
                text=f"Estrutura temporária Steam criada em: {sim.run_dir} (será removida ao parar)."
            )
        elif sim.steam_game:
            self.footer_label.config(
                text=f"Steam AppID {sim.steam_game.appid} detectado (Steam local não encontrada; usando cache temporário)."
            )
        elif steam_result.api_error:
            self.footer_label.config(
                text="Não foi possível consultar a API da Steam; iniciado na pasta temporária padrão."
            )
        else:
            self.footer_label.config(
                text="Jogo não encontrado na Steam; iniciado na pasta temporária padrão."
            )

        self._update_status_ui()

    def _stop_simulation(self) -> None:
        self.simulator.stop()
        self.footer_label.config(text="Simulação encerrada e arquivos temporários removidos.")
        self._update_status_ui()

    def _update_status_ui(self) -> None:
        sim = self.simulator.current
        if sim is None:
            self.status_title.config(text="●  Parado", fg=MUTED)
            self.status_detail.config(
                text="Selecione um jogo da lista ou informe o nome do executável e clique em Iniciar."
            )
            self.stop_btn.config(state=tk.DISABLED, bg="#35373c")
            return

        elapsed = int(time.time() - sim.started_at)
        hours, rem = divmod(elapsed, 3600)
        minutes, seconds = divmod(rem, 60)

        steam_tag = f"  •  Steam AppID {sim.steam_game.appid}" if sim.steam_game else ""
        self.status_title.config(text=f"●  Simulando: {sim.display_name}", fg=GREEN)
        self.status_detail.config(
            text=(
                f"PID {sim.process.pid}  •  Tempo: {hours:02d}:{minutes:02d}:{seconds:02d}{steam_tag}\n"
                f"Caminho: {sim.full_path}"
            )
        )
        self.stop_btn.config(state=tk.NORMAL, bg=DANGER)

    def _schedule_tick(self) -> None:
        if not self._closing:
            self._update_status_ui()
            self.root.after(1000, self._schedule_tick)

    def _fetch_full_list(self) -> None:
        if self._fetching_discord:
            return

        self._fetching_discord = True
        self.sync_btn.config(state=tk.DISABLED, text="Baixando...")

        def _worker() -> None:
            try:
                apps = fetch_discord_apps()
                if not self._closing:
                    self.root.after(0, lambda: self._on_discord_apps_loaded(apps))
            except Exception as exc:
                err_msg = str(exc)
                if not self._closing:
                    self.root.after(0, lambda: self._on_discord_apps_failed(err_msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_discord_apps_loaded(self, apps: list[KnownApp]) -> None:
        self._fetching_discord = False
        self._all_apps = merge_app_lists(BUILTIN_APPS, apps)
        self._refresh_list()
        self.sync_btn.config(state=tk.NORMAL, text="Atualizar lista do Discord")
        self.footer_label.config(
            text=f"Lista sincronizada com sucesso: {len(self._all_apps)} aplicativos disponíveis."
        )

    def _on_discord_apps_failed(self, error_msg: str) -> None:
        self._fetching_discord = False
        self.sync_btn.config(state=tk.NORMAL, text="Baixar lista completa do Discord")
        messagebox.showwarning(
            "Falha ao baixar lista",
            f"Não foi possível baixar a lista oficial do Discord:\n{error_msg}",
            parent=self.root,
        )

    def _on_close(self) -> None:
        self._closing = True
        self.simulator.stop()
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    app = MainApp(root)

    # Allow clean Ctrl+C exit when launched from a terminal.
    def _handle_sigint(*_args) -> None:
        app._on_close()

    signal.signal(signal.SIGINT, _handle_sigint)

    def _poll_signals() -> None:
        if not app._closing:
            root.after(250, _poll_signals)

    root.after(250, _poll_signals)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
