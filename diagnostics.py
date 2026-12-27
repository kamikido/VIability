"""Поиск папок с логами и упаковка диагностического отчёта в ZIP.

Строго соблюдает изоляцию: bindings.ini, controls.ini и сохранения никогда
не читаются и не попадают в архив.
"""

from __future__ import annotations

import json
import os
import sys
import zipfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from app_paths import get_data_dir
from detect_fork import ForkInfo
from detect_system import SystemInfo, build_advisor_warnings, get_os_display_name
from profile_engine import RecommendationResult, step_name

_MAX_FILES_DEFAULT = 15
_MAX_BYTES_PER_FILE_DEFAULT = 10 * 1024 * 1024  # 10 МБ


def _is_dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_test"
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def get_reports_dir() -> Path:
    """Вернуть папку reports рядом с программой (или в AppData при read-only)."""
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    candidate = base / "reports"
    if _is_dir_writable(candidate):
        return candidate
    fallback = get_data_dir() / "reports"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def find_log_dirs(fork: ForkInfo) -> list[Path]:
    """Вернуть уникальные существующие папки, где могут лежать логи выбранного форка."""
    candidates: list[Path] = [
        fork.root_dir / "logs",
        fork.root_dir,
    ]
    appdata = os.environ.get("APPDATA", "")
    localappdata = os.environ.get("LOCALAPPDATA", "")

    if fork.fork_id == "lmb_091" and localappdata:
        candidates.append(Path(localappdata) / "larp" / "logs")
        candidates.append(Path(localappdata) / "larp")
    elif fork.fork_id in ("vodka_092", "vc_112") and appdata:
        candidates.append(Path(appdata) / "app.skuza.vodka" / "logs")
        candidates.append(Path(appdata) / "app.skuza.vodka")

    seen: set[str] = set()
    result: list[Path] = []
    for p in candidates:
        try:
            if not p.exists() or not p.is_dir():
                continue
            key = str(p.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            result.append(p)
        except Exception:
            continue
    return result


def _is_log_candidate(path: Path) -> bool:
    name = path.name.lower()
    if name.endswith(".log"):
        return True
    if name.endswith(".txt") and (name.startswith("crash") or name.startswith("error")):
        return True
    return False


def get_primary_log_dir(fork: ForkInfo) -> Path | None:
    """Вернуть наиболее подходящую папку с логами для открытия в Проводнике."""
    dirs = find_log_dirs(fork)
    for d in dirs:
        try:
            if any(p.is_file() and _is_log_candidate(p) for p in d.iterdir()):
                return d
        except Exception:
            continue
    for d in dirs:
        if d.name.lower() == "logs":
            return d
    if fork.root_dir.exists() and fork.root_dir.is_dir():
        return fork.root_dir
    return None


def collect_log_files(
    fork: ForkInfo,
    max_files: int = _MAX_FILES_DEFAULT,
    max_bytes_per_file: int = _MAX_BYTES_PER_FILE_DEFAULT,
) -> list[Path]:
    """Собрать свежие файлы логов (глубина 1 в найденных каталогах, без бэкапов)."""
    seen: set[str] = set()
    found: list[tuple[float, Path]] = []

    for d in find_log_dirs(fork):
        try:
            for item in d.iterdir():
                if not item.is_file():
                    continue
                if "_configurator_backup" in item.parts:
                    continue
                if not _is_log_candidate(item):
                    continue
                resolved_key = str(item.resolve()).lower()
                if resolved_key in seen:
                    continue
                stat = item.stat()
                if stat.st_size > max_bytes_per_file:
                    continue
                seen.add(resolved_key)
                found.append((stat.st_mtime, item))
        except Exception:
            continue

    found.sort(key=lambda pair: pair[0], reverse=True)
    return [p for _mtime, p in found[:max_files]]


def _unique_arcname(folder: str, filename: str, used: set[str]) -> str:
    candidate = f"{folder}/{filename}"
    if candidate not in used:
        used.add(candidate)
        return candidate
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    idx = 2
    while True:
        alt = f"{folder}/{stem}_{idx}{suffix}"
        if alt not in used:
            used.add(alt)
            return alt
        idx += 1


def export_diagnostics_zip(
    fork: ForkInfo,
    sys_info: SystemInfo,
    recommendation: RecommendationResult,
    target_dir: Path | None = None,
) -> tuple[bool, Path | None, str, int]:
    """Упаковать отчёт, графические конфиги (без bindings/controls) и свежие логи в ZIP."""
    if fork.fork_id == "unknown":
        return False, None, "Сначала выбери папку с установленным форком.", 0

    try:
        out_dir = target_dir if target_dir is not None else get_reports_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_path = out_dir / f"report_{fork.fork_id}_{stamp}.zip"

        report: dict[str, Any] = {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "fork_id": fork.fork_id,
            "fork_name": fork.display_name,
            "os": get_os_display_name(),
            "system": sys_info.to_dict(),
            "assessment": asdict(recommendation.assessment),
            "calibration": asdict(recommendation.calibration),
            "recommended_step": {
                "step_index": recommendation.step_index,
                "step_name": step_name(recommendation.step_index),
            },
            "warnings": build_advisor_warnings(sys_info, fork.fork_id),
        }

        log_files = collect_log_files(fork)
        used_names: set[str] = set()

        with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("system_report.json", json.dumps(report, indent=2, ensure_ascii=False) + "\n")

            for cfg_path in (fork.settings_ini, fork.launcher_config_json, fork.lmb_toml):
                if cfg_path and cfg_path.exists() and cfg_path.is_file():
                    arc = _unique_arcname("configs", cfg_path.name, used_names)
                    zf.write(cfg_path, arcname=arc)

            for lf in log_files:
                arc = _unique_arcname("logs", lf.name, used_names)
                zf.write(lf, arcname=arc)

        return True, zip_path, f"Отчёт сохранён: {zip_path}", len(log_files)
    except Exception as exc:
        return False, None, f"Ошибка создания архива: {exc}", 0
