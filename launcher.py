"""Запуск сборок VODKA 0.9.2 / vodka-continued 1.1.2 / LMB v0.9.1 с проверкой старта и логом."""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

from app_paths import get_data_dir
from config_io import parse_ini
from detect_fork import ForkInfo

_SPAWN_FLAGS = 0x00000200  # CREATE_NEW_PROCESS_GROUP (без DETACHED_PROCESS, чтобы не ломать запуск)


def get_launch_log_path() -> Path:
    return get_data_dir() / "last_launch.log"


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


def _read_vodka_launch_info(fork: ForkInfo) -> tuple[Path | None, Path, Path, Path, str]:
    """Вернуть (game_exe, game_dir, data_dir, cache_dir, console) из launcher-config.json."""
    lc_path = fork.launcher_config_json
    game_dir = fork.root_dir / "Game"
    data_dir = fork.root_dir / "data"
    cache_dir = fork.root_dir / "cache"
    console = "series-s"
    if lc_path and lc_path.exists():
        try:
            lc = json.loads(lc_path.read_text(encoding="utf-8"))
            paths = lc.get("paths", {})
            if paths.get("gameDir"):
                game_dir = Path(paths["gameDir"])
            if paths.get("dataDir"):
                data_dir = Path(paths["dataDir"])
            if paths.get("cacheDir"):
                cache_dir = Path(paths["cacheDir"])
            console = str(lc.get("launch", {}).get("console", console))
        except Exception:
            pass
    game_exe = game_dir / "game_scarlett_master.exe"
    return (game_exe if game_exe.exists() else None), game_dir, data_dir, cache_dir, console


def build_vodka_command(core_exe: Path, game_exe: Path, console: str) -> list[str]:
    """Сформировать корректную команду `vodka run --execute --console <series-s|series-x> <exe>`."""
    safe_console = console if console in ("series-s", "series-x") else "series-x"
    return [str(core_exe), "run", "--execute", "--console", safe_console, str(game_exe)]


def _read_log_tail(log_path: Path, max_chars: int = 500) -> str:
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace").strip()
        if len(text) > max_chars:
            text = "…" + text[-max_chars:]
        return text
    except Exception:
        return ""


def _spawn_and_verify(
    cmd: list[str],
    cwd: Path,
    fork_id: str,
    env: dict[str, str] | None = None,
    check_exit: bool = True,
) -> tuple[bool, str]:
    """Запустить процесс с записью вывода в last_launch.log и короткой проверкой старта."""
    log_path = get_launch_log_path()
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        larp_env = {k: v for k, v in (env or {}).items() if k.startswith("LARP_")}
        header = (
            f"[{datetime.now().isoformat(timespec='seconds')}] fork={fork_id}\n"
            f"cwd={cwd}\n"
            f"cmd={cmd}\n"
            f"env={larp_env}\n"
            f"---\n"
        )
        log_file = log_path.open("w", encoding="utf-8", errors="replace")
        log_file.write(header)
        log_file.flush()
    except Exception:
        log_file = None

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_file if log_file is not None else subprocess.DEVNULL,
            stderr=subprocess.STDOUT if log_file is not None else subprocess.DEVNULL,
            creationflags=_SPAWN_FLAGS if os.name == "nt" else 0,
        )
    finally:
        if log_file is not None:
            log_file.close()

    if check_exit:
        time.sleep(0.8)
        code = proc.poll()
        if code is not None and code != 0:
            tail = _read_log_tail(log_path)
            details = f"\n\n{tail}" if tail else ""
            return False, f"Процесс завершился с кодом {code}.{details}\n\nЛог: {log_path}"

    return True, "Запущено."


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
                ok, err = _spawn_and_verify([str(launcher_exe)], root, fork.fork_id, check_exit=False)
                return (True, "Запущен лаунчер LMB.") if ok else (False, err)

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

            ok, err = _spawn_and_verify([str(larp_exe)], root, fork.fork_id, env=env)
            return (True, "Запущен LMB v0.9.1.") if ok else (False, err)

        # VODKA 0.9.2 или vodka-continued 1.1.2
        is_vc = fork.fork_id == "vc_112"
        core_exe = root / ("vodka-continued.exe" if is_vc else "vodka.exe")
        native_launcher = root / ("vodka-continued-launcher.exe" if is_vc else "vodka-launcher.exe")

        if core_exe.exists():
            _sync_vodka_launcher_exe(fork, core_exe)

        if open_native_launcher:
            if not native_launcher.exists():
                return False, f"Не найден {native_launcher.name}"
            ok, err = _spawn_and_verify([str(native_launcher)], root, fork.fork_id, check_exit=False)
            return (True, f"Запущен {native_launcher.name}.") if ok else (False, err)

        if not core_exe.exists():
            return False, f"Не найден {core_exe.name}"

        game_exe, game_dir, data_dir, cache_dir, console = _read_vodka_launch_info(fork)
        if not game_exe:
            if native_launcher.exists():
                ok, err = _spawn_and_verify([str(native_launcher)], root, fork.fork_id, check_exit=False)
                return (True, f"Путь к игре не найден; открыт {native_launcher.name}.") if ok else (False, err)
            return False, "Не найден game_scarlett_master.exe (укажи папку игры в родном лаунчере)."

        env = os.environ.copy()
        env["LARP_GAME_DIR"] = str(game_dir)
        env["LARP_DATA_DIR"] = str(data_dir)
        env["LARP_CACHE_DIR"] = str(cache_dir)
        dlss_dir = root / "dlss"
        if dlss_dir.exists():
            env["LARP_DLSS_PATH"] = str(dlss_dir)

        cmd = build_vodka_command(core_exe, game_exe, console)
        ok, err = _spawn_and_verify(cmd, root, fork.fork_id, env=env)
        return (True, f"Запущен {fork.display_name}.") if ok else (False, err)
    except Exception as exc:
        return False, f"Ошибка запуска: {exc}"
