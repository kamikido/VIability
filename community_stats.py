"""Клиент открытой базы PortWatch VI Lab (только GET, кэш 72 ч, оффлайн-фолбэк).

Никакие данные пользователя не отправляются на сервер.
Реализует 5-уровневый каскад калибровки с фильтрацией выбросов и доверительным весом.
"""

from __future__ import annotations

import json
import re
import statistics
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app_paths import get_cache_file
from detect_system import SystemInfo
from hardware_scoring import (
    HardwareAssessment,
    evaluate_hardware,
    load_hardware_tiers,
    score_cpu,
    score_gpu,
    tier_from_score,
)

API_URL = "https://portwatch-vi.xyz/api/lab/samples"
CACHE_TTL_SECONDS = 72 * 60 * 60  # 3 дня

# Приоритетные группы build_id (точное совпадение id).
# Вторая группа — родственный форк для уровня 4 каскада.
_FORK_BUILD_GROUPS: dict[str, list[tuple[str, ...]]] = {
    "vodka_092": [("vodka", "vodka-0.9", "vodka-0.9.2"), ("vodka-continued",)],
    "vc_112": [("vodka-continued",), ("vodka", "vodka-0.9", "vodka-0.9.2")],
    "lmb_091": [("larp-more-better",)],
}

_MATCH_LABELS_RU = {
    "exact_gpu_cpu": "Точная GPU + тир CPU",
    "exact_gpu": "Точная GPU",
    "tier_neighbors": "Соседи по тиру (тот же вендор)",
    "related_fork": "Родственный форк",
    "none": "Оффлайн-расчёт по тирам",
}

_LEVEL_WEIGHTS = {
    "exact_gpu_cpu": 1.0,
    "exact_gpu": 0.85,
    "tier_neighbors": 0.65,
    "related_fork": 0.55,
    "none": 0.0,
}


@dataclass
class CommunityCalibration:
    median_fps: float | None = None
    median_low: float | None = None
    sample_count: int = 0
    match_level: str = "none"  # exact_gpu_cpu | exact_gpu | tier_neighbors | related_fork | none
    match_label_ru: str = "Оффлайн-расчёт по тирам"
    confidence: float = 0.0
    step_delta: int = 0


def _parse_gpu_signature(name: str) -> tuple[str, int | None]:
    """Нормализовать имя GPU в (базовая_модель, объём_vram_gb_или_None)."""
    s = name.lower()
    s = re.sub(r"\b(nvidia|geforce|amd|radeon|intel|graphics|gpu|series)\b", " ", s)
    vram_match = re.search(r"\b(\d{1,2})\s*gb\b", s)
    vram_gb = int(vram_match.group(1)) if vram_match else None
    if vram_match:
        s = s[: vram_match.start()] + " " + s[vram_match.end() :]
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split()), vram_gb


def _infer_vendor_from_name(name: str) -> str:
    low = name.lower()
    if any(t in low for t in ("nvidia", "geforce", "rtx", "gtx", "gt ")):
        return "nvidia"
    if any(t in low for t in ("amd", "radeon", "rx ")):
        return "amd"
    if any(t in low for t in ("intel", "arc")):
        return "intel"
    return "unknown"


def _vram_class(vram_gb: float | None) -> str | None:
    if vram_gb is None or vram_gb <= 0:
        return None
    if vram_gb <= 8.5:
        return "low"
    if vram_gb <= 12.5:
        return "mid"
    return "high"


def _match_gpu_indices(gpus: list[str], gpu_name: str, user_vram_gb: float = 0.0) -> set[int]:
    """Точное сопоставление модели GPU без смешивания Ti / Super / Laptop / VRAM."""
    target_base, target_vram = _parse_gpu_signature(gpu_name)
    if not target_base:
        return set()
    effective_vram = (
        target_vram if target_vram is not None else (int(round(user_vram_gb)) if user_vram_gb > 0 else None)
    )

    exact_vram: set[int] = set()
    close_vram: set[int] = set()
    no_vram: set[int] = set()
    any_same_base: set[int] = set()

    for idx, raw_name in enumerate(gpus):
        base, g_vram = _parse_gpu_signature(str(raw_name))
        if base != target_base:
            continue
        any_same_base.add(idx)
        if g_vram is None:
            no_vram.add(idx)
        elif effective_vram is not None:
            if g_vram == effective_vram:
                exact_vram.add(idx)
            elif abs(g_vram - effective_vram) <= 2:
                close_vram.add(idx)

    if exact_vram:
        return exact_vram | no_vram
    if close_vram:
        return close_vram | no_vram
    if no_vram:
        return no_vram
    return any_same_base


def _match_cpu_tier_indices(cpus: list[str], target_tier: str, tiers: dict[str, Any]) -> set[int]:
    """Найти индексы CPU в payload['cpus'] с тем же буквенным тиром."""
    matched: set[int] = set()
    for idx, raw_name in enumerate(cpus):
        c_score, _est = score_cpu(str(raw_name), tiers=tiers)
        if tier_from_score(c_score, tiers=tiers) == target_tier:
            matched.add(idx)
    return matched


def _match_neighbor_gpu_indices(
    gpus: list[str],
    sys_info: SystemInfo,
    assessment: HardwareAssessment,
    tiers: dict[str, Any],
    max_score_diff: float = 6.0,
) -> set[int]:
    """Найти индексы похожих GPU того же вендора и класса VRAM (±max_score_diff баллов)."""
    target_vendor = (
        sys_info.gpu_vendor
        if sys_info.gpu_vendor in ("nvidia", "amd", "intel")
        else _infer_vendor_from_name(sys_info.gpu_name)
    )
    if target_vendor == "unknown":
        return set()

    target_vclass = _vram_class(sys_info.vram_gb if sys_info.vram_gb > 0 else None)
    db_gpus: dict[str, dict[str, Any]] = tiers.get("gpus", {})
    neighbors: set[int] = set()

    for idx, raw_name in enumerate(gpus):
        s_name = str(raw_name)
        g_vendor = _infer_vendor_from_name(s_name)
        if g_vendor != target_vendor:
            continue
        _base, parsed_vram = _parse_gpu_signature(s_name)
        # Если в имени есть VRAM — сверяем класс памяти
        if parsed_vram is not None and target_vclass is not None:
            if _vram_class(float(parsed_vram)) != target_vclass:
                continue
        else:
            # Пробуем взять VRAM из справочника
            key_norm = _base
            g_entry = db_gpus.get(key_norm)
            if g_entry and target_vclass is not None:
                entry_vram = g_entry.get("vram_gb")
                if entry_vram is not None and _vram_class(float(entry_vram)) != target_vclass:
                    continue

        _raw, rt_score, _est = score_gpu(s_name, float(parsed_vram or 0), g_vendor, tiers=tiers)
        if abs(rt_score - assessment.gpu_rt_score) <= max_score_diff:
            neighbors.add(idx)
    return neighbors


def load_samples(force_refresh: bool = False, allow_network: bool = True) -> dict[str, Any] | None:
    """Вернуть данные из локального кэша (≤ 72 ч) или тихо обновить по сети (только GET)."""
    cache_file: Path = get_cache_file()
    now = time.time()
    if not force_refresh and cache_file.exists():
        try:
            age = now - cache_file.stat().st_mtime
            if age < CACHE_TTL_SECONDS:
                return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    if allow_network:
        try:
            req = urllib.request.Request(API_URL, headers={"User-Agent": "viability/0.1"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    raw = resp.read().decode("utf-8", errors="replace")
                    data = json.loads(raw)
                    if isinstance(data, dict) and "builds" in data and "gpus" in data:
                        try:
                            cache_file.parent.mkdir(parents=True, exist_ok=True)
                            cache_file.write_text(raw, encoding="utf-8")
                        except Exception:
                            pass
                        return data
        except Exception:
            pass

    # Оффлайн-фолбэк на локальный кэш (даже если старше 72 ч)
    if cache_file.exists():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    # Финальный оффлайн-фолбэк на встроенный в сборку portwatch_cache.json
    bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "portwatch_cache.json"
    if bundled.exists() and bundled.resolve() != cache_file.resolve():
        try:
            return json.loads(bundled.read_text(encoding="utf-8"))
        except Exception:
            pass
    return None


def _collect_samples_for_build_ids(
    builds: list[dict[str, Any]],
    build_ids: tuple[str, ...],
    matching_gpu_ids: set[int],
    matching_cpu_ids: set[int] | None = None,
) -> tuple[list[float], list[float]]:
    wanted = {b.lower() for b in build_ids}
    fps_vals: list[float] = []
    low_vals: list[float] = []

    for b in builds:
        bid = str(b.get("id", "")).strip().lower()
        if bid not in wanted:
            continue
        rows = b.get("modes", {}).get("on", [])
        for row in rows:
            if not isinstance(row, list) or len(row) < 7:
                continue
            gpu_idx = row[0]
            cpu_idx = row[1]
            status = row[4]
            if status != 5:
                continue
            if gpu_idx not in matching_gpu_ids:
                continue
            if matching_cpu_ids is not None and cpu_idx not in matching_cpu_ids:
                continue
            raw_fps = row[5]
            raw_low = row[6]
            if raw_fps is None:
                continue
            try:
                fps = float(raw_fps)
                if not (8.0 <= fps <= 120.0):
                    continue
                if raw_low is None:
                    continue
                low = float(raw_low)
                if not (1.0 <= low <= fps):
                    continue
                fps_vals.append(fps)
                low_vals.append(low)
            except (TypeError, ValueError):
                continue
    return fps_vals, low_vals


def _compute_calibration(
    fps_vals: list[float],
    low_vals: list[float],
    match_level: str,
) -> CommunityCalibration:
    count = len(fps_vals)
    med_fps = round(statistics.median(fps_vals), 1)
    med_low = round(statistics.median(low_vals), 1) if low_vals else round(med_fps * 0.65, 1)

    count_weight = min(1.0, max(0.4, (count - 1) / 9.0))
    level_weight = _LEVEL_WEIGHTS.get(match_level, 0.0)
    confidence = round(count_weight * level_weight, 2)

    if med_low < 17.0 or med_fps < 24.0:
        raw = -2.0
    elif med_low < 22.0 or med_fps < 29.0:
        raw = -1.0
    elif med_low >= 34.0 and med_fps >= 45.0:
        raw = 2.0
    elif med_low >= 28.0 and med_fps >= 38.0:
        raw = 1.0
    else:
        raw = 0.0

    step_delta = max(-2, min(2, int(round(raw * confidence))))
    return CommunityCalibration(
        median_fps=med_fps,
        median_low=med_low,
        sample_count=count,
        match_level=match_level,
        match_label_ru=_MATCH_LABELS_RU.get(match_level, match_level),
        confidence=confidence,
        step_delta=step_delta,
    )


def get_community_calibration(
    fork_id: str,
    sys_info: SystemInfo,
    assessment: HardwareAssessment | None = None,
    data: dict[str, Any] | None = None,
    allow_network: bool = False,
) -> CommunityCalibration:
    """Выполнить 5-уровневый каскад поиска замеров PortWatch для пары (форк, железо)."""
    payload = data if data is not None else load_samples(allow_network=allow_network)
    if not payload:
        return CommunityCalibration()

    build_groups = _FORK_BUILD_GROUPS.get(fork_id, [])
    if not build_groups:
        return CommunityCalibration()

    tiers = load_hardware_tiers()
    hw = assessment if assessment is not None else evaluate_hardware(sys_info, tiers=tiers)

    gpus: list[str] = payload.get("gpus", [])
    cpus: list[str] = payload.get("cpus", [])
    builds: list[dict[str, Any]] = payload.get("builds", [])

    exact_gpu_ids = _match_gpu_indices(gpus, sys_info.gpu_name, sys_info.vram_gb)
    cpu_tier_ids = _match_cpu_tier_indices(cpus, hw.cpu_tier, tiers) if cpus else set()
    neighbor_gpu_ids = _match_neighbor_gpu_indices(gpus, sys_info, hw, tiers, max_score_diff=6.0)

    primary_group = build_groups[0]

    # Уровень 1: точная GPU + тир CPU + основной форк (n >= 5)
    if exact_gpu_ids and cpu_tier_ids:
        fps_v, low_v = _collect_samples_for_build_ids(builds, primary_group, exact_gpu_ids, cpu_tier_ids)
        if len(fps_v) >= 5:
            return _compute_calibration(fps_v, low_v, "exact_gpu_cpu")

    # Уровень 2: точная GPU + любой CPU + основной форк (n >= 3)
    if exact_gpu_ids:
        fps_v, low_v = _collect_samples_for_build_ids(builds, primary_group, exact_gpu_ids)
        if len(fps_v) >= 3:
            return _compute_calibration(fps_v, low_v, "exact_gpu")

    # Уровень 3: соседи по тиру (тот же вендор и класс VRAM, ±6 баллов) + основной форк (n >= 5)
    if neighbor_gpu_ids:
        fps_v, low_v = _collect_samples_for_build_ids(builds, primary_group, neighbor_gpu_ids)
        if len(fps_v) >= 5:
            return _compute_calibration(fps_v, low_v, "tier_neighbors")

    # Уровень 4: родственный форк (точная GPU n >= 3 или соседи n >= 5)
    for group in build_groups[1:]:
        if exact_gpu_ids:
            fps_v, low_v = _collect_samples_for_build_ids(builds, group, exact_gpu_ids)
            if len(fps_v) >= 3:
                return _compute_calibration(fps_v, low_v, "related_fork")
        if neighbor_gpu_ids:
            fps_v, low_v = _collect_samples_for_build_ids(builds, group, neighbor_gpu_ids)
            if len(fps_v) >= 5:
                return _compute_calibration(fps_v, low_v, "related_fork")

    # Уровень 5: данных нет
    return CommunityCalibration()


def get_gpu_build_medians(
    fork_id: str,
    sys_info: SystemInfo,
    data: dict[str, Any] | None = None,
    allow_network: bool = True,
) -> tuple[float, float, int] | None:
    """Обратная совместимость: вернуть (median_fps, median_1pct_low, count), либо None."""
    cal = get_community_calibration(fork_id, sys_info, data=data, allow_network=allow_network)
    if cal.match_level == "none" or cal.median_fps is None or cal.median_low is None:
        return None
    return cal.median_fps, cal.median_low, cal.sample_count


def adjust_recommendation(
    base_index: int,
    fork_id: str,
    sys_info: SystemInfo,
    max_index: int = 20,
    data: dict[str, Any] | None = None,
    allow_network: bool = False,
) -> int:
    """Скорректировать точку «Рекомендовано» (±2 шага) по 5-уровневому каскаду PortWatch."""
    cal = get_community_calibration(fork_id, sys_info, data=data, allow_network=allow_network)
    return max(0, min(max_index, base_index + cal.step_delta))
