"""Оценка производительности железа (GPU / CPU / VRAM / RAM / разрешение).

Использует встроенный справочник hardware_tiers.json с умным парсером имён
и фолбэк-эвристикой для редких, новых или ноутбучных моделей.
Сетевое обновление справочника выполняется только по явному запросу
(если изменилось железо или текущая модель не найдена в базе).
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app_paths import get_data_dir
from detect_system import SystemInfo

TIERS_FILENAME = "hardware_tiers.json"
TIERS_CACHE_FILENAME = "hardware_tiers_cache.json"
TIERS_META_FILENAME = "hardware_tiers_meta.json"
DEFAULT_STEP_COUNT = 25  # 0..24

_TIERS_MEM_CACHE: dict[str, Any] | None = None


@dataclass
class HardwareAssessment:
    gpu_score: float
    gpu_rt_score: float
    gpu_eff_score: float
    gpu_tier: str
    gpu_estimated: bool
    cpu_score: float
    cpu_tier: str
    cpu_estimated: bool
    res_factor: float
    overall_score: float
    overall_tier: str
    bottleneck: str  # gpu | cpu | vram | balanced
    vram_limited: bool
    ram_limited: bool
    base_step: int  # 0..24


def _bundled_tiers_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return base / TIERS_FILENAME


def _is_valid_tiers_payload(data: Any) -> bool:
    return (
        isinstance(data, dict)
        and isinstance(data.get("gpus"), dict)
        and isinstance(data.get("cpus"), dict)
        and len(data["gpus"]) >= 10
        and len(data["cpus"]) >= 10
    )


def load_hardware_tiers(use_cache: bool = True) -> dict[str, Any]:
    """Загрузить справочник тиров (приоритет у свежего локального кэша)."""
    global _TIERS_MEM_CACHE
    if use_cache and _TIERS_MEM_CACHE is not None:
        return _TIERS_MEM_CACHE

    cache_path = get_data_dir() / TIERS_CACHE_FILENAME
    if cache_path.exists():
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if _is_valid_tiers_payload(data):
                _TIERS_MEM_CACHE = data
                return data
        except Exception:
            pass

    bundled = _bundled_tiers_path()
    data = json.loads(bundled.read_text(encoding="utf-8"))
    _TIERS_MEM_CACHE = data
    return data


def _read_tiers_meta() -> dict[str, Any]:
    meta_path = get_data_dir() / TIERS_META_FILENAME
    if meta_path.exists():
        try:
            obj = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return {}


def _write_tiers_meta(fingerprint: str) -> None:
    meta_path = get_data_dir() / TIERS_META_FILENAME
    try:
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(json.dumps({"fingerprint": fingerprint}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def refresh_tiers_if_needed(
    sys_info: SystemInfo,
    remote_url: str | None = None,
    allow_network: bool = False,
) -> bool:
    """Обновить справочник тиров по сети только при первом запуске, смене железа или неизвестной модели."""
    global _TIERS_MEM_CACHE
    if not remote_url or not allow_network:
        return False

    tiers = load_hardware_tiers()
    _g_raw, _g_rt, gpu_est = score_gpu(sys_info.gpu_name, sys_info.vram_gb, sys_info.gpu_vendor, tiers=tiers)
    _c_raw, cpu_est = score_cpu(sys_info.cpu_name, sys_info.cpu_threads, tiers=tiers)

    fingerprint = f"{sys_info.gpu_name.strip().lower()}|{sys_info.cpu_name.strip().lower()}"
    meta = _read_tiers_meta()
    cache_path = get_data_dir() / TIERS_CACHE_FILENAME

    needs_refresh = (not cache_path.exists()) or (meta.get("fingerprint") != fingerprint) or gpu_est or cpu_est
    if not needs_refresh:
        return False

    try:
        req = urllib.request.Request(remote_url, headers={"User-Agent": "viability/0.1"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            if resp.status == 200:
                raw = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw)
                if _is_valid_tiers_payload(data):
                    cache_path.parent.mkdir(parents=True, exist_ok=True)
                    cache_path.write_text(raw, encoding="utf-8")
                    _TIERS_MEM_CACHE = data
                    _write_tiers_meta(fingerprint)
                    return True
    except Exception:
        pass
    return False


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def normalize_gpu_name(name: str) -> tuple[str, int | None]:
    """Очистить имя GPU и выделить (нормализованная_модель, vram_gb_или_None)."""
    s = name.lower()
    s = s.replace("(r)", " ").replace("(tm)", " ")
    # Нормализуем мобильные варианты
    s = re.sub(r"\b(mobile|max-q|max q|notebook)\b", " laptop ", s)
    # Убираем объём памяти из строки
    vram_match = re.search(r"\b(\d{1,2})\s*gb\b", s)
    vram_gb = int(vram_match.group(1)) if vram_match else None
    if vram_match:
        s = s[: vram_match.start()] + " " + s[vram_match.end() :]
    # Убираем OEM/бренды/общие слова
    s = re.sub(
        r"\b(nvidia|geforce|amd|radeon|intel|graphics|gpu|series|edition|oc|gaming|founders|superclocked|dual|trio)\b",
        " ",
        s,
    )
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split()), vram_gb


def normalize_cpu_name(name: str) -> str:
    """Очистить имя CPU от OEM-суффиксов, частот и количества ядер."""
    s = name.lower()
    s = s.replace("(r)", " ").replace("(tm)", " ")
    s = re.sub(r"\b(amd|intel|processor|cpu|with radeon graphics|radeon graphics|desktop|mobile)\b", " ", s)
    s = re.sub(r"\b\d+\s*-?\s*core\b", " ", s)
    s = re.sub(r"@\s*\d+(\.\d+)?\s*ghz", " ", s)
    s = re.sub(r"\b\d+th\s+gen\b", " ", s)
    # Сохраняем дефисы внутри i5-12400f, e5-2680 и т.п.
    s = re.sub(r"[^a-z0-9+\- ]+", " ", s)
    s = " ".join(s.split())
    # Приводим пробелы вокруг дефиса
    s = re.sub(r"\s*-\s*", "-", s)
    return s


def _detect_vendor(gpu_name: str, gpu_vendor: str) -> str:
    v = (gpu_vendor or "").strip().lower()
    if v in ("nvidia", "amd", "intel"):
        return v
    low = gpu_name.lower()
    if any(t in low for t in ("nvidia", "geforce", "rtx", "gtx")):
        return "nvidia"
    if any(t in low for t in ("amd", "radeon", "rx ")):
        return "amd"
    if any(t in low for t in ("intel", "arc ")):
        return "intel"
    return "unknown"


def _estimate_gpu_fallback(base: str, vram_gb: float, vendor: str) -> tuple[float, float]:
    """Эвристическая оценка неизвестной GPU по серии, поколению, суффиксам и VRAM."""
    is_laptop = "laptop" in base
    score = 30.0
    rt_mult = 0.85

    m_rtx = re.search(r"\brtx\s*(\d{2})(\d{2})\b", base)
    m_gtx = re.search(r"\bgtx\s*(\d{2})(\d{2})\b", base)
    m_rx = re.search(r"\brx\s*(\d{3,4})\b", base)
    m_arc = re.search(r"\barc\s*([ab])(\d{3})\b", base)

    if m_rtx:
        gen = int(m_rtx.group(1))
        model = int(m_rtx.group(2))
        gen_base = {60: 14.0, 50: 8.0, 40: 0.0, 30: -8.0, 20: -16.0}.get(gen, 0.0)
        model_score = {90: 88.0, 80: 72.0, 70: 54.0, 60: 39.0, 50: 25.0}.get(model, 36.0)
        score = model_score + gen_base
        rt_mult = 1.04 if gen >= 40 else (0.95 if gen == 30 else 0.85)
    elif m_gtx:
        gen = int(m_gtx.group(1))
        model = int(m_gtx.group(2))
        gen_base = {16: 0.0, 10: -3.0}.get(gen, -8.0)
        model_score = {80: 28.0, 70: 22.0, 60: 18.0, 50: 13.0}.get(model, 16.0)
        score = model_score + gen_base
        rt_mult = 0.72
    elif m_rx:
        num = int(m_rx.group(1))
        if num >= 9000:
            tier_num = num % 1000
            score = 48.0 + (tier_num - 60) * 1.4
            rt_mult = 0.95
        elif num >= 7000:
            tier_num = num % 1000
            score = 33.0 + (tier_num - 600) * 0.13
            rt_mult = 0.85
        elif num >= 6000:
            tier_num = num % 1000
            score = 26.0 + (tier_num - 600) * 0.10
            rt_mult = 0.78
        elif num >= 5000:
            score = 28.0 if num >= 5700 else 18.0
            rt_mult = 0.70
        else:
            score = 16.0 if num >= 580 else 12.0
            rt_mult = 0.70
    elif m_arc:
        series = m_arc.group(1)
        num = int(m_arc.group(2))
        score = (num - 500) * 0.08 + (34.0 if series == "b" else 24.0)
        rt_mult = 0.90 if series == "b" else 0.85
    else:
        if vendor == "nvidia":
            score = 26.0
        elif vendor == "amd":
            score = 24.0
        elif vendor == "intel":
            score = 18.0
        else:
            score = 22.0

    if "xtx" in base:
        score += 9.0
    elif "ti" in base and "super" in base:
        score += 11.0
    elif "ti" in base:
        score += 7.0
    elif "super" in base:
        score += 4.5
    elif "xt" in base:
        score += 5.0
    elif "gre" in base:
        score += 3.0

    if is_laptop:
        score *= 0.78

    if vram_gb >= 16.0:
        score += 2.0
    elif 0 < vram_gb <= 6.5:
        score -= 3.0

    raw = _clamp(score, 5.0, 100.0)
    rt = _clamp(raw * rt_mult, 5.0, 100.0)
    return round(raw, 1), round(rt, 1)


def score_gpu(
    gpu_name: str,
    vram_gb: float = 0.0,
    gpu_vendor: str = "unknown",
    tiers: dict[str, Any] | None = None,
) -> tuple[float, float, bool]:
    """Вернуть (raw_score, rt_score, is_estimated) для видеокарты."""
    db = tiers if tiers is not None else load_hardware_tiers()
    gpus: dict[str, dict[str, Any]] = db.get("gpus", {})
    base, parsed_vram = normalize_gpu_name(gpu_name)
    effective_vram = float(parsed_vram) if parsed_vram is not None else float(vram_gb or 0.0)
    vendor = _detect_vendor(gpu_name, gpu_vendor)

    entry: dict[str, Any] | None = None
    if base:
        if effective_vram > 0:
            v_int = int(round(effective_vram))
            candidate = f"{base} {v_int}gb"
            if candidate in gpus:
                entry = gpus[candidate]
        if entry is None and base in gpus:
            entry = gpus[base]

    if entry is not None:
        raw = float(entry["score"])
        rt_mult = float(entry.get("rt_mult", 0.90))
        rt_score = _clamp(raw * rt_mult, 5.0, 100.0)
        return round(raw, 1), round(rt_score, 1), False

    raw, rt_score = _estimate_gpu_fallback(base, effective_vram, vendor)
    return raw, rt_score, True


def _estimate_cpu_fallback(norm: str, cpu_threads: int) -> float:
    """Эвристическая оценка неизвестного CPU по семейству, поколению и потокам."""
    score = 42.0
    m_ryzen = re.search(r"\bryzen\s*([3579])\s*(\d)(\d{3})", norm)
    m_core = re.search(r"\bi([3579])-(\d{2})(\d{3})", norm)
    m_core_old = re.search(r"\bi([3579])-(\d)(\d{3})", norm)
    m_ultra = re.search(r"\bultra\s*([579])\s*(\d{3})", norm)

    if m_ryzen:
        tier = int(m_ryzen.group(1))
        gen = int(m_ryzen.group(2))
        gen_score = {9: 78.0, 8: 62.0, 7: 72.0, 6: 54.0, 5: 56.0, 4: 42.0, 3: 42.0, 2: 32.0, 1: 24.0}.get(gen, 48.0)
        score = gen_score + (tier - 5) * 3.0
    elif m_ultra:
        tier = int(m_ultra.group(1))
        score = 62.0 + (tier - 5) * 4.5
    elif m_core:
        tier = int(m_core.group(1))
        gen = int(m_core.group(2))
        gen_score = {14: 68.0, 13: 65.0, 12: 58.0, 11: 48.0, 10: 42.0}.get(gen, 50.0)
        score = gen_score + (tier - 5) * 4.0
    elif m_core_old:
        tier = int(m_core_old.group(1))
        gen = int(m_core_old.group(2))
        score = 20.0 + gen * 2.5 + (tier - 5) * 3.0
    elif "xeon" in norm:
        score = 30.0
    elif cpu_threads >= 16:
        score = 60.0
    elif cpu_threads >= 12:
        score = 52.0
    elif cpu_threads >= 8:
        score = 40.0
    elif cpu_threads > 0:
        score = 28.0

    if "x3d" in norm:
        score += 14.0
    if re.search(r"\b\d{3,4}(h|hs|hx|u|v)\b", norm):
        score -= 6.0

    return round(_clamp(score, 10.0, 100.0), 1)


def score_cpu(
    cpu_name: str,
    cpu_threads: int = 0,
    tiers: dict[str, Any] | None = None,
) -> tuple[float, bool]:
    """Вернуть (cpu_score, is_estimated) для процессора."""
    db = tiers if tiers is not None else load_hardware_tiers()
    cpus: dict[str, dict[str, Any]] = db.get("cpus", {})
    norm = normalize_cpu_name(cpu_name)

    if norm in cpus:
        return round(float(cpus[norm]["score"]), 1), False

    # Попытка найти точное вхождение ключа как отдельной фразы
    for key in sorted(cpus.keys(), key=len, reverse=True):
        if key and re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", norm):
            return round(float(cpus[key]["score"]), 1), False

    return _estimate_cpu_fallback(norm, cpu_threads), True


def tier_from_score(score: float, tiers: dict[str, Any] | None = None) -> str:
    """Преобразовать балл 0..100 в буквенный тир S/A/B/C/D."""
    db = tiers if tiers is not None else load_hardware_tiers()
    th = db.get("tier_thresholds", {"S": 82, "A": 65, "B": 48, "C": 30, "D": 0})
    for label in ("S", "A", "B", "C", "D"):
        if score >= float(th.get(label, 0)):
            return label
    return "D"


def score_to_step(overall_score: float, max_step: int = DEFAULT_STEP_COUNT - 1) -> int:
    """Отобразить итоговый балл 0..100 на шаг ползунка 0..24.

    Откалибровано по VIrage fast-drive (VODKA 0.9.2, 1080p DLAA native, FG off,
    frame_rate=120) и медианам PortWatch:
    - score 58.8 (RTX 5060 Ti 16GB + Ryzen 7 5700X) -> шаг 18 (series-s, ALL ultra,
      crowd 100%, rt_dir medium -> 31.2 FPS avg, попадает в целевые 28–32 FPS).
    - score 76+ -> переход на series-x (шаг 21+), score 92+ -> ps5-pro (шаг 23–24).
    """
    if max_step <= 0:
        return 0
    knee_score = 59.0
    knee_step = 18.0 * (max_step / 24.0)
    if overall_score <= knee_score:
        step = int(round((overall_score - 6.0) / (knee_score - 6.0) * knee_step))
    else:
        step = int(round(knee_step + (overall_score - knee_score) / (92.0 - knee_score) * (max_step - knee_step)))
    return max(0, min(max_step, step))


def evaluate_hardware(
    sys_info: SystemInfo,
    tiers: dict[str, Any] | None = None,
) -> HardwareAssessment:
    """Выполнить полную оценку ПК: GPU, CPU, VRAM, RAM, разрешение и узкое горлышко."""
    db = tiers if tiers is not None else load_hardware_tiers()

    gpu_raw, gpu_rt, gpu_est = score_gpu(sys_info.gpu_name, sys_info.vram_gb, sys_info.gpu_vendor, tiers=db)
    cpu_raw, cpu_est = score_cpu(sys_info.cpu_name, sys_info.cpu_threads, tiers=db)

    pixels = max(1, int(sys_info.screen_width) * int(sys_info.screen_height))
    res_factor = max(0.75, (pixels / (1920.0 * 1080.0)) ** 0.42)
    gpu_eff = gpu_rt / res_factor

    vram_gb = float(sys_info.vram_gb or 0.0)
    need_vram = 8.0 * (res_factor ** 0.45)
    vram_penalty = 0.0
    vram_limited = False
    if 0 < vram_gb < need_vram:
        vram_penalty = min(18.0, (need_vram - vram_gb) * 3.5)
        vram_limited = vram_penalty >= 4.0
        gpu_eff = max(5.0, gpu_eff - vram_penalty)

    ram_gb = float(sys_info.ram_gb or 0.0)
    ram_penalty = 0.0
    ram_limited = False
    if 0 < ram_gb <= 12.5:
        ram_penalty = 10.0
        ram_limited = True
    elif 0 < ram_gb <= 16.5:
        ram_penalty = 3.5
        ram_limited = True

    weak = min(gpu_eff, cpu_raw)
    strong = max(gpu_eff, cpu_raw)
    overall = _clamp(0.75 * weak + 0.25 * strong - ram_penalty, 5.0, 100.0)

    if vram_limited and gpu_eff <= cpu_raw + 4.0:
        bottleneck = "vram"
    elif abs(gpu_eff - cpu_raw) <= 6.0:
        bottleneck = "balanced"
    elif cpu_raw < gpu_eff:
        bottleneck = "cpu"
    else:
        bottleneck = "gpu"

    return HardwareAssessment(
        gpu_score=gpu_raw,
        gpu_rt_score=gpu_rt,
        gpu_eff_score=round(gpu_eff, 1),
        gpu_tier=tier_from_score(gpu_rt, tiers=db),
        gpu_estimated=gpu_est,
        cpu_score=cpu_raw,
        cpu_tier=tier_from_score(cpu_raw, tiers=db),
        cpu_estimated=cpu_est,
        res_factor=round(res_factor, 2),
        overall_score=round(overall, 1),
        overall_tier=tier_from_score(overall, tiers=db),
        bottleneck=bottleneck,
        vram_limited=vram_limited,
        ram_limited=ram_limited,
        base_step=score_to_step(overall),
    )
