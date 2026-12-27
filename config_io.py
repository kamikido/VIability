"""Безопасное чтение/запись ВСЕХ графических конфигов VODKA / vodka-continued / LMB.

ВАЖНО: bindings.ini / controls.ini и сохранения никогда не читаются и не изменяются.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from detect_fork import ForkInfo
from detect_system import SystemInfo
from profile_engine import generate_profile

# Ключи из launcher-config.json -> секция launch
VODKA_LAUNCH_KEYS = (
    "console",
    "resolution",
    "vsync",
    "asyncCompute",
    "rt",
    "resizableBar",
    "skipIntro",
    "dlssPreset",
    "rrPreset",
    "weatherFix",
    "renderer",
)

BOOL_LAUNCH_KEYS = {"vsync", "asyncCompute", "resizableBar", "skipIntro", "weatherFix"}

LMB_TOML_GFX_KEYS = (
    "reflection_quality",
    "water_quality",
    "volumetrics_quality",
    "directional_shadow_quality",
    "local_shadow_quality",
    "soft_shadows",
    "aniso_16",
    "ray_reconstruction",
    "rain_fix",
    "weather_fix",
    "tree_tessellation",
    "fg_backend",
    "fg_multiplier",
    "upscaler",
    "upscaler_mode",
)

LMB_PIC_ONLY_KEYS = {
    "upscaler",
    "upscaler_mode",
    "frame_rate",
    "frame_generation",
    "frame_generator",
    "ray_reconstruction",
    "reflex",
    "language",
    "resolution",
    "draw_scale",
    "crowd_density",
    "traffic_density",
    "full_reflections",
    "texture_sharpness",
    "rain_fix",
    "weather_fix",
    "rr_mode",
    "rr_preset",
    "neural_rendering",
    "first_person",
    "motion_blur",
    "taa",
    "gamma",
    "upscaler_sharpening",
    "texture_detail",
    "texture_bias",
    "vram_limit",
}


def load_profiles() -> dict[str, Any]:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return json.loads((base / "profiles.json").read_text(encoding="utf-8"))


def parse_ini(path: Path | None) -> dict[str, dict[str, str]]:
    data: dict[str, dict[str, str]] = {}
    if not path or not path.exists():
        return data
    section = ""
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith(";") or line.startswith("#"):
            continue
        m_sec = re.match(r"^\[([^\]]+)\]$", line)
        if m_sec:
            section = m_sec.group(1).strip()
            data.setdefault(section, {})
            continue
        m_kv = re.match(r"^([A-Za-z0-9_]+)\s*=\s*(.*)$", line)
        if m_kv:
            data.setdefault(section, {})[m_kv.group(1)] = m_kv.group(2).strip()
    return data


def parse_lmb_options(path: Path | None) -> dict[str, list[str]]:
    """Извлечь списки допустимых значений из комментариев LMB settings.ini."""
    opts: dict[str, list[str]] = {}
    if not path or not path.exists():
        return opts
    comments: list[str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        t = raw.strip()
        if t.startswith(";"):
            comments.append(t.lstrip(";").strip())
        elif re.match(r"^([A-Za-z0-9_]+)\s*=", t):
            key = t.split("=", 1)[0].strip()
            joined = " ".join(comments)
            m = re.search(r"Values:\s*([^\.]+)\.", joined)
            if m:
                items = [x.strip() for x in m.group(1).split(",") if x.strip()]
                if 1 < len(items) <= 20:
                    opts[key] = items
            comments = []
        elif t == "" or t.startswith("["):
            comments = []
    return opts


def parse_lmb_toml(path: Path | None) -> dict[str, dict[str, str]]:
    data: dict[str, dict[str, str]] = {}
    if not path or not path.exists():
        return data
    sec = ""
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        t = raw.strip()
        if not t or t.startswith("#"):
            continue
        m_sec = re.match(r"^\[([^\]]+)\]$", t)
        if m_sec:
            sec = m_sec.group(1).strip()
            data.setdefault(sec, {})
            continue
        m_kv = re.match(r"^([A-Za-z0-9_]+)\s*=\s*(.+)$", t)
        if m_kv:
            val = m_kv.group(2).strip().strip('"')
            data.setdefault(sec, {})[m_kv.group(1)] = val
    return data


def _bool_to_str(val: Any) -> str:
    if isinstance(val, bool):
        return "on" if val else "off"
    low = str(val).strip().lower()
    if low in ("true", "1", "on"):
        return "on"
    if low in ("false", "0", "off"):
        return "off"
    return str(val)


def _str_to_bool(val: str) -> bool:
    return str(val).strip().lower() in ("on", "true", "1")


def read_current_state(fork: ForkInfo) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Вернуть (picture_dict, untested_dict, launch_dict) из реальных файлов форка."""
    ini = parse_ini(fork.settings_ini)
    pic = dict(ini.get("picture", {}))
    untested = dict(ini.get("untested", {}))
    launch: dict[str, str] = {}

    if fork.fork_id in ("vodka_092", "vc_112") and fork.launcher_config_json and fork.launcher_config_json.exists():
        try:
            lc = json.loads(fork.launcher_config_json.read_text(encoding="utf-8"))
            lc_launch = lc.get("launch", {})
            if isinstance(lc_launch, dict):
                for k in VODKA_LAUNCH_KEYS:
                    if k in lc_launch and lc_launch[k] is not None:
                        launch[k] = _bool_to_str(lc_launch[k])
        except Exception:
            pass

    if fork.fork_id == "lmb_091" and fork.lmb_toml and fork.lmb_toml.exists():
        toml = parse_lmb_toml(fork.lmb_toml)
        meta = toml.get("meta", {})
        if "console" in meta:
            launch["console"] = meta["console"]
        for k, v in toml.get("graphics", {}).items():
            norm = _bool_to_str(v)
            if k in pic and pic[k] == "default":
                pic[k] = norm
            elif k not in pic and k in (
                "reflection_quality",
                "water_quality",
                "volumetrics_quality",
                "directional_shadow_quality",
                "local_shadow_quality",
                "soft_shadows",
                "aniso_16",
                "ray_reconstruction",
                "rain_fix",
                "weather_fix",
                "tree_tessellation",
                "fg_backend",
                "fg_multiplier",
            ):
                pic[k] = norm
        for k, v in toml.get("raw_block", {}).items():
            norm = _bool_to_str(v)
            if k in untested and untested[k] == "default":
                untested[k] = norm

    return pic, untested, launch


def build_target_settings(
    fork: ForkInfo,
    step_index: int,
    sys_info: SystemInfo,
    manual_overrides: dict[str, str] | None = None,
    current_state: tuple[dict[str, str], dict[str, str], dict[str, str]] | None = None,
    recommended_index: int | None = None,
    frame_rate_override: str | None = None,
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Сформировать целевые (picture, untested, launch_str) безопасно.

    Меняем ТОЛЬКО:
    - ключи, которые реально найдены в конфигах форка;
    - ключи, которые пользователь явно изменил вручную (manual_overrides);
    - базовый [picture], если settings.ini ещё отсутствует или пуст.
    Расширенные [untested] не дописываются вслепую, а незнакомые ключи не трогаются.
    """
    overrides = manual_overrides or {}
    cur_pic, cur_untested, cur_launch = current_state if current_state is not None else read_current_state(fork)
    cur_upscaler = cur_pic.get("upscaler", "")
    raw_pic, raw_untested, raw_launch = generate_profile(
        step_index,
        fork,
        sys_info,
        recommended_index=recommended_index,
        frame_rate_override=frame_rate_override,
        current_upscaler=cur_upscaler,
    )
    raw_launch_str: dict[str, str] = {k: _bool_to_str(v) for k, v in raw_launch.items()}

    # Фильтруем генерируемые значения по реально существующим ключам
    if cur_pic:
        pic: dict[str, str] = {k: v for k, v in raw_pic.items() if k in cur_pic}
    else:
        pic = dict(raw_pic)

    untested: dict[str, str] = {k: v for k, v in raw_untested.items() if k in cur_untested}

    if fork.fork_id == "lmb_091":
        # В lmb.toml обновляем только реально существующие ключи (и console)
        launch: dict[str, str] = {
            k: v for k, v in raw_launch_str.items() if k in cur_launch or k in cur_pic or k == "console"
        }
    else:
        launch = {k: v for k, v in raw_launch_str.items() if k in cur_launch}

    # Ручные правки пользователя применяются явно всегда
    for k, v in overrides.items():
        if fork.fork_id == "lmb_091":
            if k == "console":
                launch[k] = v
            elif k in pic or k in cur_pic or k in LMB_PIC_ONLY_KEYS:
                pic[k] = v
            elif k in launch or k in untested or k in cur_untested or k in LMB_TOML_GFX_KEYS:
                if k in launch or k in LMB_TOML_GFX_KEYS:
                    launch[k] = v
                if k in untested or k in cur_untested or k in raw_untested:
                    untested[k] = v
            else:
                untested[k] = v
            continue

        if k in launch or k in cur_launch or k in VODKA_LAUNCH_KEYS:
            launch[k] = v
            continue
        if k in pic or k in cur_pic:
            pic[k] = v
        elif k in untested or k in cur_untested:
            untested[k] = v
        elif k in LMB_PIC_ONLY_KEYS:
            pic[k] = v
        else:
            untested[k] = v

    return pic, untested, launch


def _backup_dir(fork: ForkInfo) -> Path:
    return fork.root_dir / "_configurator_backup"


def _backup_targets(fork: ForkInfo) -> list[tuple[Path | None, str]]:
    return [
        (fork.settings_ini, "settings.ini"),
        (fork.launcher_config_json, "launcher-config.json"),
        (fork.lmb_toml, "lmb.toml"),
    ]


def has_backup(fork: ForkInfo) -> bool:
    bdir = _backup_dir(fork)
    if not bdir.exists():
        return False
    for _src, name in _backup_targets(fork):
        if (bdir / f"latest_{name}").exists() or (bdir / f"original_{name}").exists():
            return True
    return False


def has_original_backup(fork: ForkInfo) -> bool:
    bdir = _backup_dir(fork)
    if not bdir.exists():
        return False
    for _src, name in _backup_targets(fork):
        if (bdir / f"original_{name}").exists():
            return True
    return False


def _cleanup_legacy_snaps(bdir: Path) -> None:
    """Удалить старые директории snap_* от прошлых версий, чтобы папка не разрасталась."""
    try:
        for child in bdir.iterdir():
            if child.is_dir() and child.name.startswith("snap_"):
                shutil.rmtree(child, ignore_errors=True)
    except Exception:
        pass


def _create_backup(fork: ForkInfo) -> Path:
    """Компактный бэкап без разрастания папок: original_<name> (1 раз) и latest_<name>."""
    bdir = _backup_dir(fork)
    bdir.mkdir(parents=True, exist_ok=True)
    _cleanup_legacy_snaps(bdir)

    for src, name in _backup_targets(fork):
        if src and src.exists():
            orig = bdir / f"original_{name}"
            if not orig.exists():
                shutil.copy2(src, orig)
            shutil.copy2(src, bdir / f"latest_{name}")
    return bdir


def restore_backup(fork: ForkInfo, mode: str = "latest") -> tuple[bool, str]:
    """Восстановить бэкап: mode='latest' (последний) или mode='original' (исходный)."""
    bdir = _backup_dir(fork)
    if not has_backup(fork):
        return False, "Бэкап не найден."

    prefix = "original" if mode == "original" else "latest"
    restored: list[str] = []
    for dst, name in _backup_targets(fork):
        bak = bdir / f"{prefix}_{name}"
        if not bak.exists() and prefix == "original":
            bak = bdir / f"latest_{name}"
        if dst and bak.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bak, dst)
            restored.append(name)

    if not restored:
        return False, "Файлы бэкапа не найдены."
    label = "исходные настройки" if prefix == "original" else "последний бэкап"
    return True, f"Восстановлено ({label}): " + ", ".join(restored)


def clear_backups(fork: ForkInfo) -> tuple[bool, str]:
    """Удалить папку _configurator_backup для освобождения места."""
    bdir = _backup_dir(fork)
    if not bdir.exists():
        return False, "Бэкапов нет."
    try:
        shutil.rmtree(bdir)
        return True, "Бэкапы удалены."
    except Exception as exc:
        return False, f"Не удалось удалить бэкапы: {exc}"


def _write_vodka_ini(path: Path, picture: dict[str, str], untested: dict[str, str]) -> None:
    lines = ["[picture]"]
    for k, v in picture.items():
        lines.append(f"{k} = {v}")
    if untested:
        lines.append("")
        lines.append("[untested]")
        for k, v in untested.items():
            lines.append(f"{k} = {v}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _update_ini_preserving_comments(path: Path, updates: dict[str, dict[str, str]]) -> None:
    if not path.exists():
        lines: list[str] = []
        for sec, kv in updates.items():
            if not kv:
                continue
            lines.append(f"[{sec}]")
            for k, v in kv.items():
                lines.append(f"{k} = {v}")
            lines.append("")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8")
        return

    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    out_lines: list[str] = []
    current_sec = ""
    seen_sections: set[str] = set()
    written_keys: dict[str, set[str]] = {sec: set() for sec in updates}

    def _flush_missing(sec: str) -> None:
        if not sec or sec not in updates:
            return
        missing = [(k, v) for k, v in updates[sec].items() if k not in written_keys[sec]]
        if not missing:
            return
        # Вставляем недостающие ключи перед завершающими пустыми строками секции
        trailing_blanks: list[str] = []
        while out_lines and out_lines[-1].strip() == "":
            trailing_blanks.append(out_lines.pop())
        for k, v in missing:
            out_lines.append(f"{k} = {v}")
            written_keys[sec].add(k)
        out_lines.extend(reversed(trailing_blanks))

    for line in raw_lines:
        stripped = line.strip()
        m_sec = re.match(r"^\[([^\]]+)\]$", stripped)
        if m_sec:
            _flush_missing(current_sec)
            current_sec = m_sec.group(1).strip()
            seen_sections.add(current_sec)
            out_lines.append(line)
            continue
        m_kv = re.match(r"^([A-Za-z0-9_]+)\s*=", stripped)
        if m_kv and current_sec in updates and m_kv.group(1) in updates[current_sec]:
            k = m_kv.group(1)
            out_lines.append(f"{k} = {updates[current_sec][k]}")
            written_keys[current_sec].add(k)
            continue
        out_lines.append(line)

    _flush_missing(current_sec)

    for sec, kv in updates.items():
        if sec not in seen_sections and kv:
            if out_lines and out_lines[-1].strip() != "":
                out_lines.append("")
            out_lines.append(f"[{sec}]")
            for k, v in kv.items():
                out_lines.append(f"{k} = {v}")

    path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


def _format_toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    low = str(val).strip().lower()
    if low in ("on", "true"):
        return "true"
    if low in ("off", "false"):
        return "false"
    return f'"{val}"'


def _update_lmb_toml(path: Path, console: str, graphics: dict[str, Any], raw_block: dict[str, str]) -> None:
    if not path.exists():
        return
    section_updates: dict[str, dict[str, Any]] = {
        "meta": {"console": console},
        "graphics": dict(graphics),
        "raw_block": dict(raw_block),
    }

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    out: list[str] = []
    sec = ""
    seen_sections: set[str] = set()
    written_keys: dict[str, set[str]] = {s: set() for s in section_updates}

    def _flush_missing(s_name: str) -> None:
        if not s_name or s_name not in section_updates:
            return
        missing = [(k, v) for k, v in section_updates[s_name].items() if k not in written_keys[s_name]]
        if not missing:
            return
        trailing_blanks: list[str] = []
        while out and out[-1].strip() == "":
            trailing_blanks.append(out.pop())
        for k, v in missing:
            out.append(f"{k} = {_format_toml_value(v)}")
            written_keys[s_name].add(k)
        out.extend(reversed(trailing_blanks))

    for line in lines:
        s = line.strip()
        m_sec = re.match(r"^\[([^\]]+)\]$", s)
        if m_sec:
            _flush_missing(sec)
            sec = m_sec.group(1).strip()
            seen_sections.add(sec)
            out.append(line)
            continue
        m_kv = re.match(r"^([A-Za-z0-9_]+)\s*=", s)
        if m_kv and sec in section_updates and m_kv.group(1) in section_updates[sec]:
            k = m_kv.group(1)
            out.append(f"{k} = {_format_toml_value(section_updates[sec][k])}")
            written_keys[sec].add(k)
            continue
        out.append(line)

    _flush_missing(sec)

    for s_name, kv in section_updates.items():
        if s_name == "raw_block":
            # Не создаём [raw_block], если этой секции не было в lmb.toml старой/минимальной версии
            continue
        if s_name not in seen_sections and kv:
            if out and out[-1].strip() != "":
                out.append("")
            out.append(f"[{s_name}]")
            for k, v in kv.items():
                out.append(f"{k} = {_format_toml_value(v)}")

    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def apply_profile(
    fork: ForkInfo,
    step_index: int,
    sys_info: SystemInfo,
    manual_overrides: dict[str, str] | None = None,
    recommended_index: int | None = None,
    frame_rate_override: str | None = None,
) -> tuple[bool, str]:
    if fork.fork_id == "unknown":
        return False, "Сначала выбери папку с установленным форком."

    _create_backup(fork)
    cur_state = read_current_state(fork)
    pic, untested, launch = build_target_settings(
        fork,
        step_index,
        sys_info,
        manual_overrides,
        current_state=cur_state,
        recommended_index=recommended_index,
        frame_rate_override=frame_rate_override,
    )

    try:
        if fork.fork_id == "lmb_091":
            if fork.settings_ini:
                _update_ini_preserving_comments(
                    fork.settings_ini,
                    {"picture": pic, "untested": untested},
                )
            if fork.lmb_toml and fork.lmb_toml.exists():
                gfx: dict[str, Any] = {k: v for k, v in launch.items() if k != "console"}
                console = launch.get("console", "series-s")
                for k in LMB_TOML_GFX_KEYS:
                    if k in pic:
                        gfx[k] = pic[k]
                if "frame_generation" in pic and (not manual_overrides or "fg_multiplier" not in manual_overrides):
                    gfx["fg_multiplier"] = pic["frame_generation"]
                _update_lmb_toml(fork.lmb_toml, console, gfx, untested)
        else:
            if fork.settings_ini:
                cur_pic, cur_untested, _ = cur_state
                merged_pic = {**cur_pic, **pic}
                merged_untested = {**cur_untested, **untested}
                _write_vodka_ini(fork.settings_ini, merged_pic, merged_untested)
            if fork.launcher_config_json and fork.launcher_config_json.exists():
                lc = json.loads(fork.launcher_config_json.read_text(encoding="utf-8"))
                lc_launch = lc.setdefault("launch", {})
                for k, v in launch.items():
                    if k in BOOL_LAUNCH_KEYS:
                        lc_launch[k] = _str_to_bool(v)
                    else:
                        lc_launch[k] = v
                fork.launcher_config_json.write_text(
                    json.dumps(lc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
                )
    except Exception as exc:
        return False, f"Ошибка записи конфига: {exc}"

    return True, "Применено. Бэкап сохранён в _configurator_backup."
