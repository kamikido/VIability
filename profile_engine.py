"""Динамический генератор профилей (21 шаг: 0..20) на основе гибридной эвристики.

Сочетает оценку железа (GPU / CPU / VRAM / RAM / разрешение) и калибровку
по открытой базе PortWatch VI Lab. Шкала выстроена по результатам замеров
в RDR 2 (RAGE), тяжёлых RT-игр 2024–2026 гг. (Cyberpunk 2.0, Wukong, AC Shadows,
Control Resonant, Crimson Desert, Forza Horizon 6) и реальных тестов форков.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from community_stats import CommunityCalibration, get_community_calibration
from detect_fork import ForkInfo
from detect_system import SystemInfo
from hardware_scoring import HardwareAssessment, evaluate_hardware

STEP_COUNT = 21

STEP_NAMES = [
    "Ультра-производительность",      # 0
    "Экстрим FPS",                    # 1
    "Макс. FPS",                      # 2
    "Очень высокая скорость",         # 3
    "Высокая производительность",     # 4
    "Производительность",             # 5
    "Лёгкий баланс",                  # 6
    "Уверенный баланс",               # 7
    "Оптимум скорости (SS)",          # 8  (эталон #16: SS Quality)
    "Золотой баланс (SX)",            # 9  (эталон #15: SX Quality ds80%)
    "Баланс качества (SX)",           # 10 (SX Quality ds100%)
    "Высокий баланс (SX UQ)",         # 11 (SX Ultra Quality)
    "Натив (эталон SS)",              # 12 (эталон #22: SS DLAA)
    "Нативное качество (SX)",         # 13 (эталон #4: SX DLAA)
    "Повышенное качество",            # 14 (crowd/traffic 75%, POM/SSS/декали ultra)
    "Высокое качество (RT Med)",      # 15 (rt_dir medium)
    "Ультра-тени",                    # 16 (directional/local/soft shadows ultra)
    "Ультра-детали (RR)",             # 17 (RR ON, water/lighting/hair/fur ultra)
    "Экстрим-качество (RT High)",     # 18 (crowd 100%, GI/refl/BVH/vol/tess ultra, rt_dir high)
    "Макс. качество (PS5 Pro)",       # 19 (PS5 Pro, water_sim/wave ultra)
    "Абсолютный Ультра",              # 20 (PS5 Pro + rt_dir ultra, все безопасные настройки в ultra)
]

STEP_DESCS = [
    "Минимальная нагрузка для слабых ПК и 4–6 ГБ VRAM.",
    "Максимальная экономия GPU с агрессивным апскейлом.",
    "Стабильные 30→60 FPS для 6 ГБ VRAM (1080p).",
    "Плавная работа на 6–8 ГБ VRAM с базовыми отражениями.",
    "Переход на Balanced с полными отражениями.",
    "Уверенный баланс с масштабированием Balanced.",
    "Повышенная чёткость с дальностью 90%.",
    "Оптимизированный переход к Quality апскейлу.",
    "Эталон скорости Series S + Quality (высокие тени и вода).",
    "Золотой баланс Series X + Quality (draw_scale 80%).",
    "Series X + Quality с полной дальностью и Ultra-текстурами педов/авто.",
    "Series X + Ultra Quality (77% масштаба — близко к нативу).",
    "Честное нативное разрешение (DLAA) на базе Series S.",
    "Нативное качество Series X с Ultra-текстурами мира.",
    "Плотность мира 75%, Ultra-декали, POM и SSS.",
    "Средние RT-тени от солнца и улучшенный BVH.",
    "Ultra-тени (directional, local, soft).",
    "Включён Ray Reconstruction, Ultra-вода (база) и волосы/мех.",
    "Плотность мира 100%, Ultra GI/отражения/BVH/туман/тесселяция, RT-тени High.",
    "Профиль PS5 Pro с Ultra-физикой и волнами воды.",
    "Абсолютный максимум: PS5 Pro и все безопасные параметры в Ultra.",
]

# Лестницы для 21 шага (0..20)
_UPSCALER_MODE_LADDER = [
    "ultra performance",  # 0
    "performance",        # 1
    "performance",        # 2
    "performance",        # 3
    "balanced",           # 4
    "balanced",           # 5
    "balanced",           # 6
    "quality",            # 7
    "quality",            # 8  (эталон #16: SS Quality)
    "quality",            # 9  (эталон #15: SX Quality ds80%)
    "quality",            # 10
    "ultra quality",      # 11
    "native",             # 12 (эталон #22: SS DLAA)
    "native",             # 13 (эталон #4: SX DLAA)
    "native",             # 14
    "native",             # 15
    "native",             # 16
    "native",             # 17
    "native",             # 18
    "native",             # 19
    "native",             # 20
]

_DRAW_SCALE_LADDER = [
    "70%",   # 0
    "70%",   # 1
    "80%",   # 2
    "80%",   # 3
    "80%",   # 4
    "80%",   # 5
    "90%",   # 6
    "90%",   # 7
    "100%",  # 8
    "80%",   # 9  (эталон #15: SX Quality ds80%)
    "100%",  # 10
    "100%",  # 11
    "100%",  # 12
    "100%",  # 13
    "100%",  # 14
    "100%",  # 15
    "100%",  # 16
    "100%",  # 17
    "100%",  # 18
    "100%",  # 19
    "100%",  # 20
]

_DENSITY_LADDER = [
    "25%",   # 0
    "25%",   # 1
    "25%",   # 2
    "25%",   # 3
    "50%",   # 4
    "50%",   # 5
    "50%",   # 6
    "50%",   # 7
    "50%",   # 8
    "50%",   # 9
    "50%",   # 10
    "50%",   # 11
    "50%",   # 12
    "50%",   # 13
    "75%",   # 14
    "75%",   # 15
    "75%",   # 16
    "75%",   # 17
    "100%",  # 18
    "100%",  # 19
    "100%",  # 20
]

_FULL_REFL_LADDER = [
    "off", "off", "off", "off",  # 0..3
    "on", "on", "on", "on", "on", "on", "on", "on",
    "on", "on", "on", "on", "on", "on", "on", "on", "on",  # 4..20
]

_CONSOLE_LADDER = [
    "series-s",  # 0
    "series-s",  # 1
    "series-s",  # 2
    "series-s",  # 3
    "series-s",  # 4
    "series-s",  # 5
    "series-s",  # 6
    "series-s",  # 7
    "series-s",  # 8  (эталон #16: SS Quality)
    "series-x",  # 9  (эталон #15: SX Quality ds80%)
    "series-x",  # 10
    "series-x",  # 11
    "series-s",  # 12 (эталон #22: SS DLAA)
    "series-x",  # 13 (эталон #4: SX DLAA)
    "series-x",  # 14
    "series-x",  # 15
    "series-x",  # 16
    "series-x",  # 17
    "series-x",  # 18
    "ps5-pro",   # 19
    "ps5-pro",   # 20
]

_RR_LADDER = [
    "off", "off", "off", "off", "off", "off", "off", "off", "off", "off",
    "off", "off", "off", "off", "off", "off", "off",
    "on", "on", "on", "on",  # 17..20
]

_LEVEL_RANK = {"low": 0, "medium": 1, "high": 2, "ultra": 3}
_DENSITY_RANK = {"0%": 0, "25%": 1, "50%": 2, "75%": 3, "100%": 4}
_DRAW_RANK = {"70%": 0, "80%": 1, "90%": 2, "100%": 3}


@dataclass
class RecommendationResult:
    step_index: int
    base_step: int
    assessment: HardwareAssessment
    calibration: CommunityCalibration
    recommended_frame_rate: str = "30"


def step_name(step_index: int) -> str:
    idx = max(0, min(STEP_COUNT - 1, step_index))
    return STEP_NAMES[idx]


def step_desc(step_index: int) -> str:
    idx = max(0, min(STEP_COUNT - 1, step_index))
    return STEP_DESCS[idx]


def recommend_step_index(sys_info: SystemInfo) -> int:
    """Вычислить базовый индекс точки «Рекомендовано» на ползунке (0..20)."""
    return evaluate_hardware(sys_info).base_step


def resolve_recommended_frame_rate(
    assessment: HardwareAssessment,
    calibration: CommunityCalibration,
) -> str:
    """Базовая цель — стабильные 30 FPS под FG 2×→60; переход на 60 только на подтверждённом супер-топе."""
    confirmed_60 = (
        assessment.overall_score >= 90.0
        and calibration.match_level in ("exact_gpu_cpu", "exact_gpu")
        and calibration.sample_count >= 3
        and (calibration.median_fps or 0.0) >= 48.0
        and (calibration.median_low or 0.0) >= 36.0
    )
    if confirmed_60 or assessment.overall_score >= 95.0:
        return "60"
    return "30"


def recommend_profile(
    sys_info: SystemInfo,
    fork_id: str | None = None,
    stats_data: dict[str, Any] | None = None,
    allow_network: bool = False,
) -> RecommendationResult:
    """Вычислить полную рекомендацию (оценка железа + калибровка PortWatch)."""
    assessment = evaluate_hardware(sys_info)
    if fork_id:
        cal = get_community_calibration(
            fork_id,
            sys_info,
            assessment=assessment,
            data=stats_data,
            allow_network=allow_network,
        )
    else:
        cal = CommunityCalibration()

    final_step = max(0, min(STEP_COUNT - 1, assessment.base_step + cal.step_delta))
    rec_fps = resolve_recommended_frame_rate(assessment, cal)
    return RecommendationResult(
        step_index=final_step,
        base_step=assessment.base_step,
        assessment=assessment,
        calibration=cal,
        recommended_frame_rate=rec_fps,
    )


def _level_from_step(idx: int, cuts: tuple[int, int, int]) -> str:
    """Преобразовать шаг 0..20 в low/medium/high/ultra по порогам cuts=(med, high, ultra)."""
    med_at, high_at, ultra_at = cuts
    if idx >= ultra_at:
        return "ultra"
    if idx >= high_at:
        return "high"
    if idx >= med_at:
        return "medium"
    return "low"


def _cap_level(val: str, max_level: str) -> str:
    if _LEVEL_RANK.get(val, 0) > _LEVEL_RANK.get(max_level, 3):
        return max_level
    return val


def _cap_density(val: str, max_val: str) -> str:
    if _DENSITY_RANK.get(val, 0) > _DENSITY_RANK.get(max_val, 4):
        return max_val
    return val


def _cap_draw(val: str, max_val: str) -> str:
    if _DRAW_RANK.get(val, 0) > _DRAW_RANK.get(max_val, 3):
        return max_val
    return val


def _build_untested_vodka(idx: int) -> dict[str, str]:
    """Плавно масштабировать расширенные опции [untested] по шагу 0..20.

    Порядок ухода в Ultra соответствует реальным замерам RDR 2 (RAGE) и тяжёлых
    RT-игр 2024–2026 гг.:
    - текстуры/декали/POM/SSS (дешёвые, пока хватает VRAM) -> шаги 10..14;
    - тени и волосы/мех -> шаги 16..17;
    - вода (база) -> шаг 17, физика/волны воды (до -40% в RDR 2) -> шаг 19;
    - GI, отражения, BVH, туман, тесселяция -> шаг 18;
    - RT-тени от солнца -> шаг 20.

    Ловушки движка сохранены:
    - shadow_alpha_shadow_quality не выше high (в движке ultra = половинное разрешение);
    - tree_tessellation_enabled всегда off (мерцание деревьев и просадки 1% low).
    """
    q_tex = _level_from_step(idx, (4, 8, 13))           # ultra с 13
    q_char_tex = _level_from_step(idx, (3, 6, 10))      # ultra с 10
    q_veh_tex = _level_from_step(idx, (3, 6, 10))       # ultra с 10
    q_cheap = _level_from_step(idx, (4, 9, 14))         # декали, deepsurface, POM, SSS: ultra с 14
    q_shad = _level_from_step(idx, (5, 10, 16))         # тени directional/local/soft: ultra с 16
    q_alpha_shad = _level_from_step(idx, (5, 10, 99))   # max high (ultra = половинное разрешение!)
    q_hair = _level_from_step(idx, (5, 11, 17))         # волосы/мех: ultra с 17
    q_water_base = _level_from_step(idx, (5, 10, 17))   # water_quality / lighting: ultra с 17
    q_water_sim = _level_from_step(idx, (6, 12, 19))    # физика/волны воды (тяжёлые в RDR 2): ultra с 19
    q_heavy = _level_from_step(idx, (5, 11, 18))        # GI, отражения, зеркала, туман, тесселяция, BVH: ultra с 18

    if idx <= 14:
        q_rt_dir = "low"
    elif idx <= 17:
        q_rt_dir = "medium"
    elif idx <= 19:
        q_rt_dir = "high"
    else:
        q_rt_dir = "ultra"

    on_from_5 = "on" if idx >= 5 else "off"
    on_from_7 = "on" if idx >= 7 else "off"
    on_from_8 = "on" if idx >= 8 else "off"
    on_from_11 = "on" if idx >= 11 else "off"
    on_from_12 = "on" if idx >= 12 else "off"

    return {
        # Текстуры и детализация
        "texture_quality": q_tex,
        "ped_max_texture_quality": q_char_tex,
        "ped_prop_max_texture_quality": q_char_tex,
        "vehicle_max_texture_quality": q_veh_tex,
        "weapon_max_texture_quality": q_tex,
        "damage_models_enabled": on_from_5,
        "hair_gpu_memory_budget": q_hair,
        "fur_display_quality": q_hair,
        "decal_quality": q_cheap,
        "deepsurface_quality": q_cheap,
        # Тени и трассировка
        "directional_shadow_quality": q_shad,
        "local_shadow_quality": q_shad,
        "shadow_alpha_shadow_quality": q_alpha_shad,
        "shadow_alpha_tinted_shadows": on_from_8,
        "shadow_long_shadows": on_from_8,
        "shadow_particle_shadows": on_from_8,
        "shadow_soft_shadows": q_shad,
        "rt_directional_shadows": q_rt_dir,
        "rt_lod_light_shadows": on_from_11,
        "rt_dynamic_shadows": on_from_7,
        # Освещение и вода
        "global_illumination_quality": q_heavy,
        "lighting_quality": q_heavy,
        "subsurface_scatter_quality": q_cheap,
        "mirror_quality": q_heavy,
        "reflection_quality": q_heavy,
        "water_quality": q_water_base,
        "water_lighting_quality": q_water_base,
        "water_simulation_quality": q_water_sim,
        "water_surface_wave_sim_quality": q_water_sim,
        # Геометрия и движок
        "tessellation": q_heavy,
        "pom_quality": q_cheap,
        "bvh_quality": q_heavy,
        "async_compute_enabled": "on",
        "map_msaa": on_from_12,
        "vrs_enabled": "on",
        "tree_tessellation_enabled": "off",
    }


def generate_profile(
    step_index: int,
    fork: ForkInfo,
    sys_info: SystemInfo,
    recommended_index: int | None = None,
    frame_rate_override: str | None = None,
) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
    """Сгенерировать целевой профиль (picture, untested, launch) под шаг, форк и железо.

    Мягкие оверрайды (CPU / VRAM / RAM / умный 4K / RT для AMD и Intel) применяются
    только на шагах <= recommended_index, чтобы пользователь мог свободно двигать ползунок вправо.
    """
    idx = max(0, min(STEP_COUNT - 1, step_index))
    is_nvidia = sys_info.gpu_vendor == "nvidia"
    pixels = sys_info.screen_width * sys_info.screen_height

    # Жёсткие правила совместимости железа (всегда)
    upscaler = "dlss" if is_nvidia else "fsr"
    frame_generator = "dlss" if is_nvidia else "fsr"
    reflex = "on" if is_nvidia else "off"
    rr = _RR_LADDER[idx] if is_nvidia else "off"

    console = _CONSOLE_LADDER[idx]
    upscaler_mode = _UPSCALER_MODE_LADDER[idx]
    draw_scale = _DRAW_SCALE_LADDER[idx]
    density = _DENSITY_LADDER[idx]
    full_reflections = _FULL_REFL_LADDER[idx]
    untested = _build_untested_vodka(idx)
    target_fps = frame_rate_override if frame_rate_override else "30"

    # Мягкие оверрайды только на шагах <= recommended_index
    apply_soft = recommended_index is not None and idx <= recommended_index
    if apply_soft:
        assessment = evaluate_hardware(sys_info)
        if assessment.cpu_score < 48.0:
            density = _cap_density(density, "50%")
            draw_scale = _cap_draw(draw_scale, "90%")
            untested["bvh_quality"] = _cap_level(untested["bvh_quality"], "medium")
            console = "series-s"

        low_mem = (0 < sys_info.vram_gb <= 8.5) or (0 < sys_info.ram_gb <= 16.5)
        if low_mem:
            console = "series-s"
            if pixels >= 2560 * 1440 and upscaler_mode == "native":
                upscaler_mode = "quality"
            untested["texture_quality"] = _cap_level(untested["texture_quality"], "high")
            untested["ped_max_texture_quality"] = _cap_level(untested["ped_max_texture_quality"], "high")
            untested["ped_prop_max_texture_quality"] = _cap_level(untested["ped_prop_max_texture_quality"], "high")
            untested["vehicle_max_texture_quality"] = _cap_level(untested["vehicle_max_texture_quality"], "high")
            untested["weapon_max_texture_quality"] = _cap_level(untested["weapon_max_texture_quality"], "high")

        # Умный 4K: на шагах 12..16 Ultra Quality (77%) визуально близок к нативу, но сильно быстрее 4K DLAA
        if pixels >= 3840 * 2160 and 12 <= idx <= 16 and upscaler_mode == "native":
            upscaler_mode = "ultra quality"

        if sys_info.gpu_vendor in ("amd", "intel"):
            untested["rt_directional_shadows"] = _cap_level(untested["rt_directional_shadows"], "low")
            untested["bvh_quality"] = _cap_level(untested["bvh_quality"], "medium")

    if fork.fork_id == "lmb_091":
        res_str = f"{sys_info.screen_width}x{sys_info.screen_height}"
        lmb_picture: dict[str, str] = {
            "language": "ru",
            "resolution": res_str,
            "frame_rate": target_fps,
            "upscaler": upscaler,
            "upscaler_mode": upscaler_mode,
            "frame_generation": "2x",
            "frame_generator": frame_generator,
            "reflex": reflex,
        }
        if is_nvidia and rr == "on":
            lmb_picture["rr_preset"] = "e"

        lmb_launch: dict[str, Any] = {
            "console": console,
            "upscaler": upscaler,
            "upscaler_mode": upscaler_mode,
            "fg_multiplier": "2x",
            "ray_reconstruction": (rr == "on"),
            "reflection_quality": untested["reflection_quality"],
            "directional_shadow_quality": untested["directional_shadow_quality"],
            "local_shadow_quality": untested["local_shadow_quality"],
            "water_quality": untested["water_quality"],
            "volumetrics_quality": _level_from_step(idx, (5, 11, 18)),
            "soft_shadows": untested["shadow_soft_shadows"],
            "aniso_16": idx >= 5,
            "rain_fix": True,
            "weather_fix": True,
            "tree_tessellation": False,
        }
        return lmb_picture, untested, lmb_launch

    # VODKA 0.9.2 / vodka-continued 1.1.2
    vodka_picture: dict[str, str] = {
        "frame_rate": target_fps,
        "upscaler": upscaler,
        "upscaler_mode": upscaler_mode,
        "frame_generation": "2x",
        "frame_generator": frame_generator,
        "ray_reconstruction": rr,
        "neural_rendering": "off",
        "full_reflections": full_reflections,
        "texture_sharpness": "sharp",
        "rain_fix": "on",
        "reflex": reflex,
        "first_person": "off",
        "draw_scale": draw_scale,
        "crowd_density": density,
        "traffic_density": density,
    }
    res_str = f"{sys_info.screen_width}x{sys_info.screen_height}"
    vodka_launch: dict[str, Any] = {
        "console": console,
        "resolution": res_str,
        "asyncCompute": True,
        "weatherFix": True,
        "vsync": False,
    }
    return vodka_picture, untested, vodka_launch
