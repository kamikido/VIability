"""Динамический генератор профилей чистой графики (25 шагов: 0..24).

Сочетает оценку железа (GPU / CPU / VRAM / RAM / разрешение) и калибровку
по открытой базе PortWatch VI Lab. Шкала крутит только чистую графику —
апскейлер (upscaler / upscaler_mode) и генератор кадров (frame_generator)
не навязываются, frame_generation ставится в off, frame_rate в 120.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from community_stats import CommunityCalibration, get_community_calibration
from detect_fork import ForkInfo
from detect_system import SystemInfo
from hardware_scoring import HardwareAssessment, evaluate_hardware

STEP_COUNT = 25

STEP_NAMES = [
    "Режим «Картошка» (Экстрим)",   # 0
    "Картошка (Минимум)",           # 1
    "Супер-минимум",                # 2
    "Ультра-производительность",    # 3
    "Макс. FPS",                    # 4
    "Очень высокая скорость",       # 5
    "Высокая производительность",   # 6
    "Производительность",           # 7
    "Лёгкий баланс",                # 8
    "Уверенный баланс",             # 9
    "Оптимум скорости (SS)",        # 10
    "Баланс (SS)",                  # 11
    "Уверенный баланс (SS)",        # 12
    "Баланс качества (SS)",         # 13
    "Высокий баланс (SS)",          # 14
    "Высокие детали (SS)",          # 15
    "Ультра-мир (SS)",              # 16
    "Ультра-толпа (SS)",            # 17
    "Ультра + RT Med (SS эталон)",  # 18
    "Ультра + RR (SS)",             # 19
    "Макс. Series S",               # 20
    "Переход на Series X",          # 21
    "Экстрим RT (High, SX)",        # 22
    "Макс. качество (PS5 Pro)",     # 23
    "Абсолютный Ультра",            # 24
]

STEP_DESCS = [
    "Максимум экономии: пустой город, текстуры -2 уровня, без RT и отражений.",
    "Аварийный минимум: пустой город, текстуры -1 уровень, RT выкл.",
    "Супер-минимум для самых слабых ПК и 4–6 ГБ VRAM.",
    "Минимальная нагрузка с полными текстурами.",
    "Высокий FPS с дальностью 80% и включёнными моделями повреждений.",
    "Плавная работа с полными отражениями и толпой 50%.",
    "Повышенное качество текстур и базовые детали.",
    "Сбалансированный уровень с дальностью 90% и дешёвыми эффектами.",
    "Лёгкий баланс теней и динамических RT-теней.",
    "Уверенный средний профиль с базовым освещением и водой.",
    "Оптимум Series S с полной дальностью 100%.",
    "Уверенный баланс Series S с высокими тенями и текстурами.",
    "Уверенный баланс Series S с высокой водой и светом.",
    "Высокий баланс Series S с Ultra-текстурами персонажей и авто.",
    "Высокое качество Series S с Ultra-текстурами (~38.7 FPS DLAA на 5060 Ti).",
    "Плотность мира 75%, Ultra-декали, POM, SSS, волосы и мех.",
    "Все безопасные параметры мира в Ultra на Series S (~33.3 FPS DLAA на 5060 Ti).",
    "Полная плотность мира 100% и все безопасные параметры в Ultra.",
    "Эталон Series S: ALL Ultra + толпа 100% + RT-тени Med (~31.2 FPS DLAA на 5060 Ti).",
    "Включается DLSS Ray Reconstruction (только NVIDIA + активный DLSS).",
    "Максимум профиля Series S (объёмный свет Ultra, RR при DLSS).",
    "Переход на профиль Series X (высокая нагрузка, для RTX 4090 / 5070 Ti+).",
    "Series X с высокими RT-тенями от солнца.",
    "Профиль PS5 Pro с полными Ultra-настройками.",
    "Абсолютный максимум: PS5 Pro, RT-тени Ultra и все безопасные параметры в Ultra.",
]

# Лестницы чистой графики для 25 шагов (0..24)
_DRAW_SCALE_LADDER = [
    "70%",   # 0
    "70%",   # 1
    "70%",   # 2
    "70%",   # 3
    "80%",   # 4
    "80%",   # 5
    "80%",   # 6
    "90%",   # 7
    "90%",   # 8
    "90%",   # 9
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
    "100%",  # 21
    "100%",  # 22
    "100%",  # 23
    "100%",  # 24
]

_DENSITY_LADDER = [
    "0%",    # 0
    "0%",    # 1
    "25%",   # 2
    "25%",   # 3
    "25%",   # 4
    "50%",   # 5
    "50%",   # 6
    "50%",   # 7
    "50%",   # 8
    "50%",   # 9
    "50%",   # 10
    "50%",   # 11
    "50%",   # 12
    "50%",   # 13
    "50%",   # 14
    "75%",   # 15
    "75%",   # 16
    "100%",  # 17
    "100%",  # 18
    "100%",  # 19
    "100%",  # 20
    "100%",  # 21
    "100%",  # 22
    "100%",  # 23
    "100%",  # 24
]

_FULL_REFL_LADDER = [
    "off", "off", "off", "off", "off",  # 0..4
    "on", "on", "on", "on", "on",
    "on", "on", "on", "on", "on",
    "on", "on", "on", "on", "on",
    "on", "on", "on", "on", "on",       # 5..24
]

_TEX_DETAIL_LADDER = [
    "2 levels down",  # 0
    "1 level down",   # 1
    "1 level down",   # 2
    "full", "full", "full", "full", "full",
    "full", "full", "full", "full", "full",
    "full", "full", "full", "full", "full",
    "full", "full", "full", "full", "full",
    "full", "full",   # 3..24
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
    "series-s",  # 8
    "series-s",  # 9
    "series-s",  # 10
    "series-s",  # 11
    "series-s",  # 12
    "series-s",  # 13
    "series-s",  # 14
    "series-s",  # 15
    "series-s",  # 16
    "series-s",  # 17
    "series-s",  # 18
    "series-s",  # 19
    "series-s",  # 20
    "series-x",  # 21
    "series-x",  # 22
    "ps5-pro",   # 23
    "ps5-pro",   # 24
]

_RR_LADDER = [
    "off", "off", "off", "off", "off",
    "off", "off", "off", "off", "off",
    "off", "off", "off", "off", "off",
    "off", "off", "off", "off",         # 0..18
    "on", "on", "on", "on", "on", "on", # 19..24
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
    recommended_frame_rate: str = "120"


def step_name(step_index: int) -> str:
    idx = max(0, min(STEP_COUNT - 1, step_index))
    return STEP_NAMES[idx]


def step_desc(step_index: int) -> str:
    idx = max(0, min(STEP_COUNT - 1, step_index))
    return STEP_DESCS[idx]


def recommend_step_index(sys_info: SystemInfo) -> int:
    """Вычислить базовый индекс точки «Рекомендовано» на ползунке (0..24)."""
    return evaluate_hardware(sys_info).base_step


def resolve_recommended_frame_rate(
    assessment: HardwareAssessment,
    calibration: CommunityCalibration,
) -> str:
    """Без искусственного лока 30: в VODKA 0.9.2/1.1.2 валидный максимум — 120."""
    return "120"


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
    """Преобразовать шаг 0..24 в low/medium/high/ultra по порогам cuts=(med, high, ultra)."""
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
    """Плавно масштабировать расширенные опции [untested] по шагу 0..24.

    Ловушки движка сохранены:
    - shadow_alpha_shadow_quality не выше high (в движке ultra = половинное разрешение);
    - tree_tessellation_enabled всегда off (мерцание деревьев и просадки 1% low).
    """
    q_tex = _level_from_step(idx, (6, 10, 14))
    q_char_tex = _level_from_step(idx, (6, 10, 13))
    q_veh_tex = _level_from_step(idx, (6, 10, 13))
    q_cheap = _level_from_step(idx, (7, 11, 15))
    q_shad = _level_from_step(idx, (8, 11, 16))
    q_alpha_shad = _level_from_step(idx, (8, 11, 99))
    q_hair = _level_from_step(idx, (9, 13, 15))
    q_water_base = _level_from_step(idx, (9, 12, 16))
    # Ловушка движка (#123): water_lighting_quality = low ломает отображение воды.
    q_water_light = _level_from_step(idx, (0, 2, 16))
    q_water_sim = _level_from_step(idx, (10, 13, 16))
    q_light = _level_from_step(idx, (9, 12, 16))
    q_geom = _level_from_step(idx, (10, 13, 16))

    if idx <= 1:
        q_rt_dir = "off"
    elif idx <= 17:
        q_rt_dir = "low"
    elif idx <= 21:
        q_rt_dir = "medium"
    elif idx <= 23:
        q_rt_dir = "high"
    else:
        q_rt_dir = "ultra"

    on_from_4 = "on" if idx >= 4 else "off"
    on_from_8 = "on" if idx >= 8 else "off"
    on_from_10 = "on" if idx >= 10 else "off"
    on_from_13 = "on" if idx >= 13 else "off"
    on_from_14 = "on" if idx >= 14 else "off"

    return {
        # Текстуры и детализация
        "texture_quality": q_tex,
        "ped_max_texture_quality": q_char_tex,
        "ped_prop_max_texture_quality": q_char_tex,
        "vehicle_max_texture_quality": q_veh_tex,
        "weapon_max_texture_quality": q_tex,
        "damage_models_enabled": on_from_4,
        "hair_gpu_memory_budget": q_hair,
        "fur_display_quality": q_hair,
        "decal_quality": q_cheap,
        "deepsurface_quality": q_cheap,
        # Тени и трассировка
        "directional_shadow_quality": q_shad,
        "local_shadow_quality": q_shad,
        "shadow_alpha_shadow_quality": q_alpha_shad,
        "shadow_alpha_tinted_shadows": on_from_10,
        "shadow_long_shadows": on_from_10,
        "shadow_particle_shadows": on_from_10,
        "shadow_soft_shadows": q_shad,
        "rt_directional_shadows": q_rt_dir,
        "rt_lod_light_shadows": on_from_13,
        "rt_dynamic_shadows": on_from_8,
        # Освещение и вода
        "global_illumination_quality": q_light,
        "lighting_quality": q_light,
        "subsurface_scatter_quality": q_cheap,
        "mirror_quality": q_light,
        "reflection_quality": q_light,
        "water_quality": q_water_base,
        "water_lighting_quality": q_water_light,
        "water_simulation_quality": q_water_sim,
        "water_surface_wave_sim_quality": q_water_sim,
        # Геометрия и движок
        "tessellation": q_geom,
        "pom_quality": q_cheap,
        "bvh_quality": q_geom,
        "async_compute_enabled": "on",
        "map_msaa": on_from_14,
        "vrs_enabled": "on",
        "tree_tessellation_enabled": "off",
    }


def generate_profile(
    step_index: int,
    fork: ForkInfo,
    sys_info: SystemInfo,
    recommended_index: int | None = None,
    frame_rate_override: str | None = None,
    current_upscaler: str = "",
) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
    """Сгенерировать целевой профиль чистой графики под шаг, форк и железо.

    upscaler, upscaler_mode и frame_generator в авто-профилях не трогаются;
    frame_generation всегда off, frame_rate по умолчанию 120.
    Мягкие оверрайды (CPU / VRAM / RAM / RT для AMD и Intel) применяются
    только на шагах <= recommended_index.
    """
    idx = max(0, min(STEP_COUNT - 1, step_index))
    is_nvidia = sys_info.gpu_vendor == "nvidia"
    dlss_active = current_upscaler.strip().lower() in ("dlss", "dlss-rr")

    # Жёсткие правила совместимости железа (всегда)
    reflex = "on" if is_nvidia else "off"
    rr = "on" if (is_nvidia and _RR_LADDER[idx] == "on" and dlss_active) else "off"

    console = _CONSOLE_LADDER[idx]
    draw_scale = _DRAW_SCALE_LADDER[idx]
    density = _DENSITY_LADDER[idx]
    full_reflections = _FULL_REFL_LADDER[idx]
    texture_detail = _TEX_DETAIL_LADDER[idx]
    untested = _build_untested_vodka(idx)
    target_fps = frame_rate_override if frame_rate_override else "120"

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
            untested["texture_quality"] = _cap_level(untested["texture_quality"], "high")
            untested["ped_max_texture_quality"] = _cap_level(untested["ped_max_texture_quality"], "high")
            untested["ped_prop_max_texture_quality"] = _cap_level(untested["ped_prop_max_texture_quality"], "high")
            untested["vehicle_max_texture_quality"] = _cap_level(untested["vehicle_max_texture_quality"], "high")
            untested["weapon_max_texture_quality"] = _cap_level(untested["weapon_max_texture_quality"], "high")
            if 0 < sys_info.vram_gb <= 6.5 and idx <= 4 and texture_detail == "full":
                texture_detail = "1 level down"

        if sys_info.gpu_vendor in ("amd", "intel"):
            untested["rt_directional_shadows"] = _cap_level(untested["rt_directional_shadows"], "low")
            untested["bvh_quality"] = _cap_level(untested["bvh_quality"], "medium")

    if fork.fork_id == "lmb_091":
        res_str = f"{sys_info.screen_width}x{sys_info.screen_height}"
        lmb_picture: dict[str, str] = {
            "language": "ru",
            "resolution": res_str,
            "frame_rate": target_fps,
            "frame_generation": "off",
            "reflex": reflex,
            "texture_detail": texture_detail,
        }
        if is_nvidia and rr == "on":
            lmb_picture["rr_preset"] = "e"

        lmb_launch: dict[str, Any] = {
            "console": console,
            "fg_multiplier": "off",
            "ray_reconstruction": (rr == "on"),
            "reflection_quality": untested["reflection_quality"],
            "directional_shadow_quality": untested["directional_shadow_quality"],
            "local_shadow_quality": untested["local_shadow_quality"],
            "water_quality": untested["water_quality"],
            "volumetrics_quality": _level_from_step(idx, (9, 13, 20)),
            "soft_shadows": untested["shadow_soft_shadows"],
            "aniso_16": idx >= 4,
            "rain_fix": True,
            "weather_fix": True,
            "tree_tessellation": False,
        }
        return lmb_picture, untested, lmb_launch

    # VODKA 0.9.2 / vodka-continued 1.1.2
    vodka_picture: dict[str, str] = {
        "frame_rate": target_fps,
        "frame_generation": "off",
        "ray_reconstruction": rr,
        "neural_rendering": "off",
        "full_reflections": full_reflections,
        "texture_sharpness": "sharp",
        "texture_detail": texture_detail,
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
