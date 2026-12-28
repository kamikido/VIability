"""Определение установленного форка и автопоиск без хардкода личных путей."""

from __future__ import annotations

import ctypes
import json
import os
import re
import string
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from app_paths import get_state_file


@dataclass
class ForkInfo:
    fork_id: str          # vodka_092 | vc_112 | lmb_091 | unknown
    display_name: str
    root_dir: Path
    settings_ini: Path | None = None
    launcher_config_json: Path | None = None
    lmb_toml: Path | None = None
    experimental: bool = False
    note: str = ""


def _load_state() -> dict[str, list[str]]:
    state_file = get_state_file()
    if not state_file.exists():
        return {"folders": [], "hidden_folders": []}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        folders = [str(p) for p in data.get("folders", []) if isinstance(p, str)]
        hidden = [str(p) for p in data.get("hidden_folders", []) if isinstance(p, str)]
        return {"folders": folders, "hidden_folders": hidden}
    except Exception:
        return {"folders": [], "hidden_folders": []}


def _save_state(folders: list[str], hidden_folders: list[str]) -> None:
    state_file = get_state_file()
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(
            json.dumps(
                {"folders": folders, "hidden_folders": hidden_folders},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
    except Exception:
        pass


def load_saved_folders() -> list[str]:
    return _load_state()["folders"]


def load_hidden_folders() -> list[str]:
    return _load_state()["hidden_folders"]


def save_folders(folders: list[str]) -> None:
    state = _load_state()
    _save_state(folders, state["hidden_folders"])


def add_saved_folder(folder: str | Path) -> None:
    """Добавить папку в сохранённый список и убрать её из скрытых, если была там."""
    target = str(Path(folder).resolve())
    state = _load_state()
    folders = state["folders"]
    if target not in [str(Path(p).resolve()) for p in folders]:
        folders.append(target)
    hidden = [p for p in state["hidden_folders"] if str(Path(p).resolve()) != target]
    _save_state(folders, hidden)


def remove_saved_folder(folder: str | Path) -> None:
    """Убрать папку из списка (в том числе автонайденную в Games\\*), не удаляя файлы с диска."""
    target = str(Path(folder).resolve())
    state = _load_state()
    folders = [p for p in state["folders"] if str(Path(p).resolve()) != target]
    hidden = state["hidden_folders"]
    if target not in [str(Path(p).resolve()) for p in hidden]:
        hidden.append(target)
    _save_state(folders, hidden)


def clear_hidden_folders() -> None:
    """Сбросить список скрытых папок (чтобы автопоиск снова показал их)."""
    state = _load_state()
    if state["hidden_folders"]:
        _save_state(state["folders"], [])


def _read_pe_version(exe_path: Path) -> str | None:
    """Прочитать ProductVersion/FileVersion из ресурсов PE-файла на Windows (без subprocess)."""
    if sys.platform != "win32" or not exe_path.exists():
        return None
    try:
        version_dll = ctypes.windll.version
        path_str = str(exe_path)
        size = version_dll.GetFileVersionInfoSizeW(path_str, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not version_dll.GetFileVersionInfoW(path_str, 0, size, buf):
            return None

        class _VSFixedFileInfo(ctypes.Structure):
            _fields_ = [
                ("dwSignature", wintypes.DWORD),
                ("dwStrucVersion", wintypes.DWORD),
                ("dwFileVersionMS", wintypes.DWORD),
                ("dwFileVersionLS", wintypes.DWORD),
                ("dwProductVersionMS", wintypes.DWORD),
                ("dwProductVersionLS", wintypes.DWORD),
                ("dwFileFlagsMask", wintypes.DWORD),
                ("dwFileFlags", wintypes.DWORD),
                ("dwFileOS", wintypes.DWORD),
                ("dwFileType", wintypes.DWORD),
                ("dwFileSubtype", wintypes.DWORD),
                ("dwFileDateMS", wintypes.DWORD),
                ("dwFileDateLS", wintypes.DWORD),
            ]

        ptr = ctypes.c_void_p()
        length = wintypes.UINT()
        if not version_dll.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return None
        if not ptr.value or length.value < ctypes.sizeof(_VSFixedFileInfo):
            return None
        info = ctypes.cast(ptr, ctypes.POINTER(_VSFixedFileInfo)).contents
        if info.dwSignature != 0xFEEF04BD:
            return None
        ms = info.dwProductVersionMS or info.dwFileVersionMS
        ls = info.dwProductVersionLS or info.dwFileVersionLS
        major = (ms >> 16) & 0xFFFF
        minor = ms & 0xFFFF
        build = (ls >> 16) & 0xFFFF
        rev = ls & 0xFFFF
        if major == 0 and minor == 0 and build == 0 and rev == 0:
            return None
        if rev:
            return f"{major}.{minor}.{build}.{rev}"
        return f"{major}.{minor}.{build}"
    except Exception:
        return None


def _read_changelog_version(root: Path) -> str | None:
    """Извлечь верхнюю версию из CHANGELOG.md (например, '## 1.1.3 - ...')."""
    cl = root / "CHANGELOG.md"
    if not cl.exists():
        return None
    try:
        head = cl.read_text(encoding="utf-8", errors="ignore")[:2048]
        m = re.search(r"(?m)^##\s*v?(\d+\.\d+(?:\.\d+)?)\b", head)
        if m:
            return m.group(1)
    except Exception:
        pass
    return None


def _detect_vc_display_name(root: Path) -> str:
    ver = _read_pe_version(root / "vodka-continued.exe") or _read_changelog_version(root)
    return f"vodka-continued {ver}" if ver else "vodka-continued"


def _detect_vodka_display_name(root: Path) -> str:
    ver = _read_pe_version(root / "vodka.exe")
    if not ver and not (root / "vodka-continued.exe").exists():
        ver = _read_changelog_version(root)
    return f"VODKA {ver}" if ver else "VODKA 0.9.2"


def _detect_lmb_display_name(root: Path) -> str:
    ver = _read_pe_version(root / "larp.exe") or _read_changelog_version(root)
    if not ver:
        m = re.search(r"(\d+\.\d+(?:\.\d+)?)", root.name)
        ver = m.group(1) if m else "0.9.1"
    return f"LMB v{ver} (Moonshot)"


def detect_fork(folder: str | Path) -> ForkInfo:
    root = Path(folder).resolve()
    if not root.exists():
        return ForkInfo(
            fork_id="unknown",
            display_name="Папка не найдена",
            root_dir=root,
            note="Укажи существующую папку с установленным форком.",
        )

    appdata = Path(os.environ.get("APPDATA", ""))
    localappdata = Path(os.environ.get("LOCALAPPDATA", ""))

    # LMB v0.9.x (Moonshot)
    if (root / "larp.exe").exists() or (root / "lmb.toml").exists():
        lmb_settings = localappdata / "larp" / "data" / "7952987A" / "settings.ini"
        return ForkInfo(
            fork_id="lmb_091",
            display_name=_detect_lmb_display_name(root),
            root_dir=root,
            settings_ini=lmb_settings,
            lmb_toml=root / "lmb.toml",
            experimental=False,
            note="",
        )

    # VODKA / vodka-continued
    vc_exe = root / "vodka-continued.exe"
    vodka_exe = root / "vodka.exe"
    if vc_exe.exists() or vodka_exe.exists():
        settings_ini = root / "data" / "7952987A" / "settings.ini"
        launcher_cfg = appdata / "app.skuza.vodka" / "launcher-config.json"
        if vc_exe.exists() and not vodka_exe.exists():
            return ForkInfo(
                fork_id="vc_112",
                display_name=_detect_vc_display_name(root),
                root_dir=root,
                settings_ini=settings_ini,
                launcher_config_json=launcher_cfg if launcher_cfg.exists() else None,
            )
        return ForkInfo(
            fork_id="vodka_092",
            display_name=_detect_vodka_display_name(root),
            root_dir=root,
            settings_ini=settings_ini,
            launcher_config_json=launcher_cfg if launcher_cfg.exists() else None,
        )

    return ForkInfo(
        fork_id="unknown",
        display_name="Неизвестная папка",
        root_dir=root,
        note="Не найдены vodka.exe, vodka-continued.exe или larp.exe.",
    )


def expand_folder_to_forks(folder: str | Path) -> list[ForkInfo]:
    """Если в одной папке лежат и VODKA 0.9.2, и vodka-continued — вернуть оба пункта."""
    fk = detect_fork(folder)
    if fk.fork_id == "unknown":
        return []
    root = fk.root_dir
    if (root / "vodka.exe").exists() and (root / "vodka-continued.exe").exists():
        return [
            ForkInfo(
                fork_id="vodka_092",
                display_name=_detect_vodka_display_name(root),
                root_dir=root,
                settings_ini=fk.settings_ini,
                launcher_config_json=fk.launcher_config_json,
            ),
            ForkInfo(
                fork_id="vc_112",
                display_name=_detect_vc_display_name(root),
                root_dir=root,
                settings_ini=fk.settings_ini,
                launcher_config_json=fk.launcher_config_json,
            ),
        ]
    return [fk]


def _scan_generic_games_dirs() -> list[Path]:
    """Безопасный автопоиск ?:\\Games\\* (до 2 уровней) без хардкода личных путей."""
    hits: list[Path] = []
    markers = ("vodka.exe", "vodka-continued.exe", "larp.exe")
    for letter in string.ascii_uppercase:
        games_dir = Path(f"{letter}:\\Games")
        if not games_dir.exists() or not games_dir.is_dir():
            continue
        try:
            for child in games_dir.iterdir():
                if not child.is_dir() or child.name.startswith("_") or "backup" in child.name.lower():
                    continue
                if any((child / m).exists() for m in markers):
                    hits.append(child)
                    continue
                # Второй уровень (например Games\LMB\LarpMoreBetter-0.9.1)
                try:
                    for sub in child.iterdir():
                        if sub.is_dir() and not sub.name.startswith("_") and "backup" not in sub.name.lower():
                            if any((sub / m).exists() for m in markers):
                                hits.append(sub)
                except PermissionError:
                    pass
        except PermissionError:
            pass
    return hits


def discover_forks() -> list[ForkInfo]:
    """Собрать список форков из сохранённых папок и автопоиска Games (учитывая скрытые)."""
    seen: set[Path] = set()
    result: list[ForkInfo] = []

    state = _load_state()
    hidden = {Path(p).resolve() for p in state["hidden_folders"]}

    raw_paths: list[Path] = [Path(p) for p in state["folders"]]
    raw_paths.extend(_scan_generic_games_dirs())

    for p in raw_paths:
        if not p.exists():
            continue
        rp = p.resolve()
        if rp in seen or rp in hidden:
            continue
        seen.add(rp)
        result.extend(expand_folder_to_forks(rp))
    return result
