"""Запуск сборок VODKA 0.9.2 / vodka-continued 1.1.2 / LMB v0.9.1 без конфликта ядра."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from config_io import parse_ini
from detect_fork import ForkInfo

_DETACHED_FLAGS = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def _read_lmb_language(fork: ForkInfo) -> str:
    """Прочитать выбранный язык из settings.ini LMB (по умолчанию 'ru')."""
    ini = parse_ini(fork.settings_ini)
    lang = ini.get("picture", {}).get("language", "").strip().lower()
    if lang in ("ru", "en"):
        return lang
    return "ru"


def _sync_vodka_launcher_exe(fork: ForkInfo, exe_path: Path) -> None:
    """Синхронизировать paths.larpExe в launcher-config.json под выбранное ядро."""
    lc_path = fork.launcher_config_json
    if not lc_path or not lc_path.exists():
        return
    try:
        lc = json.loads(lc_path.read_text(encoding="utf-8"))
        paths = lc.setdefault("paths", {})
        paths["larpExe"] = str(exe_path)
        lc_path.write_text(json.dumps(lc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except Exception:
        pass


def _read_vodka_launch_info(fork: ForkInfo) -> tuple[Path | None, str]:
    """Вернуть (game_exe, console) из launcher-config.json."""
    lc_path = fork.launcher_config_json
    game_dir = fork.root_dir / "Game"
    console = "series-s"
    if lc_path and lc_path.exists():
        try:
            lc = json.loads(lc_path.read_text(encoding="utf-8"))
            gd = lc.get("paths", {}).get("gameDir")
            if gd:
                game_dir = Path(gd)
            console = str(lc.get("launch", {}).get("console", console))
        except Exception:
            pass
    game_exe = game_dir / "game_scarlett_master.exe"
    return (game_exe if game_exe.exists() else None), console


def _spawn_detached(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> None:
    subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=_DETACHED_FLAGS if os.name == "nt" else 0,
        close_fds=True,
    )


def launch_fork(fork: ForkInfo, open_native_launcher: bool = False) -> tuple[bool, str]:
    """Запустить выбранную сборку (напрямую или её родной лаунчер)."""
    root = fork.root_dir
    if not root.exists():
        return False, f"Папка не найдена: {root}"

    try:
        if fork.fork_id == "lmb_091":
            if open_native_launcher:
                launcher_exe = root / "larp-launcher.exe"
                if not launcher_exe.exists():
                    return False, "Не найден larp-launcher.exe"
                _spawn_detached([str(launcher_exe)], root)
                return True, "Запущен лаунчер LMB."

            larp_exe = root / "larp.exe"
            if not larp_exe.exists():
                return False, "Не найден larp.exe"

            game_dir = ""
            gd_file = root / "larp-game-dir.txt"
            if gd_file.exists():
                game_dir = gd_file.read_text(encoding="utf-8", errors="replace").strip()

            env = os.environ.copy()
            if game_dir:
                env["LARP_GAME_DIR"] = game_dir
            env["LARP_CACHE_DIR"] = str(root / "cache")
            env["LARP_STREAMLINE_DIR"] = str(root / "bin" / "streamline")
            env["LARP_DLSS_PATH"] = str(root / "bin" / "streamline")
            env["LARP_FSR_PATH"] = str(root / "bin" / "fsr")
            env["LARP_XESS_PATH"] = str(root / "bin" / "xess")
            env["LARP_LANGUAGE"] = _read_lmb_language(fork)

            _spawn_detached([str(larp_exe)], root, env=env)
            return True, "Запущен LMB v0.9.1."

        # VODKA 0.9.2 или vodka-continued 1.1.2
        is_vc = fork.fork_id == "vc_112"
        core_exe = root / ("vodka-continued.exe" if is_vc else "vodka.exe")
        native_launcher = root / ("vodka-continued-launcher.exe" if is_vc else "vodka-launcher.exe")

        if core_exe.exists():
            _sync_vodka_launcher_exe(fork, core_exe)

        if open_native_launcher:
            if not native_launcher.exists():
                return False, f"Не найден {native_launcher.name}"
            _spawn_detached([str(native_launcher)], root)
            return True, f"Запущен {native_launcher.name}."

        if not core_exe.exists():
            return False, f"Не найден {core_exe.name}"

        game_exe, console = _read_vodka_launch_info(fork)
        if not game_exe:
            # Безопасный фолбэк — открыть родной лаунчер с синхронизированным ядром
            if native_launcher.exists():
                _spawn_detached([str(native_launcher)], root)
                return True, f"Путь к игре не найден; открыт {native_launcher.name}."
            return False, "Не найден game_scarlett_master.exe."

        env = os.environ.copy()
        dlss_dir = root / "dlss"
        if dlss_dir.exists():
            env["LARP_DLSS_PATH"] = str(dlss_dir)

        cmd = [str(core_exe), str(game_exe), "--console", console]
        _spawn_detached(cmd, root, env=env)
        return True, f"Запущен {fork.display_name}."
    except Exception as exc:
        return False, f"Ошибка запуска: {exc}"
