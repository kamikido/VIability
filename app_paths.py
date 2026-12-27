"""Единое локальное хранилище пользовательского состояния и кэша.

Гарантирует, что собранный PyInstaller --onefile .exe не теряет настройки
и кэш после выхода (из-за временной папки _MEIxxxxx) и не захламляет
каталог программы.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_DIR_NAME = "viability"
LEGACY_APP_DIR_NAME = "vodka-configurator"
STATE_FILENAME = "configurator_state.json"
CACHE_FILENAME = "portwatch_cache.json"


def get_data_dir() -> Path:
    """Вернуть постоянную локальную папку данных пользователя."""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA")
        data_dir = Path(base) / APP_DIR_NAME if base else Path.home() / f".{APP_DIR_NAME}"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        data_dir = Path(xdg) / APP_DIR_NAME if xdg else Path.home() / f".{APP_DIR_NAME}"
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return data_dir


def _migrate_if_needed(filename: str, target: Path) -> None:
    """Однократная мягкая миграция из старой папки данных или каталога исходников."""
    if getattr(sys, "frozen", False):
        return
    try:
        if target.exists():
            return
        legacy = Path(__file__).parent / filename
        if legacy.exists() and legacy.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(legacy, target)
            return
        if os.name == "nt":
            base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA")
            if base:
                old_app_file = Path(base) / LEGACY_APP_DIR_NAME / filename
                if old_app_file.exists() and old_app_file.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(old_app_file, target)
    except Exception:
        pass


def get_state_file() -> Path:
    target = get_data_dir() / STATE_FILENAME
    _migrate_if_needed(STATE_FILENAME, target)
    return target


def get_cache_file() -> Path:
    target = get_data_dir() / CACHE_FILENAME
    _migrate_if_needed(CACHE_FILENAME, target)
    return target
