"""Автоопределение железа, драйвера, разрешения экрана и фоновой нагрузки VRAM."""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
from dataclasses import dataclass, asdict
from typing import Any


@dataclass
class SystemInfo:
    gpu_name: str = "Не определено"
    gpu_vendor: str = "unknown"  # nvidia | amd | intel | unknown
    vram_gb: float = 0.0
    vram_used_bg_gb: float = 0.0
    driver_version: str = ""
    cpu_name: str = "Не определено"
    cpu_threads: int = 0
    ram_gb: float = 0.0
    screen_width: int = 1920
    screen_height: int = 1080
    disk_free_gb: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _run_quiet(args: list[str], timeout: int = 5) -> str:
    try:
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        res = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=flags,
            encoding="utf-8",
            errors="replace",
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def _detect_screen() -> tuple[int, int]:
    if os.name == "nt":
        try:
            user32 = ctypes.windll.user32
            user32.SetProcessDPIAware()
            w = int(user32.GetSystemMetrics(0))
            h = int(user32.GetSystemMetrics(1))
            if w > 0 and h > 0:
                return w, h
        except Exception:
            pass
    return 1920, 1080


def _detect_ram_gb() -> float:
    if os.name == "nt":
        try:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / (1024 ** 3), 1)
        except Exception:
            pass
    return 0.0


def _detect_nvidia_smi(info: SystemInfo) -> bool:
    out = _run_quiet(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,memory.used,driver_version",
            "--format=csv,noheader,nounits",
        ]
    )
    if not out:
        return False
    first = out.splitlines()[0]
    parts = [p.strip() for p in first.split(",")]
    if len(parts) < 4:
        return False
    info.gpu_name = parts[0]
    info.gpu_vendor = "nvidia"
    try:
        info.vram_gb = round(float(parts[1]) / 1024.0, 1)
    except ValueError:
        pass
    try:
        info.vram_used_bg_gb = round(float(parts[2]) / 1024.0, 1)
    except ValueError:
        pass
    info.driver_version = parts[3]
    return True


def get_os_display_name() -> str:
    """Вернуть корректное имя ОС (Windows 11 определяется по сборке >= 22000)."""
    if os.name == "nt":
        ver = platform.version()
        release = platform.release()
        try:
            parts = ver.split(".")
            if release == "10" and len(parts) >= 3 and int(parts[2]) >= 22000:
                release = "11"
        except ValueError:
            pass
        return f"Windows {release} (сборка {ver})"
    return f"{platform.system()} {platform.release()}"


def _detect_gpu_wmi(info: SystemInfo) -> None:
    if os.name != "nt":
        return
    ps = (
        "$gpu = Get-CimInstance Win32_VideoController | "
        "Where-Object { $_.Name -notmatch 'Basic|Virtual|Remote' } | "
        "Sort-Object AdapterRAM -Descending | Select-Object -First 1; "
        "if (-not $gpu) { return }; "
        "$vram = [double]$gpu.AdapterRAM; "
        "$regPath = 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\{4d36e968-e325-11ce-bfc1-08002be10318}\\0*'; "
        "$regItems = Get-ItemProperty -Path $regPath -ErrorAction SilentlyContinue | "
        "Where-Object { $_.'HardwareInformation.qwMemorySize' -gt 0 }; "
        "$matched = $regItems | Where-Object { $_.DriverDesc -eq $gpu.Name } | Select-Object -First 1; "
        "if (-not $matched -and $regItems) { "
        "$matched = $regItems | Sort-Object 'HardwareInformation.qwMemorySize' -Descending | Select-Object -First 1 "
        "}; "
        "if ($matched -and [double]$matched.'HardwareInformation.qwMemorySize' -gt $vram) { "
        "$vram = [double]$matched.'HardwareInformation.qwMemorySize' "
        "}; "
        "Write-Output \"$($gpu.Name)|$vram|$($gpu.DriverVersion)\""
    )
    out = _run_quiet(["powershell", "-NoProfile", "-Command", ps], timeout=8)
    if not out:
        return
    parts = out.splitlines()[0].split("|")
    if parts and parts[0].strip():
        info.gpu_name = parts[0].strip()
        low = info.gpu_name.lower()
        if "nvidia" in low or "geforce" in low or "rtx" in low or "gtx" in low:
            info.gpu_vendor = "nvidia"
        elif "amd" in low or "radeon" in low:
            info.gpu_vendor = "amd"
        elif "intel" in low or "arc" in low:
            info.gpu_vendor = "intel"
    if len(parts) >= 2:
        try:
            ram_bytes = float(parts[1].strip())
            if ram_bytes > 0:
                info.vram_gb = round(ram_bytes / (1024 ** 3), 1)
        except ValueError:
            pass
    if len(parts) >= 3 and not info.driver_version:
        info.driver_version = parts[2].strip()


def _detect_cpu_name() -> str:
    if os.name == "nt":
        out = _run_quiet(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_Processor | Select-Object -First 1).Name",
            ],
            timeout=6,
        )
        if out:
            return out.splitlines()[0].strip()
    return platform.processor() or "Не определено"


def detect_system(target_path: str | None = None) -> SystemInfo:
    """Собрать характеристики текущего ПК."""
    info = SystemInfo()
    info.cpu_threads = os.cpu_count() or 0
    info.ram_gb = _detect_ram_gb()
    info.screen_width, info.screen_height = _detect_screen()
    info.cpu_name = _detect_cpu_name()

    if not _detect_nvidia_smi(info):
        _detect_gpu_wmi(info)

    if target_path and os.path.exists(target_path):
        try:
            usage = shutil.disk_usage(target_path)
            info.disk_free_gb = round(usage.free / (1024 ** 3), 1)
        except Exception:
            pass
    return info


def build_advisor_warnings(info: SystemInfo, fork_id: str) -> list[str]:
    """Сформировать понятные предупреждения для пользователя."""
    warnings: list[str] = []
    if info.vram_used_bg_gb >= 4.0:
        warnings.append(
            f"Сейчас в фоне занято {info.vram_used_bg_gb:.1f} ГБ видеопамяти "
            "(браузер, локальная LLM и т.п.). Закрой лишнее перед игрой — иначе возможны сильные фризы."
        )
    if info.gpu_vendor == "nvidia" and info.driver_version.startswith("621"):
        warnings.append(
            f"Драйвер NVIDIA {info.driver_version}: с DLSS Frame Generation на ветке 621.xx "
            "чаще встречаются вылеты внутри драйвера. При проблемах проверь 617.42."
        )
    if 0 < info.vram_gb <= 8.5:
        warnings.append(
            "Видеопамять ≤ 8 ГБ: не повышай стриминг текстур и дальность, держи DLSS/FSR ниже натива."
        )
    if 0 < info.ram_gb <= 16.5:
        warnings.append(
            "ОЗУ ≤ 16 ГБ: не поднимай стриминг текстур и плотность толпы/трафика выше 50%, чтобы не было фризов."
        )
    if fork_id == "lmb_091":
        warnings.append(
            "LMB v0.9.1: для стабильности 1 раз выполни от администратора: larp.exe nv-profile --mb 2048."
        )
    return warnings
