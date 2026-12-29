"""Юнит-тесты для критичной логики vodka-configurator (без внешних зависимостей)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import community_stats
import config_io
import detect_fork
import detect_system
import diagnostics
import hardware_scoring
import launcher
import profile_engine


def _make_nvidia_sys(vram_gb: float = 16.0, ram_gb: float = 32.0, w: int = 1920, h: int = 1080) -> detect_system.SystemInfo:
    return detect_system.SystemInfo(
        gpu_name="NVIDIA GeForce RTX 4070",
        gpu_vendor="nvidia",
        vram_gb=vram_gb,
        ram_gb=ram_gb,
        screen_width=w,
        screen_height=h,
    )


def _make_amd_sys(vram_gb: float = 16.0) -> detect_system.SystemInfo:
    return detect_system.SystemInfo(
        gpu_name="AMD Radeon RX 7800 XT",
        gpu_vendor="amd",
        vram_gb=vram_gb,
        ram_gb=32.0,
        screen_width=2560,
        screen_height=1440,
    )


class TestProfileEngine(unittest.TestCase):
    def test_all_twenty_five_steps_and_weather_fix(self) -> None:
        fk = detect_fork.ForkInfo(fork_id="vc_112", display_name="vc", root_dir=Path("C:/dummy"))
        sys_info = _make_nvidia_sys()
        self.assertEqual(profile_engine.STEP_COUNT, 25)
        for step in range(profile_engine.STEP_COUNT):
            pic, untested, launch = profile_engine.generate_profile(step, fk, sys_info, current_upscaler="dlss")
            self.assertNotIn("upscaler", pic)
            self.assertNotIn("upscaler_mode", pic)
            self.assertNotIn("frame_generator", pic)
            self.assertEqual(pic["frame_generation"], "off")
            self.assertEqual(pic["frame_rate"], "120")
            self.assertIn("texture_detail", pic)
            self.assertIn("texture_quality", untested)
            self.assertNotEqual(untested["water_lighting_quality"], "low")
            self.assertIn("weatherFix", launch)
            self.assertNotIn("rainFix", launch)

    def test_potato_mode_step_0(self) -> None:
        fk = detect_fork.ForkInfo(fork_id="vodka_092", display_name="vodka", root_dir=Path("C:/dummy"))
        pic, untested, _launch = profile_engine.generate_profile(0, fk, _make_nvidia_sys())
        self.assertEqual(pic["crowd_density"], "0%")
        self.assertEqual(pic["traffic_density"], "0%")
        self.assertEqual(pic["draw_scale"], "70%")
        self.assertEqual(pic["texture_detail"], "2 levels down")
        self.assertEqual(pic["full_reflections"], "off")
        self.assertEqual(untested["rt_directional_shadows"], "off")

    def test_amd_and_rr_rules(self) -> None:
        fk = detect_fork.ForkInfo(fork_id="vodka_092", display_name="vodka", root_dir=Path("C:/dummy"))
        pic_amd, _u, _l = profile_engine.generate_profile(24, fk, _make_amd_sys(), current_upscaler="dlss")
        self.assertNotIn("upscaler", pic_amd)
        self.assertNotIn("frame_generator", pic_amd)
        self.assertEqual(pic_amd["reflex"], "off")
        self.assertEqual(pic_amd["ray_reconstruction"], "off")

        # На NVIDIA RR включается с шага 20+ только если у игрока выбран DLSS
        nv_sys = _make_nvidia_sys()
        pic_nv_dlss, _u2, _l2 = profile_engine.generate_profile(20, fk, nv_sys, current_upscaler="dlss")
        self.assertEqual(pic_nv_dlss["ray_reconstruction"], "on")
        pic_nv_off, _u3, _l3 = profile_engine.generate_profile(24, fk, nv_sys, current_upscaler="off")
        self.assertEqual(pic_nv_off["ray_reconstruction"], "off")

    def test_soft_vs_hard_overrides(self) -> None:
        fk = detect_fork.ForkInfo(fork_id="vodka_092", display_name="vodka", root_dir=Path("C:/dummy"))
        weak_cpu_sys = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce RTX 4090",
            gpu_vendor="nvidia",
            vram_gb=24.0,
            cpu_name="Intel Core i5-4590",
            ram_gb=32.0,
            screen_width=1920,
            screen_height=1080,
        )
        # На шаге <= recommended_index мягкий оверрайд режет толпу и ставит series-s
        pic_capped, _u1, launch_capped = profile_engine.generate_profile(19, fk, weak_cpu_sys, recommended_index=19)
        self.assertEqual(pic_capped["crowd_density"], "50%")
        self.assertEqual(launch_capped["console"], "series-s")

        # При ручном сдвиге вправо (> recommended_index) пользователь свободно получает 100%
        pic_free, _u2, launch_free = profile_engine.generate_profile(23, fk, weak_cpu_sys, recommended_index=19)
        self.assertEqual(pic_free["crowd_density"], "100%")
        self.assertEqual(launch_free["console"], "ps5-pro")

        # Жёсткие правила совместимости работают всегда (AMD не получает RR даже выше рекомендации)
        amd_sys = _make_amd_sys()
        pic_amd, _u3, _l3 = profile_engine.generate_profile(24, fk, amd_sys, recommended_index=10, current_upscaler="dlss")
        self.assertEqual(pic_amd["reflex"], "off")
        self.assertEqual(pic_amd["ray_reconstruction"], "off")

    def test_step_24_absolute_ultra_and_engine_guards(self) -> None:
        fk_vc = detect_fork.ForkInfo(fork_id="vc_112", display_name="vc", root_dir=Path("C:/dummy"))
        fk_lmb = detect_fork.ForkInfo(fork_id="lmb_091", display_name="lmb", root_dir=Path("C:/dummy"))
        top_sys = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce RTX 5090",
            gpu_vendor="nvidia",
            vram_gb=32.0,
            cpu_name="AMD Ryzen 9 9900X3D",
            ram_gb=64.0,
            screen_width=2560,
            screen_height=1440,
        )
        pic, untested, launch = profile_engine.generate_profile(24, fk_vc, top_sys, current_upscaler="dlss")
        self.assertEqual(launch["console"], "ps5-pro")
        self.assertNotIn("upscaler", pic)
        self.assertNotIn("upscaler_mode", pic)
        self.assertEqual(pic["frame_generation"], "off")
        self.assertEqual(pic["frame_rate"], "120")
        self.assertEqual(pic["ray_reconstruction"], "on")
        self.assertEqual(pic["crowd_density"], "100%")

        ultra_keys = (
            "texture_quality",
            "ped_max_texture_quality",
            "vehicle_max_texture_quality",
            "weapon_max_texture_quality",
            "hair_gpu_memory_budget",
            "fur_display_quality",
            "decal_quality",
            "deepsurface_quality",
            "directional_shadow_quality",
            "local_shadow_quality",
            "shadow_soft_shadows",
            "rt_directional_shadows",
            "global_illumination_quality",
            "lighting_quality",
            "subsurface_scatter_quality",
            "mirror_quality",
            "reflection_quality",
            "water_quality",
            "water_lighting_quality",
            "water_simulation_quality",
            "water_surface_wave_sim_quality",
            "tessellation",
            "pom_quality",
            "bvh_quality",
        )
        for key in ultra_keys:
            self.assertEqual(untested[key], "ultra", f"{key} должен быть ultra на шаге 24")

        # Ловушки движка защищены даже на абсолютном максимуме
        self.assertEqual(untested["shadow_alpha_shadow_quality"], "high")
        self.assertEqual(untested["tree_tessellation_enabled"], "off")

        lmb_pic, _lu, lmb_launch = profile_engine.generate_profile(24, fk_lmb, top_sys, current_upscaler="dlss")
        self.assertNotIn("upscaler", lmb_pic)
        self.assertNotIn("upscaler_mode", lmb_pic)
        self.assertEqual(lmb_launch["volumetrics_quality"], "ultra")
        self.assertFalse(lmb_launch["tree_tessellation"])

    def test_unlimited_frame_rate_and_top_step(self) -> None:
        sys_1080_top = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce RTX 5090",
            gpu_vendor="nvidia",
            vram_gb=32.0,
            cpu_name="AMD Ryzen 9 9950X3D",
            ram_gb=64.0,
            screen_width=1920,
            screen_height=1080,
        )
        rec_top = profile_engine.recommend_profile(sys_1080_top, fork_id="vc_112", stats_data={}, allow_network=False)
        self.assertEqual(rec_top.recommended_frame_rate, "120")
        self.assertEqual(rec_top.step_index, 24)

        sys_mid = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce RTX 5060 Ti",
            gpu_vendor="nvidia",
            vram_gb=16.0,
            cpu_name="AMD Ryzen 7 5700X",
            ram_gb=32.0,
            screen_width=1920,
            screen_height=1080,
        )
        rec_mid = profile_engine.recommend_profile(sys_mid, fork_id="vc_112", stats_data={}, allow_network=False)
        self.assertEqual(rec_mid.recommended_frame_rate, "120")
        self.assertEqual(rec_mid.step_index, 13)


class TestHardwareScoring(unittest.TestCase):
    def test_calibration_builds(self) -> None:
        # RTX 5060 Ti 16GB + Ryzen 7 5700X + 32GB + 1080p -> 13..17
        s_5060ti = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce RTX 5060 Ti",
            gpu_vendor="nvidia",
            vram_gb=16.0,
            cpu_name="AMD Ryzen 7 5700X 8-Core Processor",
            ram_gb=32.0,
            screen_width=1920,
            screen_height=1080,
        )
        a_5060ti = hardware_scoring.evaluate_hardware(s_5060ti)
        self.assertFalse(a_5060ti.gpu_estimated)
        self.assertFalse(a_5060ti.cpu_estimated)
        self.assertEqual(a_5060ti.base_step, 13)

        # RTX 4090 24GB + Ryzen 7 7800X3D + 32GB + 1440p -> 19..24
        s_4090 = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce RTX 4090",
            gpu_vendor="nvidia",
            vram_gb=24.0,
            cpu_name="AMD Ryzen 7 7800X3D",
            ram_gb=32.0,
            screen_width=2560,
            screen_height=1440,
        )
        a_4090 = hardware_scoring.evaluate_hardware(s_4090)
        self.assertIn(a_4090.base_step, range(17, 22))

        # Ryzen 9 9900X3D есть в справочнике (est=False)
        s_9900x3d, est_9900x3d = hardware_scoring.score_cpu("AMD Ryzen 9 9900X3D")
        self.assertFalse(est_9900x3d)
        self.assertGreaterEqual(s_9900x3d, 95.0)

        # Intel Core i7-11700KF добавлен в справочник (est=False)
        s_11700kf, est_11700kf = hardware_scoring.score_cpu("Intel Core i7-11700KF")
        self.assertFalse(est_11700kf)
        self.assertEqual(s_11700kf, 54.0)

        # Intel Arc B580 консервативно оценён ниже RTX 2070 Super (по VI/AmericasLauncher #842)
        b580_raw, _b580_rt, b580_est = hardware_scoring.score_gpu("Intel Arc B580", 12.0, "intel")
        rtx2070s_raw, _rtx_rt, _rtx_est = hardware_scoring.score_gpu("NVIDIA GeForce RTX 2070 Super", 8.0, "nvidia")
        self.assertFalse(b580_est)
        self.assertLess(b580_raw, rtx2070s_raw)

        # RTX 4090 + Core i5-4590 -> bottleneck == cpu, заметно ниже
        s_bn = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce RTX 4090",
            gpu_vendor="nvidia",
            vram_gb=24.0,
            cpu_name="Intel(R) Core(TM) i5-4590 CPU @ 3.30GHz",
            ram_gb=16.0,
            screen_width=1920,
            screen_height=1080,
        )
        a_bn = hardware_scoring.evaluate_hardware(s_bn)
        self.assertEqual(a_bn.bottleneck, "cpu")
        self.assertLess(a_bn.base_step, a_4090.base_step - 4)

        # GTX 1660 Super 6GB + Core i5-10400F + 16GB + 1080p -> 1..4
        s_1660s = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce GTX 1660 SUPER",
            gpu_vendor="nvidia",
            vram_gb=6.0,
            cpu_name="Intel Core i5-10400F",
            ram_gb=16.0,
            screen_width=1920,
            screen_height=1080,
        )
        a_1660s = hardware_scoring.evaluate_hardware(s_1660s)
        self.assertIn(a_1660s.base_step, range(1, 5))

        # RTX 4060 Laptop ниже десктопной RTX 4060
        s_desk = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce RTX 4060",
            gpu_vendor="nvidia",
            vram_gb=8.0,
            cpu_name="AMD Ryzen 5 5600",
            ram_gb=16.0,
            screen_width=1920,
            screen_height=1080,
        )
        s_lap = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce RTX 4060 Laptop GPU",
            gpu_vendor="nvidia",
            vram_gb=8.0,
            cpu_name="Intel Core i7-13650HX",
            ram_gb=16.0,
            screen_width=1920,
            screen_height=1080,
        )
        self.assertLess(
            hardware_scoring.evaluate_hardware(s_lap).gpu_score,
            hardware_scoring.evaluate_hardware(s_desk).gpu_score,
        )

        # Неизвестная модель -> фолбэк с gpu_estimated = True
        raw, rt, est = hardware_scoring.score_gpu("NVIDIA GeForce RTX 6090 Ti", 32.0, "nvidia")
        self.assertTrue(est)
        self.assertGreater(raw, 80.0)
        self.assertGreater(rt, 80.0)

    def test_cpus_from_community_data(self) -> None:
        s_1600, est_1600 = hardware_scoring.score_cpu("AMD Ryzen 5 1600")
        s_3600, _est_3600 = hardware_scoring.score_cpu("AMD Ryzen 5 3600")
        self.assertFalse(est_1600)
        self.assertLess(s_1600, 30.0)
        self.assertLess(s_1600, s_3600)

        for name in ("AMD Ryzen 7 8745HX", "AMD Ryzen 7 4800H", "Intel Core i5-12600"):
            sc, est = hardware_scoring.score_cpu(name)
            self.assertFalse(est, f"{name} должен быть в hardware_tiers.json")
            self.assertGreater(sc, 30.0)

        s_1200, est_1200 = hardware_scoring.score_cpu("AMD Ryzen 3 1200")
        self.assertTrue(est_1200)
        self.assertLess(s_1200, 30.0)


class TestDiagnostics(unittest.TestCase):
    def test_export_diagnostics_zip_and_primary_log_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "fork"
            logs_dir = root / "logs"
            logs_dir.mkdir(parents=True)
            settings_ini = root / "settings.ini"
            settings_ini.write_text("[picture]\nupscaler = dlss\n", encoding="utf-8")
            (root / "bindings.ini").write_text("secret = keep_out\n", encoding="utf-8")
            (root / "victory.log").write_text("victory log ok\n", encoding="utf-8")
            (logs_dir / "crash.log").write_text("crash log sample\n", encoding="utf-8")

            fk = detect_fork.ForkInfo(
                fork_id="vodka_092",
                display_name="VODKA 0.9.2",
                root_dir=root,
                settings_ini=settings_ini,
            )
            sys_info = _make_nvidia_sys()
            rec = profile_engine.recommend_profile(sys_info, fork_id="vodka_092", stats_data={}, allow_network=False)

            primary = diagnostics.get_primary_log_dir(fk)
            self.assertEqual(primary, logs_dir)

            out_dir = Path(tmp) / "reports"
            fake_env = {"APPDATA": str(Path(tmp) / "appdata"), "LOCALAPPDATA": str(Path(tmp) / "localappdata")}
            with mock.patch.dict("os.environ", fake_env):
                ok, zip_path, _msg, count = diagnostics.export_diagnostics_zip(fk, sys_info, rec, target_dir=out_dir)
            self.assertTrue(ok)
            self.assertIsNotNone(zip_path)
            self.assertTrue(zip_path.exists())
            self.assertEqual(count, 2)

            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("system_report.json", names)
                self.assertIn("configs/settings.ini", names)
                self.assertIn("logs/victory.log", names)
                self.assertIn("logs/crash.log", names)
                self.assertFalse(any("bindings" in n.lower() for n in names))
                report = json.loads(zf.read("system_report.json").decode("utf-8"))
                self.assertIn("assessment", report)
                self.assertIn("calibration", report)


class TestConfigIO(unittest.TestCase):
    def _count_diffs(
        self,
        fk: detect_fork.ForkInfo,
        step_idx: int,
        sys_info: detect_system.SystemInfo,
        overrides: dict[str, str] | None = None,
    ) -> int:
        cur_pic, cur_untested, cur_launch = config_io.read_current_state(fk)
        tgt_pic, tgt_untested, tgt_launch = config_io.build_target_settings(fk, step_idx, sys_info, overrides)
        cur_all = {**cur_untested, **cur_pic, **cur_launch}
        tgt_all = {**tgt_untested, **tgt_pic, **tgt_launch}
        return sum(1 for k, v in tgt_all.items() if cur_all.get(k, "default").lower() != v.lower())

    def test_vodka_roundtrip_zero_diffs_and_compact_backups(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / "data" / "7952987A" / "settings.ini"
            settings.parent.mkdir(parents=True)
            settings.write_text(
                "[picture]\n"
                "upscaler = off\n"
                "upscaler_mode = balanced\n"
                "custom_user_key = keep_me\n",
                encoding="utf-8",
            )
            lc = root / "launcher-config.json"
            lc.write_text(json.dumps({"launch": {"console": "series-s", "vsync": True, "otherKey": 42}}), encoding="utf-8")

            # Создаём старую snap_* папку, чтобы убедиться, что она подчищается
            legacy_snap = root / "_configurator_backup" / "snap_20250101_000000"
            legacy_snap.mkdir(parents=True)
            (legacy_snap / "settings.ini").write_text("old", encoding="utf-8")

            fk = detect_fork.ForkInfo(
                fork_id="vc_112",
                display_name="vodka-continued 1.1.2",
                root_dir=root,
                settings_ini=settings,
                launcher_config_json=lc,
            )
            sys_info = _make_nvidia_sys()

            ok, _msg = config_io.apply_profile(fk, 5, sys_info)
            self.assertTrue(ok)
            self.assertEqual(self._count_diffs(fk, 5, sys_info), 0)

            ini_text = settings.read_text(encoding="utf-8")
            # Апскейлер пользователя не трогается, чужой ключ сохранён, неизвестные [untested] не дописаны
            self.assertIn("upscaler = off", ini_text)
            self.assertIn("upscaler_mode = balanced", ini_text)
            self.assertIn("custom_user_key = keep_me", ini_text)
            self.assertNotIn("[untested]", ini_text)
            self.assertNotIn("frame_generation", ini_text)

            lc_data = json.loads(lc.read_text(encoding="utf-8"))
            self.assertEqual(lc_data["launch"]["otherKey"], 42)
            self.assertNotIn("weatherFix", lc_data["launch"])

            bdir = root / "_configurator_backup"
            self.assertFalse(legacy_snap.exists())
            self.assertTrue((bdir / "original_settings.ini").exists())
            self.assertTrue((bdir / "latest_settings.ini").exists())
            self.assertEqual([p.name for p in bdir.iterdir() if p.is_dir()], [])

            # Повторное применение не перезаписывает original_settings.ini
            ok2, _msg2 = config_io.apply_profile(fk, 2, sys_info)
            self.assertTrue(ok2)
            self.assertEqual(self._count_diffs(fk, 2, sys_info), 0)
            self.assertIn("upscaler = off", (bdir / "original_settings.ini").read_text(encoding="utf-8"))

            # Восстановление original возвращает исходное состояние
            ok_r, _msg_r = config_io.restore_backup(fk, mode="original")
            self.assertTrue(ok_r)
            self.assertIn("upscaler = off", settings.read_text(encoding="utf-8"))

            # Очистка бэкапов удаляет _configurator_backup
            ok_c, _msg_c = config_io.clear_backups(fk)
            self.assertTrue(ok_c)
            self.assertFalse(bdir.exists())

    def test_preserves_user_upscaler_on_apply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / "data" / "7952987A" / "settings.ini"
            settings.parent.mkdir(parents=True)
            settings.write_text(
                "[picture]\n"
                "upscaler = fsr\n"
                "upscaler_mode = balanced\n"
                "frame_generation = 2x\n"
                "frame_rate = 30\n",
                encoding="utf-8",
            )
            fk = detect_fork.ForkInfo(
                fork_id="vc_112",
                display_name="vodka-continued 1.1.2",
                root_dir=root,
                settings_ini=settings,
            )
            ok, _msg = config_io.apply_profile(fk, 14, _make_nvidia_sys())
            self.assertTrue(ok)
            ini_text = settings.read_text(encoding="utf-8")
            self.assertIn("upscaler = fsr", ini_text)
            self.assertIn("upscaler_mode = balanced", ini_text)
            self.assertIn("frame_generation = off", ini_text)
            self.assertIn("frame_rate = 120", ini_text)

    def test_lmb_preserves_comments_appends_missing_and_applies_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / "settings.ini"
            settings.write_text(
                "[picture]\n"
                "; Values: en, ru.\n"
                "language = en\n"
                "; Комментарий должен сохраниться\n"
                "upscaler = off\n",
                encoding="utf-8",
            )
            toml = root / "lmb.toml"
            toml.write_text(
                "[meta]\n"
                'console = "series-s"\n\n'
                "[graphics]\n"
                'upscaler = "off"\n',
                encoding="utf-8",
            )

            fk = detect_fork.ForkInfo(
                fork_id="lmb_091",
                display_name="LMB v0.9.1 (Moonshot)",
                root_dir=root,
                settings_ini=settings,
                lmb_toml=toml,
                experimental=False,
            )
            sys_info = _make_nvidia_sys()
            overrides = {"language": "en", "reflection_quality": "ultra"}

            ok, _msg = config_io.apply_profile(fk, 4, sys_info, manual_overrides=overrides)
            self.assertTrue(ok)

            ini_text = settings.read_text(encoding="utf-8")
            self.assertIn("; Комментарий должен сохраниться", ini_text)
            self.assertIn("language = en", ini_text)
            self.assertIn("upscaler = off", ini_text)
            # Явный ручной override дописывается, а остальные [untested] не лезут вслепую
            self.assertIn("[untested]", ini_text)
            self.assertIn("reflection_quality = ultra", ini_text)
            self.assertNotIn("hair_gpu_memory_budget", ini_text)

            toml_data = config_io.parse_lmb_toml(toml)
            self.assertEqual(toml_data["graphics"]["upscaler"], "off")
            self.assertEqual(toml_data["graphics"]["reflection_quality"], "ultra")
            self.assertNotIn("raw_block", toml_data)

            # Язык в launcher берётся из settings.ini
            self.assertEqual(launcher._read_lmb_language(fk), "en")


class TestCommunityStats(unittest.TestCase):
    def test_exact_gpu_and_build_matching(self) -> None:
        sample_data = {
            "gpus": ["RTX 4070", "RTX 4070 Ti", "RTX 4070 Laptop", "RTX 5060 Ti 16GB", "RTX 5060 Ti 8GB"],
            "cpus": ["Ryzen 7 5700X", "Core i5-4590"],
            "builds": [
                {
                    "id": "vodka-continued",
                    "name": "vodka-continued",
                    "modes": {
                        "on": [
                            [0, 0, 32, 1, 5, 45.0, 30.0],
                            [0, 0, 32, 1, 5, 46.0, 31.0],
                            [0, 0, 32, 1, 5, 47.0, 32.0],
                            [0, 0, 32, 1, 2, 12.0, 5.0],     # status != 5 (краш/не завершено)
                            [0, 0, 32, 1, 5, 300.0, 290.0],  # выброс FPS
                            [0, 0, 32, 1, 5, 0.5, 0.2],      # выброс FPS
                            [1, 0, 32, 1, 5, 99.0, 80.0],    # RTX 4070 Ti не должна попасть
                            [2, 0, 32, 1, 5, 20.0, 12.0],    # Laptop не должна попасть
                        ]
                    },
                },
                {
                    "id": "vodka-rdna",
                    "name": "vodka-rdna",
                    "modes": {
                        "on": [
                            [0, 0, 32, 1, 5, 10.0, 5.0],
                            [0, 0, 32, 1, 5, 10.0, 5.0],
                            [0, 0, 32, 1, 5, 10.0, 5.0],
                        ]
                    },
                },
            ],
        }
        sys_info = _make_nvidia_sys()
        res = community_stats.get_gpu_build_medians("vc_112", sys_info, data=sample_data, allow_network=False)
        self.assertIsNotNone(res)
        med_fps, med_low, count = res
        self.assertEqual(count, 3)
        self.assertEqual(med_fps, 46.0)
        self.assertEqual(med_low, 31.0)

        # Проверка разграничения по VRAM (8GB vs 16GB)
        ids_16 = community_stats._match_gpu_indices(sample_data["gpus"], "NVIDIA GeForce RTX 5060 Ti", 16.0)
        self.assertEqual(ids_16, {3})
        ids_8 = community_stats._match_gpu_indices(sample_data["gpus"], "NVIDIA GeForce RTX 5060 Ti", 8.0)
        self.assertEqual(ids_8, {4})

    def test_five_level_cascade_and_clamp(self) -> None:
        # Уровень 1: exact_gpu_cpu (n >= 5)
        data_l1 = {
            "gpus": ["RTX 4070"],
            "cpus": ["Ryzen 7 5700X", "Core i5-4590"],
            "builds": [
                {
                    "id": "vodka-continued",
                    "modes": {
                        "on": [[0, 0, 32, 1, 5, 48.0, 34.0]] * 6,
                    },
                }
            ],
        }
        sys_info = detect_system.SystemInfo(
            gpu_name="NVIDIA GeForce RTX 4070",
            gpu_vendor="nvidia",
            vram_gb=12.0,
            cpu_name="AMD Ryzen 7 5700X",
            ram_gb=32.0,
        )
        cal_l1 = community_stats.get_community_calibration("vc_112", sys_info, data=data_l1, allow_network=False)
        self.assertEqual(cal_l1.match_level, "exact_gpu_cpu")
        self.assertLessEqual(abs(cal_l1.step_delta), 1)

        # Уровень 3: tier_neighbors строго того же вендора (AMD RX 7800 XT не должна матчиться с NVIDIA RTX 4070)
        data_l3 = {
            "gpus": ["RX 7800 XT", "RTX 3080 12GB"],
            "cpus": ["Ryzen 7 5700X"],
            "builds": [
                {
                    "id": "vodka-continued",
                    "modes": {
                        "on": (
                            [[0, 0, 32, 1, 5, 10.0, 5.0]] * 10
                            + [[1, 0, 32, 1, 5, 36.0, 25.0]] * 6
                        ),
                    },
                }
            ],
        }
        cal_l3 = community_stats.get_community_calibration("vc_112", sys_info, data=data_l3, allow_network=False)
        self.assertEqual(cal_l3.match_level, "tier_neighbors")
        self.assertEqual(cal_l3.median_fps, 36.0)

        # Уровень 4: related_fork (vc_112 -> vodka)
        data_l4 = {
            "gpus": ["RTX 4070"],
            "cpus": ["Ryzen 7 5700X"],
            "builds": [
                {
                    "id": "vodka-0.9.2",
                    "modes": {
                        "on": [[0, 0, 32, 1, 5, 18.0, 12.0]] * 10,
                    },
                }
            ],
        }
        cal_l4 = community_stats.get_community_calibration("vc_112", sys_info, data=data_l4, allow_network=False)
        self.assertEqual(cal_l4.match_level, "related_fork")
        self.assertLessEqual(cal_l4.step_delta, 0)
        self.assertGreaterEqual(cal_l4.step_delta, -2)

        # Уровень 5: none при пустых данных
        cal_l5 = community_stats.get_community_calibration("lmb_091", sys_info, data=data_l4, allow_network=False)
        self.assertEqual(cal_l5.match_level, "none")
        self.assertEqual(cal_l5.step_delta, 0)


class TestDetectFork(unittest.TestCase):
    def test_save_remove_and_expand(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "vodka.exe").write_text("", encoding="utf-8")
            (root / "vodka-continued.exe").write_text("", encoding="utf-8")
            fake_state = root / "state.json"

            with mock.patch("detect_fork.get_state_file", return_value=fake_state), mock.patch.dict(
                "os.environ", {"APPDATA": str(root)}
            ):
                detect_fork.save_folders([str(root)])
                self.assertEqual(detect_fork.load_saved_folders(), [str(root)])
                detect_fork.remove_saved_folder(root)
                self.assertEqual(detect_fork.load_saved_folders(), [])
                self.assertEqual(detect_fork.load_hidden_folders(), [str(root.resolve())])

                # Даже если автопоиск снова находит эту папку, discover_forks() её скрывает
                with mock.patch("detect_fork._scan_generic_games_dirs", return_value=[root]):
                    self.assertEqual(detect_fork.discover_forks(), [])

                # Сброс скрытых или повторное ручное добавление возвращает папку
                detect_fork.clear_hidden_folders()
                with mock.patch("detect_fork._scan_generic_games_dirs", return_value=[root]):
                    self.assertEqual([f.fork_id for f in detect_fork.discover_forks()], ["vodka_092", "vc_112"])

                detect_fork.remove_saved_folder(root)
                detect_fork.add_saved_folder(root)
                with mock.patch("detect_fork._scan_generic_games_dirs", return_value=[root]):
                    self.assertEqual([f.fork_id for f in detect_fork.discover_forks()], ["vodka_092", "vc_112"])

                expanded = detect_fork.expand_folder_to_forks(root)
                self.assertEqual([f.fork_id for f in expanded], ["vodka_092", "vc_112"])


class TestLauncher(unittest.TestCase):
    def test_build_vodka_command_and_console_clamp(self) -> None:
        core = Path("F:/Games/VODKA/vodka.exe")
        game = Path("F:/Games/VODKA/Game/game_scarlett_master.exe")
        self.assertEqual(
            launcher.build_vodka_command(core, game, "series-s"),
            [str(core), "run", "--execute", "--console", "series-s", str(game)],
        )
        self.assertEqual(
            launcher.build_vodka_command(core, game, "ps5-pro"),
            [str(core), "run", "--execute", "--console", "series-x", str(game)],
        )


class TestAppWorkflows(unittest.TestCase):
    def test_full_ui_flow_isolated(self) -> None:
        import app as app_mod

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            appdata = base / "appdata"
            localappdata = base / "localappdata"
            appdata.mkdir()
            localappdata.mkdir()

            # Фейковая папка с VODKA 0.9.2 + vodka-continued 1.1.2
            vodka_dir = base / "Games" / "VODKA"
            (vodka_dir / "data" / "7952987A").mkdir(parents=True)
            (vodka_dir / "vodka.exe").write_text("", encoding="utf-8")
            (vodka_dir / "vodka-continued.exe").write_text("", encoding="utf-8")
            (vodka_dir / "data" / "7952987A" / "settings.ini").write_text(
                "[picture]\nupscaler = off\nframe_generation = 2x\nframe_rate = 30\n", encoding="utf-8"
            )
            lc_path = appdata / "app.skuza.vodka" / "launcher-config.json"
            lc_path.parent.mkdir(parents=True)
            lc_path.write_text(json.dumps({"launch": {"console": "series-s", "vsync": True}}), encoding="utf-8")

            # Фейковая папка с LMB v0.9.1
            lmb_dir = base / "Games" / "LMB"
            lmb_dir.mkdir(parents=True)
            (lmb_dir / "larp.exe").write_text("", encoding="utf-8")
            (lmb_dir / "lmb.toml").write_text(
                '[meta]\nconsole = "series-s"\n\n[graphics]\nupscaler = "off"\n', encoding="utf-8"
            )
            lmb_ini = localappdata / "larp" / "data" / "7952987A" / "settings.ini"
            lmb_ini.parent.mkdir(parents=True)
            lmb_ini.write_text(
                "[picture]\n; Values: en, ru.\nlanguage = ru\nupscaler = off\n", encoding="utf-8"
            )

            fake_state = base / "state.json"
            fake_cache = base / "cache.json"
            fake_sys = _make_nvidia_sys()

            with (
                mock.patch.dict("os.environ", {"APPDATA": str(appdata), "LOCALAPPDATA": str(localappdata)}),
                mock.patch("detect_fork.get_state_file", return_value=fake_state),
                mock.patch("community_stats.get_cache_file", return_value=fake_cache),
                mock.patch("detect_fork._scan_generic_games_dirs", return_value=[vodka_dir, lmb_dir]),
                mock.patch("app.detect_system", return_value=fake_sys),
                mock.patch("app.NvidiaStyleApp._start_background_stats_refresh", return_value=None),
            ):
                win = app_mod.NvidiaStyleApp()
                win.withdraw()
                try:
                    # 1. Нашли 3 форка (VODKA 0.9.2, vodka-continued 1.1.2, LMB v0.9.1)
                    self.assertEqual([f.fork_id for f in win.forks], ["vodka_092", "vc_112", "lmb_091"])

                    # 2. Проходим по всем шагам ползунка 0..8
                    for step in range(profile_engine.STEP_COUNT):
                        win._on_slider_change(step)
                        self.assertIn("Доступна оптимизация", win.status_text.cget("text"))

                    # 3. Раскрываем дополнительные параметры и проверяем поиск
                    win._toggle_extra()
                    self.assertTrue(win.show_extra)
                    win.search_var.set("тени")
                    win._refresh_card_and_table()
                    win.search_var.set("")
                    win._toggle_extra()

                    # 4. Возвращаемся на рекомендованный шаг, меняем параметр вручную и сохраняем
                    win._on_reset_slider()
                    win._set_override("crowd_density", "25%")
                    win._on_apply()
                    self.assertEqual(win.status_text.cget("text"), "Игра оптимизирована (Пользовательское)")
                    ini_after = (vodka_dir / "data" / "7952987A" / "settings.ini").read_text(encoding="utf-8")
                    self.assertIn("crowd_density = 25%", ini_after)
                    self.assertTrue(config_io.has_backup(win.current_fork))

                    # 5. Переключаемся на LMB, меняем язык на en, применяем и проверяем сохранение
                    win._select_fork(2)
                    self.assertEqual(win.current_fork.fork_id, "lmb_091")
                    win._set_override("language", "en")
                    win._on_apply()
                    self.assertEqual(launcher._read_lmb_language(win.current_fork), "en")
                    self.assertEqual(win.status_text.cget("text"), "Игра оптимизирована (Пользовательское)")

                    # 6. Откат LMB на исходные настройки и очистка бэкапов
                    win._on_restore("original")
                    self.assertEqual(launcher._read_lmb_language(win.current_fork), "ru")
                    win._on_clear_backups()
                    self.assertFalse(config_io.has_backup(win.current_fork))

                    # 7. Удаляем LMB из списка — должен исчезнуть даже после «Обновить список»
                    win._remove_current_fork()
                    self.assertEqual([f.fork_id for f in win.forks], ["vodka_092", "vc_112"])
                    win._refresh_fork_list()
                    self.assertEqual([f.fork_id for f in win.forks], ["vodka_092", "vc_112"])

                    # 8. Возвращаем скрытые папки — LMB снова в списке
                    win._restore_hidden_folders()
                    self.assertEqual([f.fork_id for f in win.forks], ["vodka_092", "vc_112", "lmb_091"])

                    # 9. Вкладка «Система» и подвкладка «О программе» открываются без ошибок
                    win._switch_page("system")
                    self.assertEqual(win.page_title.cget("text"), "Система")
                    win._switch_system_tab("about")
                    self.assertEqual(win.system_tab, "about")
                finally:
                    win.destroy()


if __name__ == "__main__":
    unittest.main()
