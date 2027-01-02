"""Tests for the families with .strata files of their own (Hy4-Flash, Inkling-2-Mini, Strata 0.2.18 and later;
Ling-3.2-Air 0.2.25, Qwen4-35B-A3B 0.2.26). Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.strata import catalog, model_files  # noqa: E402
from strata_webui.strata import model_config as mc  # noqa: E402

ROOTS = (Path("/data"),)


def cfg(**values) -> mc.ModelConfig:
    return mc.from_dict(values, ROOTS)


class Hy41Test(unittest.TestCase):
    """Hy4.1-Flash, the GGUF builds of Strata 0.2.43 and 0.2.45: cards with --gpu, KV formats, a drafter and options of its own."""

    def flags(self, **values) -> list[str]:
        return mc.to_flags(cfg(model="IQ2_CH", family="hy4-flash", **values))

    def test_flags(self) -> None:
        self.assertEqual(self.flags(gpu_roles="0=off,1=main", vision="cpu", parallel=2, context="1m"),
                         ["--model", "IQ2_CH", "--family", "hy4-flash", "--context", "1m", "--kv", "int8", "--vision", "cpu",
                          "--parallel", "2", "--gpu", "1"])
        self.assertNotIn("--gpu", self.flags())                 # Strata's choice of the card
        self.assertNotIn("--kv", self.flags(kv=""))             # Strata's choice: the AMD engine has no int8
        self.assertEqual(self.flags(kv="fp16", mtp="off")[-4:], ["--vision", "off", "--drafting", "off"])
        self.assertEqual(self.flags(drafting="mtp", hy4_resident_experts="on", hy4_expert_vram_gib=12, hy4_draft_tokens=4)[-7:],
                         ["--drafting", "mtp", "--resident-experts", "--expert-vram", "12", "--draft-tokens", "4"])
        self.assertIn("--no-resident-experts", self.flags(hy4_resident_experts="off"))

    def test_two_cards_main_first(self) -> None:
        gpu = lambda roles: self.flags(gpu_roles=roles)[-2:]  # noqa: E731
        self.assertEqual(gpu("0=helper,1=main"), ["--gpu", "1,0"])
        self.assertEqual(gpu("0=main,1=helper,2=off"), ["--gpu", "0,1"])
        self.assertEqual(mc.hy41_setup_flags(cfg(model="IQ2_CH", family="hy4-flash", gpu_roles="0=helper,1=main"))[-2:], ["--gpu", "1"])

    def test_options_of_strata_0_2_45(self) -> None:
        self.assertEqual(self.flags(effort="off", kv_resident="32k")[-4:], ["--kv-resident", "32k", "--effort", "off"])
        q4 = lambda **v: mc.to_flags(cfg(model="Compact", family="qwen4-35b-a3b", vision="on", **v))  # noqa: E731
        # Qwen4: by --set, `strata launch` drops the two named flags there (Strata 0.2.45)
        self.assertEqual(q4(kv_resident="16k", kv_grow="off")[-6:],
                         ["--set", "kv-resident=16384", "--set", "kv-grow=off", "--set", "STRATA_HIP_VMM=0"])
        self.assertEqual(q4(kv_resident="off", kv_grow="on")[-4:], ["--set", "kv-resident=0", "--set", "kv-grow="])
        nemo = lambda **v: mc.to_flags(cfg(model="Ultra", family="nemochonk", **v))  # noqa: E731
        self.assertIn("--no-kv-grow", nemo(kv_grow="off"))
        self.assertIn("--kv-grow", nemo(kv_grow="on"))
        self.assertEqual(q4(vision_tokens=1024)[-2:], ["--vision-tokens", "1024"])
        flash = mc.to_flags(cfg(model="Q2_0", family="qwen", vision="off", vision_tokens=1024))
        self.assertNotIn("--vision-tokens", flash)              # pictures off: nothing to say
        self.assertIn("--kv-resident", mc.to_flags(cfg(model="Ultra", family="nemochonk", kv_resident="off")))
        for wrong in ({"family": "nemochonk", "vision_tokens": 5}, {"family": "qwen", "kv_grow": "on"}, {"family": "hy4-flash", "kv_grow": "on"},
                      {"family": "qwen4-35b-a3b", "kv_resident": "7k"}, {"family": "qwen", "vision_tokens": -1}):
            with self.assertRaises(mc.ConfigError):
                cfg(model="X", **wrong)
        with self.assertRaises(mc.ConfigError):
            cfg(model="SQ-64", family="hy4-flash", effort="off")   # Hy4.0
        plain = mc.dumps(cfg(model="Q2_0", family="qwen"))
        self.assertFalse(any(k in plain for k in ("vision_tokens", "kv_resident", "kv_grow")))

    def test_the_old_builds_keep_their_rules(self) -> None:
        flags = mc.to_flags(cfg(model="SQ-64", family="hy4-flash", gpu_roles="0=main,1=helper"))
        self.assertEqual(flags[-2:], ["--gpu-roles", "0=main,1=helper"])
        self.assertNotIn("--kv", flags)
        for wrong in ({"vision": "gpu"}, {"drafting": "mtp"}, {"hy4_draft_tokens": 3}):
            with self.assertRaises(mc.ConfigError):
                cfg(model="SQ-64", family="hy4-flash", **wrong)

    def test_limits(self) -> None:
        for wrong in ({"parallel": 17}, {"hy4_draft_tokens": 8}, {"kv": "nvfp4"}, {"mtp": "off", "drafting": "mtp"}):
            with self.assertRaises(mc.ConfigError):
                self.flags(**wrong)
        with self.assertRaises(mc.ConfigError):
            cfg(model="Q2_0", family="qwen", hy4_expert_vram_gib=4)

    def test_deleting_a_build_keeps_the_shared_shard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data, own = Path(tmp) / "data", Path(tmp) / "own"
            folder = data / "models" / "hy4-flash"
            folder.mkdir(parents=True)
            pack = data / "packs" / "hy4-flash-iq2_ch"
            pack.mkdir(parents=True)
            (pack / "dense.bin").write_bytes(b"d" * 10)
            name = lambda b, n: folder / f"Hy4.1-flash-{b}-0000{n}-of-00002.gguf"  # noqa: E731
            name("IQ2_CH", 1).write_bytes(b"1")
            name("IQ2_CH", 2).write_bytes(b"shared")
            name("IQ2_AH", 2).symlink_to(name("IQ2_CH", 2).name)       # a disk without hard links
            name("Q4_K_M", 2).symlink_to(name("IQ2_CH", 2).name)
            result = model_files.delete(str(name("IQ2_CH", 2)), data, own)
            self.assertEqual(result["freed_bytes"], 0)
            self.assertFalse(name("IQ2_CH", 2).exists())
            self.assertEqual({name(b, 2).read_bytes() for b in ("IQ2_AH", "Q4_K_M")}, {b"shared"})
            # shard 1 takes the data setup prepared from it along
            self.assertEqual(model_files.delete(str(name("IQ2_CH", 1)), data, own)["freed_bytes"], 11)
            self.assertFalse(pack.exists())
            # GSQ-RCO (0.2.45): the model in one file; the Engram table beside it is every build's, without prepared data
            for gsq in ("hy4-flash-gsq-rco-iq2_s", "hy4-flash-gsq-rco-q3_k_s"):
                (data / "packs" / gsq).mkdir()
            for file in ("Hy4.1-flash-GSQ-RCO-IQ2_S.gguf", "Hy4.1-flash-Engram-BF16.gguf"):
                (folder / file).write_bytes(b"1")
            packs = {e["name"].partition("/")[2]: e.get("pack") for e in model_files.listing(data, own)["strata"]}
            self.assertEqual(packs["Hy4.1-flash-GSQ-RCO-IQ2_S.gguf"], str(data / "packs" / "hy4-flash-gsq-rco-iq2_s"))
            self.assertIsNone(packs["Hy4.1-flash-Engram-BF16.gguf"])
            model_files.delete(str(folder / "Hy4.1-flash-GSQ-RCO-IQ2_S.gguf"), data, own)
            self.assertEqual([p.name for p in (data / "packs").iterdir()], ["hy4-flash-gsq-rco-q3_k_s"])


class NativeFlagsTest(unittest.TestCase):
    def test_no_flash_next_settings(self) -> None:
        # The form sends what it always sends; these engines refuse flags they do not know, so they are left out.
        flags = mc.to_flags(cfg(model="SQ-64", family="hy4-flash", context="128k", kv="q4_0", vision="on", mtp="off",
                                gpu_roles="0=main,1=off", ram_mode="budget", ram_budget_gib=20, vram_reserve_mib=512,
                                vram_reserve_later_mib=0))
        self.assertEqual(flags, ["--model", "SQ-64", "--family", "hy4-flash", "--context", "128k", "--vision", "on",
                                 "--drafting", "off", "--gpu-roles", "0=main,1=off"])

    def test_kv_formats_of_their_own(self) -> None:
        # Inkling-2-Mini and Qwen3.6 take their own --kv values (Strata 0.2.21); "" and an old Flash-Next value mean
        # Strata's default and pass nothing.
        ink = lambda kv: mc.to_flags(cfg(model="SQ-20", family="inkling-2-mini", kv=kv))  # noqa: E731
        for kv in ("fp16", "fp8", "k8v8", "k8v4"):
            self.assertEqual(ink(kv)[ink(kv).index("--kv") + 1], kv)
        for kv in ("", "int8"):
            self.assertNotIn("--kv", ink(kv))
        q36 = lambda kv: mc.to_flags(cfg(model="UD-Q4_K_XL", family="qwen36", kv=kv))  # noqa: E731
        self.assertIn("fp8", q36("fp8"))
        self.assertNotIn("--kv", q36(""))
        self.assertNotIn("--kv", q36("int8"))
        # Ornith-1.5-35B-A3B (Strata 0.2.23): the same engine path and widths as Qwen3.6
        orn = lambda kv: mc.to_flags(cfg(model="Q4_K_M", family="ornith", kv=kv))  # noqa: E731
        self.assertEqual(orn("fp16")[orn("fp16").index("--kv") + 1], "fp16")
        self.assertNotIn("--kv", orn(""))
        self.assertNotIn("--kv", orn("int8"))
        for family, kv in (("qwen36", "k8v4x"), ("qwen36", "fp4"), ("qwen", "fp8"), ("qwen", "")):
            with self.assertRaises(mc.ConfigError, msg=(family, kv)):
                cfg(model="Q2_0", family=family, kv=kv)

    def test_drafter_default_is_stratas(self) -> None:
        flags = mc.to_flags(cfg(model="SQ-20", family="inkling-2-mini", mtp=""))
        self.assertNotIn("--drafting", flags)
        self.assertNotIn("--mtp", flags)

    def test_pictures_only_on_or_off(self) -> None:
        for mode in ("gpu", "cpu"):
            with self.assertRaises(mc.ConfigError):
                cfg(model="SQ-20", family="inkling-2-mini", vision=mode)
        cfg(model="SQ-20", family="inkling-2-mini", vision="on")

    def test_parallel_limits(self) -> None:
        self.assertIn("64", mc.to_flags(cfg(model="SQ-20", family="inkling-2-mini", parallel=64)))
        with self.assertRaises(mc.ConfigError):
            cfg(model="SQ-20", family="inkling-2-mini", parallel=65)
        with self.assertRaises(mc.ConfigError):
            cfg(model="Q2_0", family="qwen", parallel=9)  # Flash-Next keeps its limit of 8
        # Qwen4-35B-A3B: up to 8 on the main engine (qwen4_family.MAIN_PARALLEL_MAX; Strata 0.2.34 dropped strata-q4-lite)
        self.assertIn("8", mc.to_flags(cfg(model="Compact", family="qwen4-35b-a3b", parallel=8)))
        with self.assertRaises(mc.ConfigError):
            cfg(model="Compact", family="qwen4-35b-a3b", parallel=9)

    def test_flash_next_unchanged(self) -> None:
        flags = mc.to_flags(cfg(model="Q2_0", family="qwen", mtp="off", vram_reserve_mib=512))
        self.assertIn("--kv", flags)
        self.assertIn("--mtp", flags)
        self.assertNotIn("--drafting", flags)
        self.assertIn("vram-reserve-mib=512", flags)


class SidecarFamiliesTest(unittest.TestCase):
    """Ling-3.2-Air and Qwen4-35B-A3B (Strata 0.2.25, 0.2.26): an MTP sidecar switched with --mtp, options of their own."""

    def test_mtp_is_the_sidecar(self) -> None:
        for family, model in (("ling-3.2-air", "SQ-96"), ("qwen4-35b-a3b", "Compact")):
            for mtp in ("auto", "on", "off"):
                flags = mc.to_flags(cfg(model=model, family=family, mtp=mtp))
                self.assertEqual(flags[flags.index("--mtp") + 1], mtp)
                self.assertNotIn("--drafting", flags)
            self.assertNotIn("--mtp", mc.to_flags(cfg(model=model, family=family)))
        with self.assertRaises(mc.ConfigError):
            cfg(model="SQ-20", family="inkling-2-mini", mtp="auto")   # auto only where Strata takes it
        with self.assertRaises(mc.ConfigError):
            cfg(model="Q2_0", family="qwen", mtp="auto")

    def test_no_flash_next_settings(self) -> None:
        flags = mc.to_flags(cfg(model="SQ-96", family="ling-3.2-air", kv="int8", ram_mode="budget", ram_budget_gib=20,
                                vram_reserve_mib=512))
        self.assertNotIn("--kv", flags)
        self.assertFalse(any(f.startswith(("vram-reserve", "resident")) for f in flags))

    def test_kv_formats(self) -> None:
        q4 = lambda kv: mc.to_flags(cfg(model="Compact", family="qwen4-35b-a3b", kv=kv))  # noqa: E731
        for kv in ("int8", "fp16", "k8v4", "q4_0", "fp8"):
            self.assertEqual(q4(kv)[q4(kv).index("--kv") + 1], kv)
        self.assertNotIn("--kv", q4(""))
        with self.assertRaises(mc.ConfigError):
            cfg(model="Compact", family="qwen4-35b-a3b", kv="k8v8")

    def test_ling_options(self) -> None:
        flags = mc.to_flags(cfg(model="SQ-96", family="ling-3.2-air", thinking="on", tier="c", ling_vram_budget_gib=20,
                                ling_ram_budget_gib=40, turbo_ssd="on", expert_skip="medium", cpu_coexec=8))
        self.assertEqual(flags[flags.index("--context") + 2:],
                         ["--vision", "off", "--thinking", "on", "--tier", "C", "--vram-budget-gib", "20", "--ram-budget-gib", "40",
                          "--turbo-ssd", "--expert-skip", "medium", "--cpu-coexec", "8"])
        with self.assertRaises(mc.ConfigError):
            cfg(model="SQ-96", family="ling-3.2-air", parallel=2)
        with self.assertRaises(mc.ConfigError):
            cfg(model="SQ-96", family="ling-3.2-air", tier="D")

    def test_qwen4_options(self) -> None:
        flags = mc.to_flags(cfg(model="Compact", family="qwen4-35b-a3b", effort="low", ple="q8", loop="on"))
        self.assertEqual(flags[-6:], ["--effort", "low", "--ple", "q8", "--loop", "on"])
        self.assertNotIn("--effort", mc.to_flags(cfg(model="Compact", family="qwen4-35b-a3b")))
        # Strata 0.2.29: DFlash2 instead of the MTP file; empty leaves Strata's default (the MTP file)
        flags = mc.to_flags(cfg(model="GSQ-RCO-IQ2_S", family="qwen4-35b-a3b", drafting="dflash2"))
        self.assertEqual(flags[flags.index("--drafting"):][:2], ["--drafting", "dflash2"])
        self.assertNotIn("--drafting", mc.to_flags(cfg(model="Compact", family="qwen4-35b-a3b")))
        with self.assertRaises(mc.ConfigError):
            cfg(model="Compact", family="qwen4-35b-a3b", drafting="mtp")
        with self.assertRaises(mc.ConfigError):
            cfg(model="SQ-20", family="inkling-2-mini", drafting="dflash2")
        # Strata 0.2.32: the K-quant builds and GSQ-RCO-IQ3_S take default or bf16
        flags = mc.to_flags(cfg(model="GSQ-RCO-Q4_K_S", family="qwen4-35b-a3b", ple="bf16"))
        self.assertEqual(flags[flags.index("--ple"):][:2], ["--ple", "bf16"])
        with self.assertRaises(mc.ConfigError):
            cfg(model="GSQ-RCO-Q4_K_S", family="qwen4-35b-a3b", ple="fp32")

    def test_coder_drafter(self) -> None:
        # Strata 0.2.32: the Coder takes --drafting mtp|dflash2 (Auto, Strata's choice, is DFlash2 on RTX 4090 and RTX 50)
        flags = mc.to_flags(cfg(model="IQ1_M", family="coder", drafting="dflash2"))
        self.assertEqual(flags[flags.index("--drafting"):][:2], ["--drafting", "dflash2"])
        self.assertIn("mtp", mc.to_flags(cfg(model="IQ1_M", family="coder", drafting="mtp")))
        self.assertNotIn("--drafting", mc.to_flags(cfg(model="IQ1_M", family="coder")))
        self.assertIn('drafting = "mtp"', mc.dumps(cfg(model="IQ1_M", family="coder", drafting="mtp")))
        self.assertNotIn("drafting", mc.dumps(cfg(model="IQ1_M", family="coder")))
        with self.assertRaises(mc.ConfigError):
            cfg(model="IQ1_M", family="coder", drafting="dflash2", mtp="off")   # no drafter with the draft layer off
        with self.assertRaises(mc.ConfigError):
            cfg(model="IQ1_M", family="coder", drafting="auto")
        with self.assertRaises(mc.ConfigError):
            cfg(model="Q2_0", family="qwen", drafting="dflash2")                 # not offered for the other editions

    def test_options_of_another_family_refused(self) -> None:
        for values in ({"thinking": "on"}, {"cpu_coexec": 2}, {"effort": "high"}):
            with self.assertRaises(mc.ConfigError, msg=values):
                cfg(model="SQ-20", family="inkling-2-mini", **values)
        with self.assertRaises(mc.ConfigError):
            cfg(model="Compact", family="qwen4-35b-a3b", tier="A")

    def test_empty_options_not_written(self) -> None:
        text = mc.dumps(cfg(model="Q2_0", family="qwen"))
        for name in ("thinking", "effort", "cpu_coexec", "ling_ram_budget_gib"):
            self.assertNotIn(name, text)
        text = mc.dumps(cfg(model="Compact", family="qwen4-35b-a3b", effort="xhigh"))
        self.assertIn('effort = "xhigh"', text)


class NemoChonkTest(unittest.TestCase):
    """Mistral 5 NemoChonk-Nano-95B-A7B (Strata 0.2.35): its own engine and .strata files, the DMTP5 drafter switched
    with --mtp on|off, --effort shared with Qwen4, up to 4 requests on one card since Strata 0.2.48, no tier; KV formats of its own since Strata 0.2.47."""

    def test_flags(self) -> None:
        flags = mc.to_flags(cfg(model="Compact", family="nemochonk", context="128k", kv="int8", vision="on", mtp="on",
                                effort="xhigh", gpu_roles="0=main,1=helper", ram_mode="budget", ram_budget_gib=20,
                                vram_reserve_mib=512))
        self.assertEqual(flags, ["--model", "Compact", "--family", "nemochonk", "--context", "128k", "--kv", "auto", "--vision", "on",
                                 "--mtp", "on", "--parallel", "1", "--gpu-roles", "0=main,1=helper",
                                 "--set", "vram-reserve-mib=512", "--effort", "xhigh"])
        # "GPU memory for other apps": the first card's reserve, for every card it uses; no RAM mode, no later-card reserve
        flags = mc.to_flags(cfg(model="Ultra", family="nemochonk", mtp="off"))
        self.assertEqual(flags[flags.index("--mtp") + 1], "off")
        self.assertNotIn("--drafting", flags)
        plain = mc.to_flags(cfg(model="Ultra", family="nemochonk"))
        for flag in ("--mtp", "--effort", "--drafting"):
            self.assertNotIn(flag, plain)
        # Strata's choice is said by its name: setup writes both into the run config, and a launch without them keeps the last ones
        self.assertEqual((plain[plain.index("--kv") + 1], plain[plain.index("--parallel") + 1]), ("auto", "1"))

    def test_several_requests(self) -> None:
        from strata_webui.web import api
        nemo = lambda **v: cfg(model="Compact", family="nemochonk", **{"parallel": 3, **v})  # noqa: E731
        for flags in (mc.to_flags(nemo()), mc.setup_flags(nemo())):
            self.assertEqual(flags[flags.index("--parallel") + 1], "3")
        self.assertNotIn("--parallel", mc.setup_flags(nemo(parallel=0)))
        # no drafter then, and "on" would make Strata run setup again at every load
        for flags in (mc.to_flags(nemo(mtp="on")), mc.setup_flags(nemo(mtp="on"))):
            self.assertNotIn("--mtp", flags)
        self.assertIn("--mtp", mc.to_flags(nemo(mtp="off")))
        self.assertFalse(api.nemochonk_drafts({"dmtp5_default": True, "installed": False}, nemo()))
        nemo(gpu_roles="0=main,1=off", kv_grow="on", kv_resident="off")
        # Strata's check counts every card and not the roles: the card by number, for several requests only
        flags = mc.to_flags(nemo(gpu_roles="0=off,1=main"))
        self.assertEqual(flags[flags.index("--gpu") + 1], "1")
        self.assertNotIn("--gpu-roles", flags)
        for flags in (mc.to_flags(nemo(parallel=1, gpu_roles="0=main,1=off")), mc.to_flags(nemo(parallel=0, gpu_roles="0=main,1=helper"))):
            self.assertIn("--gpu-roles", flags)
            self.assertNotIn("--gpu", flags)
        self.assertNotIn("--gpu", mc.to_flags(nemo()))   # Strata's choice stays Strata's
        for wrong in ({"gpu_roles": "0=main,1=helper"}, {"kv_grow": "off"}, {"kv_resident": "16k"}, {"parallel": 5}):
            with self.assertRaises(mc.ConfigError):
                nemo(**wrong)

    def test_values(self) -> None:
        with self.assertRaises(mc.ConfigError):
            cfg(model="Ultra", family="nemochonk", mtp="auto")        # Strata reads only on and off for it
        # the picture reader on the card or the CPU (`--vision gpu|cpu`, Strata: "the person's word wins"); the other
        # native families take on or off only
        for where in ("gpu", "cpu"):
            for model, family in (("Ultra", "nemochonk"), ("SQ-96", "ling-3.2-air")):
                flags = mc.to_flags(cfg(model=model, family=family, vision=where))
                self.assertEqual(flags[flags.index("--vision") + 1], where)
        with self.assertRaises(mc.ConfigError):
            cfg(model="SQ-10", family="inkling-2-mini", vision="gpu")
        with self.assertRaises(mc.ConfigError):
            cfg(model="Ultra", family="nemochonk", tier="A")          # Ling's tier: the .strata builds plan their own
        with self.assertRaises(mc.ConfigError):
            cfg(model="Ultra", family="nemochonk", ple="q8")
        for kv in ("bf16", "q8_0", "q4_0", "fp8"):   # Strata 0.2.47 passes them on for its own builds
            flags = mc.to_flags(cfg(model="Ultra", family="nemochonk", kv=kv))
            self.assertEqual(flags[flags.index("--kv") + 1], kv)
            self.assertEqual("--kv" in mc.setup_flags(cfg(model="Ultra", family="nemochonk", kv=kv)), kv != "fp8")

    def test_effort_shared_with_qwen4(self) -> None:
        self.assertIn('effort = "low"', mc.dumps(cfg(model="Ultra", family="nemochonk", effort="low")))
        cfg(model="Compact", family="qwen4-35b-a3b", effort="low")
        with self.assertRaises(mc.ConfigError) as caught:
            cfg(model="SQ-20", family="inkling-2-mini", effort="low")
        self.assertIn("Qwen4-35B-A3B, NemoChonk-Nano-95B-A7B, Muse-Glimmer 1.5 30B and Hy4.1-Flash", str(caught.exception))

    def test_dmtp5_on_disk(self) -> None:
        from types import SimpleNamespace
        from strata_webui.web import api
        row = {"native": "nemochonk", "folder": "nemochonk", "installed": True,
               "option_files": {"dmtp5": {"name": "NemoChonk-Nano-95B-A7B-DMTP5.strata", "bytes": 1}}}
        with tempfile.TemporaryDirectory() as tmp:
            app = SimpleNamespace(strata_models_dir=Path(tmp))
            (Path(tmp) / "nemochonk").mkdir()
            self.assertIs(api.AppState._with_dmtp5_on_disk(app, row)["dmtp5_on_disk"], False)
            (Path(tmp) / "nemochonk" / "NemoChonk-Nano-95B-A7B-DMTP5.strata").write_bytes(b"x")
            self.assertIs(api.AppState._with_dmtp5_on_disk(app, row)["dmtp5_on_disk"], True)
            other = {"native": "qwen4", "folder": "qwen4-35b-a3b"}
            self.assertEqual(api.AppState._with_dmtp5_on_disk(app, other), other)
            self.assertEqual(api.AppState._with_dmtp5_on_disk(SimpleNamespace(strata_models_dir=None), row), row)

    def test_dmtp5_counts_when_it_drafts(self) -> None:
        from strata_webui.web import api
        base = {"files": [{"name": "NemoChonk-Nano-95B-A7B-Compact.strata", "bytes": 38}, {"name": "NemoChonk-Nano-95B-A7B-Vision.strata", "bytes": 2}],
                "option_files": {"dmtp5": {"name": "NemoChonk-Nano-95B-A7B-DMTP5.strata", "bytes": 1}}}
        def names(extra=None, **v):
            row = {**base, **(extra or {})}
            return [f["name"] for f in api._with_options(row["files"], row, cfg(model="Compact", family="nemochonk", **v))]
        plain = ["NemoChonk-Nano-95B-A7B-Compact.strata", "NemoChonk-Nano-95B-A7B-Vision.strata"]
        drafting = plain + ["NemoChonk-Nano-95B-A7B-DMTP5.strata"]
        # an older Strata (no probe fields): only on
        self.assertEqual(names(), plain)
        self.assertEqual(names(mtp="off"), plain)
        self.assertEqual(names(mtp="on"), drafting)
        # Strata 0.2.36: Strata's choice drafts on the cards where it is the default; off always wins
        self.assertEqual(names({"dmtp5_default": True, "dmtp5_possible": True}), drafting)
        self.assertEqual(names({"dmtp5_default": True, "dmtp5_possible": True}, mtp="off"), plain)
        self.assertEqual(names({"dmtp5_default": False, "dmtp5_possible": True}), plain)
        # a build installed without the file (Strata 0.2.35) starts without it: Strata's choice fetches nothing
        self.assertEqual(names({"dmtp5_default": True, "dmtp5_possible": True, "installed": True}), plain)
        self.assertEqual(names({"dmtp5_default": True, "dmtp5_possible": True, "installed": True}, mtp="on"), drafting)
        # a card that does not draft with it: on is refused and fetches nothing
        self.assertEqual(names({"dmtp5_default": False, "dmtp5_possible": False}, mtp="on"), plain)

    def test_folder_with_tokenizer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data, own = Path(tmp) / "Strata-data", Path(tmp) / "models"
            own.mkdir()
            nc = data / "models" / "nemochonk"
            (nc / "tokenizer").mkdir(parents=True)
            (nc / "tokenizer" / "tekken.json").write_bytes(b"t" * 3)
            (nc / "NemoChonk-Nano-95B-A7B-Compact.strata").write_bytes(b"c" * 38)
            (nc / "NemoChonk-Nano-95B-A7B-Compact.strata.done").write_bytes(b"d")
            entries = {e["name"]: e for e in model_files.listing(data, own)["strata"]}
            self.assertEqual(sorted(entries), ["nemochonk/NemoChonk-Nano-95B-A7B-Compact.strata", "nemochonk/tokenizer"])
            self.assertEqual((entries["nemochonk/tokenizer"]["kind"], entries["nemochonk/tokenizer"]["size_bytes"]), ("folder", 3))


class OptionFilesTest(unittest.TestCase):
    """The download progress counts the files this config's options fetch (web/api.py _with_options)."""

    ROW = {"files": [{"name": "Qwen4-35B-A3B-Compact.strata", "bytes": 11}, {"name": "Qwen4-35B-A3B-PLE-Q8_0.gguf", "bytes": 21},
                     {"name": "Qwen4-35B-A3B-MTP.strata", "bytes": 1}],
           "option_files": {"q4": {"name": "Qwen4-35B-A3B-PLE-Q4.gguf", "bytes": 12},
                            "q8": {"name": "Qwen4-35B-A3B-PLE-Q8_0.gguf", "bytes": 21},
                            "loop": {"name": "Qwen4-35B-A3B-Loop.safetensors", "bytes": 2}}}

    def names(self, **values) -> list[str]:
        from strata_webui.web import api
        config = cfg(model="Compact", family="qwen4-35b-a3b", **values)
        return [f["name"] for f in api._with_options(self.ROW["files"], self.ROW, config)]

    def test_stratas_plan_without_options(self) -> None:
        self.assertEqual(self.names(), [f["name"] for f in self.ROW["files"]])

    def test_ple_loop_and_mtp_off(self) -> None:
        self.assertEqual(self.names(ple="q4", loop="on", mtp="off"),
                         ["Qwen4-35B-A3B-Compact.strata", "Qwen4-35B-A3B-PLE-Q4.gguf", "Qwen4-35B-A3B-Loop.safetensors"])

    def test_gguf_ple_table(self) -> None:
        # Strata 0.2.32: a GGUF build fetches the chosen table in place of its shard 2
        from strata_webui.web import api
        row = {"files": [{"name": "Qwen4-35B-A3B-GSQ-RCO-Q4_K_S-00001-of-00002.gguf", "bytes": 20},
                         {"name": "Qwen4-35B-A3B-UD-Q6_K_XL-00002-of-00002.gguf", "bytes": 21}, {"name": "mmproj-Qwen4-35B-A3B-BF16.gguf", "bytes": 1}],
               "option_files": {"default": {"name": "Qwen4-35B-A3B-UD-Q6_K_XL-00002-of-00002.gguf", "bytes": 21,
                                            "replaces": "Qwen4-35B-A3B-UD-Q6_K_XL-00002-of-00002.gguf"},
                                "bf16": {"name": "Qwen4-35B-A3B-ngram-BF16.gguf", "bytes": 41,
                                         "replaces": "Qwen4-35B-A3B-UD-Q6_K_XL-00002-of-00002.gguf"}}}
        files = lambda **v: api._with_options(row["files"], row, cfg(model="GSQ-RCO-Q4_K_S", family="qwen4-35b-a3b", vision="on", **v))  # noqa: E731
        self.assertEqual(sum(f["bytes"] for f in files()), 42)
        self.assertEqual(sum(f["bytes"] for f in files(ple="default")), 42)
        self.assertEqual([f["name"] for f in files(ple="bf16")],
                         ["Qwen4-35B-A3B-GSQ-RCO-Q4_K_S-00001-of-00002.gguf", "mmproj-Qwen4-35B-A3B-BF16.gguf", "Qwen4-35B-A3B-ngram-BF16.gguf"])

    def test_inkling_drafter_off(self) -> None:
        # `--drafting off`: setup does not fetch dflash2.safetensors, so the count leaves it out
        from strata_webui.web import api
        row = {"files": [{"name": "Inkling-2-Mini-SQ-10.strata", "bytes": 9}, {"name": "dflash2.safetensors", "bytes": 1}]}
        names = lambda **v: [f["name"] for f in api._with_options(row["files"], row, cfg(model="SQ-10", family="inkling-2-mini", **v))]  # noqa: E731
        self.assertEqual(names(), ["Inkling-2-Mini-SQ-10.strata", "dflash2.safetensors"])
        self.assertEqual(names(mtp="off"), ["Inkling-2-Mini-SQ-10.strata"])


class NativeFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.data = root / "Strata-data"
        self.own = root / "models"
        self.own.mkdir()
        hy4 = self.data / "models" / "hy4-flash"
        hy4.mkdir(parents=True)
        (hy4 / "Hy4-Flash-SQ-64.strata").write_bytes(b"a" * 64)
        (hy4 / "Hy4-Flash-SQ-96.strata.part").write_bytes(b"b" * 9)   # an unfinished download of another build
        (hy4 / "Hy4-Flash-Engram-Q8.strata").write_bytes(b"e" * 30)
        (hy4 / "Hy4-Flash-Vision.strata").write_bytes(b"v" * 5)
        (self.data / "models" / "coder-IQ1_M").mkdir()
        (self.data / "models" / "coder-IQ1_M" / "a.gguf").write_bytes(b"x" * 10)
        self.hy4 = hy4

    def test_listed_file_by_file(self) -> None:
        entries = {e["name"]: e for e in model_files.listing(self.data, self.own)["strata"]}
        self.assertEqual(sorted(entries), ["coder-IQ1_M", "hy4-flash/Hy4-Flash-Engram-Q8.strata", "hy4-flash/Hy4-Flash-SQ-64.strata",
                                           "hy4-flash/Hy4-Flash-SQ-96.strata", "hy4-flash/Hy4-Flash-Vision.strata"])
        # the unfinished download is listed under the name of the file it becomes (2026-12-04; before, it was hidden)
        self.assertEqual(entries["hy4-flash/Hy4-Flash-SQ-96.strata"]["kind"], "partial")

    def test_main_engine_folders_one_per_build(self) -> None:
        # Qwen4-35B-A3B on Strata's main engine (0.2.32/0.2.33): main/<build>/ per converted build, deleted on its own
        q4 = self.data / "models" / "qwen4-35b-a3b"
        for build, size in (("compact", 6), ("balanced", 8)):
            (q4 / "main" / build / "pack").mkdir(parents=True)
            (q4 / "main" / build / "Compact.gguf").write_bytes(b"g" * size)
        (q4 / "Qwen4-35B-A3B-Compact.strata").write_bytes(b"c" * 11)
        entries = {e["name"]: e for e in model_files.listing(self.data, self.own)["strata"] if e["name"].startswith("qwen4")}
        self.assertEqual(sorted(entries), ["qwen4-35b-a3b/Qwen4-35B-A3B-Compact.strata", "qwen4-35b-a3b/main/balanced",
                                           "qwen4-35b-a3b/main/compact"])
        self.assertEqual((entries["qwen4-35b-a3b/main/compact"]["kind"], entries["qwen4-35b-a3b/main/compact"]["size_bytes"]), ("folder", 6))
        result = model_files.delete(str(q4 / "main" / "compact"), self.data, self.own)
        self.assertEqual(result["freed_bytes"], 6)
        self.assertTrue((q4 / "main" / "balanced").is_dir())

    def test_one_build_goes_the_shared_file_stays(self) -> None:
        result = model_files.delete(str(self.hy4 / "Hy4-Flash-SQ-64.strata"), self.data, self.own)
        self.assertEqual(result["freed_bytes"], 64)
        self.assertTrue((self.hy4 / "Hy4-Flash-Engram-Q8.strata").is_file())
        self.assertFalse((self.hy4 / "Hy4-Flash-SQ-64.strata").exists())

    def test_download_counts_only_this_build(self) -> None:
        names = ["Hy4-Flash-SQ-96.strata", "Hy4-Flash-Engram-Q8.strata"]
        self.assertEqual(model_files.files_bytes(self.hy4, names), 9 + 30)

    def test_download_in_parts(self) -> None:
        # Ling-3.2-Air (Strata 0.2.25): parts, then joined into <name>.joining; the copy does not count twice
        ling = self.data / "models" / "ling-3.2-air"
        ling.mkdir()
        name = "Ling-3.2-Air-SQ-96.strata"
        (ling / f"{name}.part-01").write_bytes(b"a" * 45)
        (ling / f"{name}.part-01.done").write_bytes(b"d")
        (ling / f"{name}.joining").write_bytes(b"j" * 14)       # part 1 is being copied in
        self.assertEqual(model_files.files_bytes(ling, [name]), 45)
        (ling / f"{name}.joining").write_bytes(b"j" * 45)
        (ling / f"{name}.part-01").unlink()                     # joined and gone; part 2 downloads
        (ling / f"{name}.part-02.part").write_bytes(b"b" * 10)
        (ling / f"{name}.part-02.part.chunks").write_bytes(b"c" * 3)
        self.assertEqual(model_files.files_bytes(ling, [name]), 55)
        (ling / f"{name}.joining").unlink()
        (ling / f"{name}.part-02.part").unlink()
        (ling / name).write_bytes(b"x" * 87)                    # whole
        self.assertEqual(model_files.files_bytes(ling, [name]), 87)

    def test_download_counts_finished_pieces(self) -> None:
        # A file fetched over several connections: the .part has its full length early (at once after a resume);
        # <file>.part.chunks lists the finished pieces (Strata 0.2.29 setup.py _save_pieces)
        ink = self.data / "models" / "inkling-2-mini"
        ink.mkdir()
        part = ink / "dflash2.safetensors.part"
        part.write_bytes(b"p" * 100)
        chunks = ink / "dflash2.safetensors.part.chunks"
        chunks.write_text(json.dumps({"v": 1, "total": 100, "chunk": 30, "done": [[0, 1], [3, 4]]}))
        self.assertEqual(model_files.files_bytes(ink, ["dflash2.safetensors"]), 30 + 10)   # piece 3 is the short last one
        chunks.write_text(json.dumps({"v": 1, "total": 100, "chunk": 30, "done": []}))
        self.assertEqual(model_files.files_bytes(ink, ["dflash2.safetensors"]), 0)
        chunks.write_text(json.dumps({"v": 1, "total": 100, "chunk": 30, "done": [[0, 4]]}))
        part.write_bytes(b"p" * 50)                             # never more than the bytes on disk
        self.assertEqual(model_files.files_bytes(ink, ["dflash2.safetensors"]), 50)
        chunks.write_text(json.dumps({"v": 2, "total": 100, "chunk": 30, "done": [[0, 1]]}))
        self.assertEqual(model_files.files_bytes(ink, ["dflash2.safetensors"]), 50)   # a format this code does not know: the size
        chunks.unlink()
        self.assertEqual(model_files.files_bytes(ink, ["dflash2.safetensors"]), 50)   # one stream, no list: the size

    def test_gguf_build_without_strata_file(self) -> None:
        # Inkling-2-Mini's GGUF builds (Strata 0.2.20) with pictures off leave only .gguf files in models/<family>
        ink = self.data / "models" / "inkling-2-mini"
        ink.mkdir()
        (ink / "Inkling-2-Mini-UD-IQ1_S.gguf").write_bytes(b"i" * 7)
        (ink / "dspark-Inkling-2-Mini-Q8_0.gguf").write_bytes(b"d" * 2)
        names = [e["name"] for e in model_files.listing(self.data, self.own)["strata"]]
        self.assertIn("inkling-2-mini/Inkling-2-Mini-UD-IQ1_S.gguf", names)
        self.assertIn("inkling-2-mini/dspark-Inkling-2-Mini-Q8_0.gguf", names)
        self.assertNotIn("inkling-2-mini", names)


class GlimmerTest(unittest.TestCase):
    """Meta Muse-Glimmer 1.5 30B (Strata 0.2.38): a dense model on its own engine, up to two cards. The number of cards,
    the KV format and the number of requests are always said, because Strata keeps the last ones otherwise."""

    @staticmethod
    def flag(flags, name):
        return flags[flags.index(name) + 1] if name in flags else None

    def test_flags(self) -> None:
        flags = mc.to_flags(cfg(model="GSQ-RCO-IQ3_S", family="glimmer", context="128k", kv="int8", vision="cpu", mtp="on",
                                effort="medium", gpu_roles="0=main,1=off", ram_mode="budget", ram_budget_gib=20,
                                vram_reserve_mib=512))
        self.assertEqual(flags, ["--model", "GSQ-RCO-IQ3_S", "--family", "glimmer", "--context", "128k", "--kv", "auto",
                                 "--vision", "cpu", "--mtp", "on", "--parallel", "1", "--gpu-roles", "0=main,1=off",
                                 "--set", "vram-reserve-mib=512", "--set", "gpus=1", "--effort", "medium"])
        plain = mc.to_flags(cfg(model="Q8_0", family="glimmer", kv="q5_0", parallel=8))
        self.assertEqual((self.flag(plain, "--kv"), self.flag(plain, "--parallel")), ("q5_0", "8"))
        for name in ("--mtp", "--effort", "--drafting", "--set"):
            self.assertNotIn(name, plain)

    def test_cards(self) -> None:
        def gpus(roles, backend="cuda"):
            return self.flag(mc.to_flags(cfg(model="Q8_0", family="glimmer", gpu_roles=roles), backend), "--set")
        self.assertEqual(gpus("0=main,1=helper"), "gpus=2")
        self.assertEqual(gpus("0=off,1=main"), "gpus=1")
        self.assertEqual(gpus("0=main,1=helper,2=helper"), "gpus=3")          # up to 8 on NVIDIA since Strata 0.2.49
        self.assertEqual(gpus("0=main,1=helper,2=helper", "hip"), "gpus=2")   # the AMD engine takes two at most
        self.assertIsNone(gpus(""))                                    # Strata chooses the cards
        two = cfg(model="Q8_0", family="glimmer", gpu_roles="0=main,1=helper", parallel=2)
        self.assertEqual(self.flag(mc.to_flags(two), "--parallel"), "2")
        with self.assertRaises(mc.ConfigError) as caught:
            mc.to_flags(two, "hip")
        self.assertTrue(str(caught.exception).startswith("parallel"))  # the form marks the field by this word
        cfg(model="Q8_0", family="glimmer", gpu_roles="0=main,1=off", parallel=64)
        with self.assertRaises(mc.ConfigError):
            cfg(model="Q8_0", family="glimmer", parallel=65)

    def test_vram_reserve(self) -> None:   # Strata 0.2.49, NVIDIA only
        c = cfg(model="Q8_0", family="glimmer", vram_reserve_mib=1024)
        self.assertEqual(self.flag(mc.to_flags(c), "--set"), "vram-reserve-mib=1024")
        self.assertNotIn("--set", mc.to_flags(c, "hip"))

    def test_tensor_parallelism(self) -> None:   # Strata 0.2.49
        q4 = {"model": "Compact", "family": "qwen4-35b-a3b"}
        for values in (q4, {"model": "Ultra", "family": "nemochonk"}, {"model": "Q8_0", "family": "glimmer"}):
            on = cfg(**values, tp="on", gpu_roles="0=main,1=helper")
            self.assertEqual((self.flag(mc.to_flags(on), "--tp"), self.flag(mc.to_flags(on), "--parallel")), ("on", "1"))
            self.assertNotIn("--tp", mc.to_flags(on, "hip"))
            self.assertNotIn("--tp", mc.to_flags(cfg(**values)))
            for bad, word in (({"parallel": 2}, "parallel"), ({"gpu_roles": "0=main,1=off"}, "tp "), ({"gpu_roles": "0=main,1=helper,2=helper"}, "tp ")):
                with self.assertRaises(mc.ConfigError) as caught:
                    cfg(**{**values, "tp": "on", **bad})
                self.assertTrue(str(caught.exception).startswith(word), caught.exception)
            self.assertEqual(self.flag(mc.to_flags(cfg(**values, tp="off", gpu_roles="0=main,1=off")), "--tp"), "off")
        self.assertNotIn("--parallel", mc.to_flags(cfg(**q4, tp="off")))
        with self.assertRaises(mc.ConfigError):
            cfg(**q4, tp="on", loop="on")
        with self.assertRaises(mc.ConfigError):
            cfg(model="SQ-10", family="inkling-2-mini", tp="on")
        self.assertEqual(cfg(**q4, extra_set=["tp=2"]).extra_set, ["tp=2"])   # a line from before the field keeps working

    def test_nemochonk_ram_budget(self) -> None:   # Strata 0.2.49
        flags = mc.to_flags(cfg(model="Ultra", family="nemochonk", nemochonk_ram_budget_gib=20))
        self.assertEqual(self.flag(flags, "--ram-budget-gib"), "20")
        self.assertNotIn("--ram-budget-gib", mc.to_flags(cfg(model="Ultra", family="nemochonk")))
        with self.assertRaises(mc.ConfigError):
            cfg(model="Q8_0", family="glimmer", nemochonk_ram_budget_gib=20)

    def test_values(self) -> None:
        with self.assertRaises(mc.ConfigError):
            cfg(model="Q8_0", family="glimmer", extra_set=["gpus=2"])
        self.assertEqual(cfg(model="SQ-10", family="inkling-2-mini", extra_set=["gpus=2"]).extra_set, ["gpus=2"])
        with self.assertRaises(mc.ConfigError):
            cfg(model="Q8_0", family="glimmer", effort="off")          # Strata would read it as low
        with self.assertRaises(mc.ConfigError):
            cfg(model="Compact", family="qwen4-35b-a3b", effort="medium")
        with self.assertRaises(mc.ConfigError):
            cfg(model="Q8_0", family="glimmer", mtp="auto")
        with self.assertRaises(mc.ConfigError):
            cfg(model="Q8_0", family="glimmer", kv="fp8")

    def test_download(self) -> None:
        from strata_webui.web import api
        row = {"files": [{"name": "Muse-Glimmer-1.5-30B-Q8_0.gguf", "bytes": 29}], "native_fit": {"dflash": True},
               "option_files": {"dflash": {"name": "dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf", "bytes": 2}}}
        def count(extra=None, **v):
            r = {**row, **(extra or {})}
            return sum(f["bytes"] for f in api._with_options(r["files"], r, cfg(model="Q8_0", family="glimmer", **v)))
        self.assertEqual((count(), count(mtp="on"), count(mtp="off")), (31, 31, 29))
        self.assertEqual(count({"native_fit": {"dflash": False}}), 29)
        self.assertEqual(count({"installed": True}), 29)               # it keeps what it was set up with
        self.assertEqual(count({"installed": True}, mtp="on"), 31)
        # deleted on the Models page, Strata still lists it as installed: setup runs again and fetches the drafter too
        from types import SimpleNamespace
        listed = {**row, "family": "glimmer", "model": "Q8_0", "folder": "glimmer", "installed": True,
                  "files": row["files"] + [{"name": "mmproj-Muse-Glimmer-1.5-30B-Q8_0.gguf", "bytes": 3}]}
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "glimmer").mkdir()
            app = SimpleNamespace(strata_models_dir=Path(tmp), _catalog_cache=SimpleNamespace(get=lambda: {"rows": [listed]}))
            gone = lambda **v: api.AppState._runs_setup_again(app, cfg(model="Q8_0", family="glimmer", **v))
            self.assertTrue(gone())
            (Path(tmp) / "glimmer" / "Muse-Glimmer-1.5-30B-Q8_0.gguf").write_bytes(b"x")
            self.assertFalse(gone())                                   # pictures off: the reader is not needed
            self.assertTrue(gone(vision="on"))
            (Path(tmp) / "glimmer" / "mmproj-Muse-Glimmer-1.5-30B-Q8_0.gguf").write_bytes(b"x")
            self.assertFalse(gone(vision="on"))
            part = Path(tmp) / "glimmer" / "dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf.part"
            part.write_bytes(b"x")
            self.assertTrue(gone(vision="on"))                         # cancelled while the drafter was loading
            part.unlink()
            (Path(tmp) / "glimmer" / "Muse-Glimmer-1.5-30B-Q8_0.gguf").unlink()
            listed["installed"] = False
            self.assertFalse(gone())                                   # a first install counts the drafter anyway
        self.assertTrue(api.is_picture_file("mmproj-Muse-Glimmer-1.5-30B-Q8_0.gguf"))
        self.assertTrue(api.is_picture_file("Inkling-2-Mini-Vision-v2.strata"))
        self.assertFalse(api.is_picture_file("Muse-Glimmer-1.5-30B-Q8_0.gguf"))


class DeepSeekTest(unittest.TestCase):
    """DeepSeek-V4.1-Flash-1214 (Strata 0.2.41): `strata launch` knows the family only in part, so the cards and the
    one request at a time are said (IMPLEMENTATION.md, section 6)."""

    def test_flags(self) -> None:
        flags = mc.to_flags(cfg(model="GSQ-RCO-IQ1_S", family="deepseek41", context="32k", kv="int8", vision="on", mtp="off",
                                gpu_roles="0=helper,1=main,2=off", ram_mode="budget", ram_budget_gib=20, vram_reserve_mib=512))
        self.assertEqual(flags, ["--model", "GSQ-RCO-IQ1_S", "--family", "deepseek41", "--context", "32k", "--vision", "on",
                                 "--drafting", "off", "--parallel", "1", "--gpu-roles", "0=helper,1=main,2=off",
                                 "--set", "gpus=0,1"])
        plain = mc.to_flags(cfg(model="GSQ-RCO-IQ1_S", family="deepseek41"))
        self.assertNotIn("--set", plain)
        for asked in (0, 1):  # 0 must not leave the number to Strata: it would take 3 on a 24 GB card
            one = mc.to_flags(cfg(model="GSQ-RCO-IQ1_S", family="deepseek41", parallel=asked))
            self.assertEqual([one[i + 1] for i, f in enumerate(one) if f == "--parallel"], ["1"])
        self.assertNotIn("--drafting", plain)

    def test_values(self) -> None:
        for bad in ({"effort": "high"}, {"parallel": 2}, {"vision": "gpu"}, {"kv": "q8_0"}, {"extra_set": ["gpus=0"]}):
            with self.assertRaises(mc.ConfigError, msg=str(bad)):
                cfg(model="GSQ-RCO-IQ1_S", family="deepseek41", **bad)


# A stand-in for Strata's Terminal: just the parts the catalog probe reads, shaped like Strata 0.2.19
# (strata_cli/launch/catalog.py, tools/strata_mcp.py model_table and own_families, strata_control/hy4_family.py).
FAKE_CATALOG = """
class _Strata:
    def own_families(self):
        return {"qwen36": {"own_path": True}, "hy4-flash": {"own_path": True, "hy4": True},
                "inkling-2-mini": {"own_path": True, "inkling": True}, "ling-3.2-air": {"own_path": True, "ling32": True},
                "qwen4-35b-a3b": {"own_path": True, "qwen4": True}, "nemochonk": {"own_path": True, "nemochonk": True},
                "glimmer": {"own_path": True, "glimmer": True}, "deepseek41": {"own_path": True, "dsv41": True}}
    def engine_gpus(self, hw):
        return [{"vram_gb": 16.0}, {"vram_gb": 24.0}]
    def nemochonk_fit_row(self, build, ram, usable, ram_available_gib=None):
        tier = "A" if build == "Ultra" else "B"
        return {"tier": tier, "cards": len(usable), "vision_ram_gib": 1.5, "asked": [build, ram, usable, ram_available_gib],
                "placement": {"vram_gb": 23.6, "ram_gb": 18.1, "ssd_gb": 0.0}, "mode": "ram_vram_zero_ssd"}
    def dsv41_fit_row(self, build, ram, usable):
        return {"mode": "ssd_spill", "asked": [build, ram, usable]}
    def model_table(self, hw):
        return [
            {"family": "qwen", "title": "Qwen3.8-Flash-Next", "sizes": [{"model": "Q2_0", "download_gb": 70.0}]},
            {"family": "qwen36", "title": "Qwen3.6-35B-A3B", "sizes": [{"model": "UD-Q4_K_XL", "context_fit": {"fixed_gb": 2.0}}]},
            {"family": "hy4-flash", "title": "Tencent Hy4-Flash", "sizes": [{"model": "SQ-64", "download_gb": 130.5,
                "hy4": {"placement": {"vram_gb": 15.0, "ram_gb": 40.0, "ssd_gb": 1.2}, "mode": "near_resident_ssd", "context": 131072}},
                {"model": "IQ2_CH", "download_gb": 165.0}]},
            {"family": "ling-3.2-air", "title": "inclusionAI Ling-3.2-Air", "sizes": [{"model": "SQ-96",
                "ling32": {"placement": {"vram_gb": 20.0, "ram_gb": 60.0, "ssd_gb": 6.0}, "mode": "cross_tier_ssd"}}]},
            {"family": "qwen4-35b-a3b", "title": "Qwen Qwen4-35B-A3B", "sizes": [{"model": "Compact", "installed": True, "update_available": True,
                "qwen4": {"placement": {"vram_gb": 14.1, "ram_gb": 12.0}, "mode": "hybrid", "download_gb": 34.5, "backend": "cuda",
                          "update_hint": "v3 may run slower on this PC.",
                          "dflash2_ready": True, "dflash2_hint": "DFlash2 is usually slower than MTP on this card.",
                          "files": ["Qwen4-35B-A3B-Compact.strata", "Qwen4-35B-A3B-PLE-Q8_0.gguf", "Qwen4-35B-A3B-Vision.strata",
                                    "Qwen4-35B-A3B-MTP.strata"]}},
                {"model": "UD-IQ3_XXS", "download_gb": 30.6}, {"model": "UD-Q4_K_XL"}, {"model": "GSQ-RCO-IQ2_S"},
                {"model": "UkisAI-GSQ-RCO-IQ2_S", "qwen4": {"backend": "hip", "dflash2_ready": False,
                                                          "dflash2_note": "DFlash2 isn't on this AMD card yet."}},
                {"model": "Balanced", "installed": True}, {"model": "GSQ-RCO-Q4_K_S"}]},
            {"family": "nemochonk", "title": "Mistral 5 Nano NemoChonk-Nano-95B-A7B", "sizes": [{"model": "Ultra", "nemochonk": {"tier": "B", "cards": 2}}, {"model": "CHiPS-Compact"},
                {"model": "GSQ-RCO-IQ3_S", "nemochonk": {"tier": "A", "cards": 2, "placement": {"vram_gb": 37.5, "ram_gb": 3.1, "ssd_gb": 0.0}}},
                {"model": "Compact", "nemochonk": {"placement": {"vram_gb": 22.5, "ram_gb": 14.0, "ssd_gb": 0.0}, "mode": "ram_vram_zero_ssd"}}]},
            {"family": "glimmer", "title": "Meta Muse-Glimmer 1.5 30B", "sizes": [
                {"model": "Q8_0", "glimmer": {"cards": 2, "backend": "cuda", "mode": "resident", "dflash": True}},
                {"model": "GSQ-RCO-IQ3_S", "glimmer": {"cards": 1, "mode": "resident", "dflash": True}}]},
            {"family": "deepseek41", "title": "DeepSeek-V4.1-Flash-1214", "sizes": [
                {"model": "GSQ-RCO-IQ1_S"}]},                  # Strata 0.2.40 leaves its fit row out here
            {"family": "inkling-2-mini", "title": "Inkling-2-Mini", "sizes": [{"model": "SQ-10"},
                {"model": "SQ-20", "installed": True, "update_available": True}, {"model": "UD-IQ1_S", "installed": True, "offered": False}]},
        ]
class _Computer:
    engine_vendor = "amd"
    usable_gpus = [{"name": "Radeon RX 7900 XTX", "vram_total_mib": 24576}]
    gpus = usable_gpus
    ram_gb = 64.0
class Catalog:
    strata = _Strata()
    def hardware(self, fresh=False):
        return {}
    def computer(self, fresh=False):
        return _Computer()
    def is_mac(self):
        return False
    def tables(self):
        return ({}, {"qwen": {"tag": ""}, "qwen36": {"tag": "qwen36-"}, "hy4-flash": {"tag": "hy4-flash-"},
                     "inkling-2-mini": {"tag": "inkling-2-mini-"}, "ling-3.2-air": {"tag": "ling-3.2-air-"},
                     "qwen4-35b-a3b": {"tag": "qwen4-35b-a3b-"}, "nemochonk": {"tag": "nemochonk-"},
                     "glimmer": {"tag": "glimmer-"}, "deepseek41": {"tag": "deepseek-v4.1-flash-"}}, {}, None)
    def contexts(self):
        return [32768, 65536]
    def installed_config(self, tag):
        return "/data/install/strata-%s.json" % tag if tag in ("qwen4-35b-a3b-compact", "qwen4-35b-a3b-balanced") else None
    def resolve(self, model, family=None):
        # like Strata 0.2.29: a build it no longer offers is unknown to the launch's name lookup
        if model == "UD-IQ1_S":
            raise ValueError("There is no model called 'UD-IQ1_S'.")
        return family, model
    def contexts_for(self, family, model=None):
        return [8192, 32768, 65536, 131072] if family == "hy4-flash" else self.contexts()
"""
FAKE_HY4 = """
FILES = {"Hy4-Flash-SQ-64.strata": 62, "Hy4-Flash-Engram-Q8.strata": 67, "Hy4-Flash-Vision.strata": 1}
def files_of(build, vision=True):
    return ["Hy4-Flash-" + build + ".strata", "Hy4-Flash-Engram-Q8.strata"] + (["Hy4-Flash-Vision.strata"] if vision else [])
def size_of(name):
    return FILES.get(name)
"""

# strata_control/inkling_family.py of Strata 0.2.24: DFlash 2 (dflash2.safetensors) beside every build, named only with
# drafter=True; the 0.2.22 picture reader and SQ-20 file are still accepted, the old drafters are kept but unused
FAKE_INKLING = """
MTP_FILE = "mtp.safetensors"
DSPARK_GGUF_FILE = "dspark-Inkling-2-Mini-Q8_0.gguf"
DFLASH2_FILE = "dflash2.safetensors"
VISION_FILE = "Inkling-2-Mini-Vision-v2.strata"
VISION_FILE_V1 = "Inkling-2-Mini-Vision.strata"
LEGACY_BUILD_FILES = {"SQ-20": ("Inkling-2-Mini-SQ-20.strata",)}
FILES = {DFLASH2_FILE: 552, "Inkling-2-Mini-UD-IQ1_S.gguf": 7764, "Inkling-2-Mini-SQ-10.strata": 10470,
         "Inkling-2-Mini-SQv2-20.strata": 19375, VISION_FILE: 637}
def is_gguf_build(build):
    return build.startswith("UD-")
def build_file(build):
    return {"SQ-20": "Inkling-2-Mini-SQv2-20.strata"}.get(build) or "Inkling-2-Mini-" + build + (".gguf" if is_gguf_build(build) else ".strata")
def files_of(build, vision=True, dspark=False, drafter=False):
    return [build_file(build)] + ([VISION_FILE] if vision else []) + ([DFLASH2_FILE] if drafter else [])
def size_of(name):
    return FILES.get(name)
"""

# strata_control/hy4_gguf.py, ling32_family.py and qwen4_family.py of Strata 0.2.27, hy4_gguf.py of 0.2.43 (shortened)
FAKE_HY4_GGUF = """
BUILDS = {"IQ2_CH": {}}
FILES = {"Hy4.1-flash-IQ2_CH-00001-of-00002.gguf": (101, "x"), "Hy4.1-flash-IQ2_CH-00002-of-00002.gguf": (63, "y"),
         "mmproj-Hy4.1-flash-bf16.gguf": (1, "z")}
def is_build(name):
    return name in BUILDS
def files_of(build, vision=True):
    return ["Hy4.1-flash-%s-0000%d-of-00002.gguf" % (build, i) for i in (1, 2)] + (["mmproj-Hy4.1-flash-bf16.gguf"] if vision else [])
def size_of(name):
    return FILES[name][0] if name in FILES else None
"""
FAKE_LING32 = """
FILES = {"Ling-3.2-Air-SQ-96.strata": (85, "a"), "Ling-3.2-Air-Vision.strata": (1, "b"), "Ling-3.2-Air-MTP.strata": (2, "c")}
def files_of(build=None, vision=True, mtp=True):
    return ["Ling-3.2-Air-SQ-96.strata"] + (["Ling-3.2-Air-Vision.strata"] if vision else []) + (["Ling-3.2-Air-MTP.strata"] if mtp else [])
def size_of(name):
    return FILES[name][0] if name in FILES else None
"""
FAKE_QWEN4 = """
PLE_FILES = {"Q4": "Qwen4-35B-A3B-PLE-Q4.gguf", "Q8": "Qwen4-35B-A3B-PLE-Q8_0.gguf"}
LOOP_FILE = "Qwen4-35B-A3B-Loop.safetensors"
FILES = {"Qwen4-35B-A3B-PLE-Q8_0.gguf": (21, "h"), "Qwen4-35B-A3B-Loop.safetensors": (2, "i"), "Qwen4-35B-A3B-Compact.strata": (11, "a"), "Qwen4-35B-A3B-PLE-Q4.gguf": (12, "b"), "Qwen4-35B-A3B-Vision.strata": (1, "c"),
         "Qwen4-35B-A3B-MTP.strata": (3, "d")}
MODEL_FILES = {"Compact": "Qwen4-35B-A3B-Compact.strata", "Balanced": "Qwen4-35B-A3B-Balanced.strata"}
TAG = "qwen4-35b-a3b-"
BUILDS = ("Compact", "Balanced", "Ultra")
def main_paths(models_folder, build):
    import os
    return {"dir": os.path.join(models_folder, "main", build.lower())}
GGUF_MTP_RT = "mtp-rt"
GGUF_PROFILE_FILE = "expert-profile-40x256.bin"
def is_gguf_build(build):
    return str(build).startswith(("UD-", "GSQ-RCO-", "UkisAI-"))
def gguf_trunk_view(build=None):
    return "trunk40.gguf" if build in (None, "UD-Q4_K_XL") else "trunk40-%s.gguf" % build
def gguf_mtp_rt_name(build=None):
    return "mtp-rt-blk40" if str(build).startswith("GSQ-RCO-") else GGUF_MTP_RT
def dflash2_ready(build, backend=None, archs=None, components=None):
    return backend == "cuda"
def vision_ready(build, backend=None):
    return is_gguf_build(build)
MAIN_PARALLEL_MAX = 8
def main_parallel_offered(build=None, backend=None):
    return backend == "cuda" and not is_gguf_build(build)
def ple_choice_words(build=None):
    if build != "GSQ-RCO-Q4_K_S":
        return []
    return [{"id": "default", "label": "Standard word table", "kind": "Q8_0", "bytes": 21},
            {"id": "bf16", "label": "Full-precision word table", "kind": "BF16", "bytes": 41}]
def gguf_ple_role(build=None, choice=None):
    return "ple_bf16" if choice == "bf16" else "shard2"
def gguf_files(build=None):
    shard1 = "Swift-Qwen4-35B-A3B-%s" % build[len("UkisAI-"):] if str(build).startswith("UkisAI-") else "Qwen4-35B-A3B-%s" % build
    out = {"shard1": (shard1 + "-00001-of-00002.gguf", 17, "e"), "shard2": ("Qwen4-35B-A3B-00002-of-00002.gguf", 7, "f"),
           "mmproj": ("mmproj-Qwen4-35B-A3B.gguf", 1, "g")}
    if build == "GSQ-RCO-Q4_K_S":
        out["ple_bf16"] = ("Qwen4-35B-A3B-ngram-BF16.gguf", 41, "h")
    return out
GGUF_QUANTS = {"UD-IQ3_XXS": {}, "UD-Q8_K_XL": {"revision": "252c8a4e"}}
GGUF_SHARD1_ALT = {"UD-IQ3_XXS": ((15, "e1"), (15, "e0")), "UD-Q8_K_XL": ((18, "e35"),)}
def gguf_shard1_pins(build=None):
    first = gguf_files(build)["shard1"]
    return [first] + [(first[0], size, sha) for size, sha in GGUF_SHARD1_ALT.get(build, ())]
def gguf_files_of(vision=True, mtp=False, build=None):
    files = gguf_files(build)
    return [files[r][0] for r in ["shard1", "shard2"] + (["mmproj"] if vision else [])]
def files_of(build=None, vision=True, mtp=True, ple=None, loop=False):
    return ["Qwen4-35B-A3B-%s.strata" % build, "Qwen4-35B-A3B-PLE-Q4.gguf"] + (["Qwen4-35B-A3B-Vision.strata"] if vision else []) + (["Qwen4-35B-A3B-MTP.strata"] if mtp else [])
def size_of(name):
    return FILES[name][0] if name in FILES else None
"""

# strata_control/nemochonk_family.py of Strata 0.2.42 (shortened)
FAKE_NEMOCHONK = """
DMTP5_FILE = "NemoChonk-Nano-95B-A7B-DMTP5.strata"
VISION_FILE = "NemoChonk-Nano-95B-A7B-Vision.strata"
TOKENIZER_DIR = "tokenizer"
SERVE_TOKENIZER_DIR = "tokenizer-serve"
PARALLEL_MAX = 4
MODEL_FILES = {"Ultra": "NemoChonk-Nano-95B-A7B-Ultra.strata", "Compact": "NemoChonk-Nano-95B-A7B-Compact.strata",
               "CHiPS-Compact": "NemoChonk-Nano-95B-A7B-CHiPS-Abliterated-Compact.strata",
               "GSQ-RCO-IQ3_S": "NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_S.gguf"}
FILES = {MODEL_FILES["Ultra"]: (50, "a"), MODEL_FILES["Compact"]: (38, "b"), MODEL_FILES["CHiPS-Compact"]: (38, "e"),
         MODEL_FILES["GSQ-RCO-IQ3_S"]: (40, "f"),
         DMTP5_FILE: (1, "c"), VISION_FILE: (2, "d")}
DEFAULT_DMTP5 = False
def build_file(build="Ultra"):
    return MODEL_FILES[build]
def files_of(build=None, vision=True, dmtp5=DEFAULT_DMTP5):
    return [build_file(build or "Ultra")] + ([VISION_FILE] if vision else []) + ([DMTP5_FILE] if dmtp5 else [])
def size_of(name):
    return FILES[name][0] if name in FILES else None
"""

# strata_control/nemochonk_fit.py of Strata 0.2.36 (stand-ins that show what the probe hands over)
FAKE_NEMOCHONK_FIT = """
def default_drafting(build, gpus, ram_gib, *, backend="cuda", unified=False, vision=True, ctx=131072):
    return build == "Compact" and backend == "hip" and gpus[0]["vram_gb"] == 24.0 and ram_gib == 64.0 and not unified
def drafts_here(backend, card=None, unified=False):
    return backend == "hip" and card["name"] == "Radeon RX 7900 XTX"
def experts_gib(build):
    return 33.0
def launch_plan(build, gpus, ram_gib, *, backend="cuda", ctx=131072):
    return {"args": ["--ctx", str(ctx)] + (["--peer-device", "1"] if ctx <= 65536 else [])}
def embd_ram_gib(build=None):
    return 1.5
"""

# strata_control/glimmer_family.py and glimmer_fit.py of Strata 0.2.38 (shortened)
FAKE_GLIMMER = """
MMPROJ_FILE = "mmproj-Muse-Glimmer-1.5-30B-Q8_0.gguf"
DFLASH_FILE = "dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf"
SIZES = {"Muse-Glimmer-1.5-30B-Q8_0.gguf": 29, "Muse-Glimmer-1.5-30B-GSQ-RCO-IQ3_S.gguf": 13, MMPROJ_FILE: 2, DFLASH_FILE: 1}
def build_file(build):
    return "Muse-Glimmer-1.5-30B-%s.gguf" % build
def files_of(build, vision=True, dflash=True):
    return [build_file(build)] + ([MMPROJ_FILE] if vision else []) + ([DFLASH_FILE] if dflash else [])
def size_of(name):
    return SIZES.get(name)
"""
# strata_control/dsv41_family.py of Strata 0.2.40 (shortened; the options of files_of() are keyword only)
FAKE_DSV41 = """
def shards_of(build):
    return tuple("DeepSeek-%s-0000%d-of-00002.gguf" % (build, i) for i in (1, 2))
def files_of(build, *, vision=True, dspark=True, engram="iq4_nl"):
    return [*shards_of(build), "Engram.gguf", "dspark.gguf"] + (["mmproj.gguf"] if vision else [])
def size_of(name):
    return {"Engram.gguf": 110, "dspark.gguf": 8, "mmproj.gguf": 1}.get(name, 50)
"""
FAKE_GLIMMER_FIT = """
def fit_row(build, vram_gb, ram_gb, *, gpus=1, backend="cuda", **_):
    return {"cards": gpus, "backend": backend, "mode": "hybrid_cpu_ffn", "dflash": True, "asked": [build, vram_gb, ram_gb]}
"""


class ProbeTest(unittest.TestCase):
    def test_native_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            terminal = Path(tmp) / "terminal"
            for rel, text in (("strata_cli/__init__.py", ""), ("strata_cli/launch/__init__.py", ""),
                              ("strata_cli/launch/catalog.py", FAKE_CATALOG), ("strata_control/__init__.py", ""),
                              ("strata_control/hy4_family.py", FAKE_HY4), ("strata_control/inkling_family.py", FAKE_INKLING),
                              ("strata_control/hy4_gguf.py", FAKE_HY4_GGUF), ("strata_control/ling32_family.py", FAKE_LING32),
                              ("strata_control/qwen4_family.py", FAKE_QWEN4), ("strata_control/nemochonk_family.py", FAKE_NEMOCHONK),
                              ("strata_control/nemochonk_fit.py", FAKE_NEMOCHONK_FIT),
                              ("strata_control/glimmer_family.py", FAKE_GLIMMER), ("strata_control/glimmer_fit.py", FAKE_GLIMMER_FIT),
                              ("strata_control/dsv41_family.py", FAKE_DSV41),
                              ("bin/strata", "")):
                (terminal / rel).parent.mkdir(parents=True, exist_ok=True)
                (terminal / rel).write_text(textwrap.dedent(text))
            done = subprocess.run([sys.executable, "-I", "-c", catalog.CATALOG_PROBE, str(terminal / "bin" / "strata")],
                                  capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        all_rows = json.loads(done.stdout)["rows"]
        rows: dict = {}
        for r in all_rows:
            rows.setdefault(r["family"], r)                    # the first row of each family
        ink = {r["model"]: r for r in all_rows if r["family"] == "inkling-2-mini"}
        self.assertEqual([f["name"] for f in ink["UD-IQ1_S"]["files"]],
                         ["Inkling-2-Mini-UD-IQ1_S.gguf", "Inkling-2-Mini-Vision-v2.strata", "dflash2.safetensors"])
        self.assertEqual(ink["UD-IQ1_S"]["files"][2]["bytes"], 552)
        self.assertEqual([f["name"] for f in ink["SQ-10"]["files"]],
                         ["Inkling-2-Mini-SQ-10.strata", "Inkling-2-Mini-Vision-v2.strata", "dflash2.safetensors"])
        # Strata 0.2.23: what is no longer offered, what has a newer file, and the names an older Strata wrote
        self.assertFalse(ink["UD-IQ1_S"]["offered"])
        self.assertTrue(ink["SQ-10"]["offered"])
        # Strata's launch refuses it (resolve), so the page marks it red (2026-12-13); offered builds are not asked
        self.assertIs(ink["UD-IQ1_S"]["loadable"], False)
        self.assertIs(ink["SQ-10"]["loadable"], True)
        self.assertTrue(ink["SQ-20"]["update"])
        self.assertFalse(ink["SQ-10"]["update"])
        self.assertEqual(ink["SQ-20"]["old_files"], ["Inkling-2-Mini-Vision.strata", "Inkling-2-Mini-SQ-20.strata"])
        self.assertEqual(ink["SQ-10"]["old_files"], ["Inkling-2-Mini-Vision.strata"])
        self.assertEqual(ink["UD-IQ1_S"]["retired_files"], ["mtp.safetensors", "dspark-Inkling-2-Mini-Q8_0.gguf"])
        hy4 = rows["hy4-flash"]
        self.assertEqual(hy4["native"], "hy4")
        self.assertFalse(hy4["own_path"])                       # not the Qwen3.6 rules
        self.assertEqual(hy4["folder"], "hy4-flash")            # one folder for every build
        self.assertEqual(hy4["native_fit"]["mode"], "near_resident_ssd")
        self.assertEqual([f["name"] for f in hy4["files"]],
                         ["Hy4-Flash-SQ-64.strata", "Hy4-Flash-Engram-Q8.strata", "Hy4-Flash-Vision.strata"])
        self.assertEqual(hy4["max_context"], 131072)
        self.assertTrue(rows["qwen36"]["own_path"])
        self.assertIsNone(rows["qwen36"]["native"])
        self.assertEqual(rows["qwen36"]["folder"], "qwen36-UD-Q4_K_XL")
        self.assertEqual(rows["qwen"]["folder"], "Q2_0")
        self.assertIsNone(rows["qwen"]["files"])
        self.assertEqual(hy4["old_files"], [])                  # only Inkling-2-Mini has renamed files
        self.assertEqual(rows["qwen"]["retired_files"], [])
        # Hy4.1-Flash's GGUF builds: their own files, and marked as Hy4.1
        hy4_rows = {r["model"]: r for r in all_rows if r["family"] == "hy4-flash"}
        self.assertFalse(hy4_rows["SQ-64"]["hy41"])
        self.assertTrue(hy4_rows["IQ2_CH"]["hy41"])
        self.assertEqual([f["bytes"] for f in hy4_rows["IQ2_CH"]["files"]], [101, 63, 1])
        # Ling-3.2-Air and Qwen4-35B-A3B: native, one folder, the MTP sidecar in the download set
        ling = rows["ling-3.2-air"]
        self.assertEqual((ling["native"], ling["folder"], ling["own_path"]), ("ling32", "ling-3.2-air", False))
        self.assertEqual([f["name"] for f in ling["files"]],
                         ["Ling-3.2-Air-SQ-96.strata", "Ling-3.2-Air-Vision.strata", "Ling-3.2-Air-MTP.strata"])
        self.assertEqual(ling["native_fit"]["mode"], "cross_tier_ssd")
        q4 = {r["model"]: r for r in all_rows if r["family"] == "qwen4-35b-a3b"}
        self.assertEqual(q4["Compact"]["native"], "qwen4")
        self.assertEqual(q4["Compact"]["folder"], "qwen4-35b-a3b")
        # Strata's plan for this computer names the files (here the Q8_0 PLE table), less the picture reader its
        # engine cannot use yet; the download size is theirs
        self.assertEqual([(f["name"], f["bytes"]) for f in q4["Compact"]["files"]],
                         [("Qwen4-35B-A3B-Compact.strata", 11), ("Qwen4-35B-A3B-PLE-Q8_0.gguf", 21), ("Qwen4-35B-A3B-MTP.strata", 3)])
        self.assertEqual(q4["Compact"]["download_gb"], 0.0)  # 35 bytes in the fake
        self.assertEqual(q4["UD-IQ3_XXS"]["download_gb"], 30.6)
        self.assertEqual(q4["Compact"]["option_files"]["q8"], {"name": "Qwen4-35B-A3B-PLE-Q8_0.gguf", "bytes": 21})
        self.assertEqual(q4["Compact"]["option_files"]["loop"]["bytes"], 2)
        self.assertIsNone(q4["UD-IQ3_XXS"]["option_files"])
        # Strata 0.2.32: the PLE tables `--ple` takes per build, and the GGUF build's tables in place of its shard 2
        self.assertEqual(q4["Compact"]["ple_choices"], ["q4", "q8"])
        self.assertEqual(q4["UD-IQ3_XXS"]["ple_choices"], [])
        self.assertEqual(q4["GSQ-RCO-Q4_K_S"]["ple_choices"], ["default", "bf16"])
        self.assertEqual(q4["GSQ-RCO-Q4_K_S"]["option_files"],
                         {"default": {"name": "Qwen4-35B-A3B-00002-of-00002.gguf", "bytes": 7, "replaces": "Qwen4-35B-A3B-00002-of-00002.gguf"},
                          "bf16": {"name": "Qwen4-35B-A3B-ngram-BF16.gguf", "bytes": 41, "replaces": "Qwen4-35B-A3B-00002-of-00002.gguf"}})
        self.assertEqual(rows["ling-3.2-air"]["ple_choices"], [])
        # Strata 0.2.29: the files setup makes beside a GGUF build's download, named by Strata (gguf_trunk_view,
        # gguf_mtp_rt_name), for Unsloth's and ISTA-DASLab's builds; nothing for the .strata builds
        self.assertIsNone(q4["Compact"]["gguf_made"])
        self.assertEqual(q4["UD-IQ3_XXS"]["gguf_made"],
                         {"trunk": "trunk40-UD-IQ3_XXS.gguf", "mtp_rt": "mtp-rt", "profile": "expert-profile-40x256.bin"})
        self.assertEqual(q4["UD-Q4_K_XL"]["gguf_made"]["trunk"], "trunk40.gguf")
        self.assertEqual(q4["GSQ-RCO-IQ2_S"]["gguf_made"],
                         {"trunk": "trunk40-GSQ-RCO-IQ2_S.gguf", "mtp_rt": "mtp-rt-blk40", "profile": "expert-profile-40x256.bin"})
        self.assertIsNone(rows["hy4-flash"]["gguf_made"])
        # Strata 0.2.32/0.2.33: the folder a .strata build is converted into for Strata's main engine
        self.assertEqual(q4["Compact"]["main_made"], "main/compact")
        self.assertIsNone(q4["UD-IQ3_XXS"]["main_made"])
        self.assertIsNone(rows["hy4-flash"]["main_made"])
        # Strata 0.2.30: a Compact still on the v2 file has update_available; v3 has the same name, Strata's hint is kept
        self.assertEqual(q4["Compact"]["tier_update"],
                         {"file": "Qwen4-35B-A3B-Compact.strata", "new_bytes": 11, "hint": "v3 may run slower on this PC."})
        self.assertIsNone(q4["Balanced"]["tier_update"])        # installed, no update
        self.assertIsNone(q4["UD-IQ3_XXS"]["tier_update"])
        # Strata 0.2.46: earlier published files of Unsloth's builds, told apart by size and SHA-256
        self.assertEqual(q4["UD-IQ3_XXS"]["shard1_pins"], {"file": "Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf",
                                                           "pins": [[17, "e"], [15, "e1"], [15, "e0"]], "newer": True})
        self.assertIsNone(q4["Compact"]["shard1_pins"])
        self.assertIsNone(rows["inkling-2-mini"]["tier_update"])
        # Strata 0.2.31: UkisAI's shard does not carry the build id, so the probe names it
        self.assertEqual(q4["UkisAI-GSQ-RCO-IQ2_S"]["build_files"], ["Swift-Qwen4-35B-A3B-GSQ-RCO-IQ2_S-00001-of-00002.gguf"])
        self.assertEqual(q4["UD-IQ3_XXS"]["build_files"], ["Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf"])
        self.assertEqual(q4["Compact"]["build_files"], [])
        # Strata 0.2.29: DFlash2 offered per build and card; the fit row's own answer wins, else dflash2_ready
        self.assertFalse(q4["UD-IQ3_XXS"]["dflash2"])           # no fit row: no backend, the fake says no
        self.assertTrue(q4["Compact"]["dflash2"])               # the fit row says yes
        self.assertIsNone(rows["hy4-flash"]["dflash2"])
        # Strata 0.2.33: its own line beside DFlash2 (why not here, or slower on this card), passed on unchanged
        self.assertFalse(q4["UkisAI-GSQ-RCO-IQ2_S"]["dflash2"])
        self.assertEqual(q4["UkisAI-GSQ-RCO-IQ2_S"]["dflash2_note"], "DFlash2 isn't on this AMD card yet.")
        self.assertEqual(q4["Compact"]["dflash2_hint"], "DFlash2 is usually slower than MTP on this card.")
        self.assertIsNone(q4["Compact"]["dflash2_note"])
        self.assertEqual((q4["UD-IQ3_XXS"]["dflash2_note"], q4["UD-IQ3_XXS"]["dflash2_hint"]), (None, None))
        self.assertEqual((rows["hy4-flash"]["dflash2_note"], rows["hy4-flash"]["dflash2_hint"]), (None, None))
        self.assertEqual([(f["name"], f["bytes"]) for f in q4["UD-IQ3_XXS"]["files"]],
                         [("Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf", 17), ("Qwen4-35B-A3B-00002-of-00002.gguf", 7),
                          ("mmproj-Qwen4-35B-A3B.gguf", 1)])
        # Strata 0.2.28: pictures and parallel requests per build, from the installed engine (vision_ready,
        # main_parallel_offered); here the .strata build's engine is older than 0.1.75
        # the .strata builds on the main engine (fit row backend cuda) at most 8 at once; without it one at a time
        self.assertEqual((q4["Compact"]["reads_pictures"], q4["Compact"]["parallel_max"]), (False, 8))
        self.assertEqual(q4["Balanced"]["parallel_max"], 1)
        self.assertEqual((q4["UD-IQ3_XXS"]["reads_pictures"], q4["UD-IQ3_XXS"]["parallel_max"]), (True, 1))
        self.assertEqual((ling["reads_pictures"], ling["parallel_max"]), (None, None))
        # Strata 0.2.35: NemoChonk-Nano-95B-A7B, one folder, the DMTP5 drafter only as an option, the tokenizer folder shared
        nc = {r["model"]: r for r in all_rows if r["family"] == "nemochonk"}
        self.assertEqual((nc["Compact"]["native"], nc["Compact"]["folder"], nc["Compact"]["own_path"]), ("nemochonk", "nemochonk", False))
        self.assertEqual(nc["Compact"]["parallel_max"], 1)   # an AMD card; up to 4 on NVIDIA (Strata 0.2.48)
        self.assertEqual([(f["name"], f["bytes"]) for f in nc["Compact"]["files"]],
                         [("NemoChonk-Nano-95B-A7B-Compact.strata", 38), ("NemoChonk-Nano-95B-A7B-Vision.strata", 2)])
        # Strata 0.2.41: the file of a CHiPS build does not carry the build's name, so the probe names it
        self.assertEqual(nc["Compact"]["build_files"], ["NemoChonk-Nano-95B-A7B-Compact.strata"])
        self.assertEqual(nc["CHiPS-Compact"]["build_files"], ["NemoChonk-Nano-95B-A7B-CHiPS-Abliterated-Compact.strata"])
        # Strata 0.2.42: ISTA-DASLab's GGUF builds, with the picture reader and the drafter of the .strata builds
        self.assertEqual(nc["GSQ-RCO-IQ3_S"]["build_files"], ["NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_S.gguf"])
        self.assertEqual([f["name"] for f in nc["GSQ-RCO-IQ3_S"]["files"]],
                         ["NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_S.gguf", "NemoChonk-Nano-95B-A7B-Vision.strata"])
        self.assertEqual(nc["GSQ-RCO-IQ3_S"]["option_files"], nc["Ultra"]["option_files"])
        # Strata's row plans two cards, its engine uses one: planned again for the biggest card alone, with the copy of
        # every expert the engine keeps in RAM; none where the card holds them all
        fit = nc["GSQ-RCO-IQ3_S"]["native_fit"]
        self.assertEqual((fit["cards"], fit["asked"][2], fit["placement"]["ram_gb"]), (1, [{"vram_gb": 24.0}], 18.1))
        self.assertEqual(fit["ram_full_gb"], 36.0)
        self.assertEqual(nc["Ultra"]["native_fit"]["cards"], 1)
        self.assertNotIn("ram_full_gb", nc["Ultra"]["native_fit"])
        self.assertNotIn("asked", nc["Compact"]["native_fit"])   # already one card: Strata's own row
        self.assertEqual(nc["Ultra"]["option_files"], {"dmtp5": {"name": "NemoChonk-Nano-95B-A7B-DMTP5.strata", "bytes": 1}})
        self.assertEqual(nc["Ultra"]["shared_dirs"], ["tokenizer", "tokenizer-serve"])
        # Strata 0.2.36: the drafter's default and whether the card drafts at all, asked with this computer's cards
        self.assertEqual((nc["Compact"]["dmtp5_default"], nc["Compact"]["dmtp5_possible"]), (True, True))
        self.assertEqual((nc["Ultra"]["dmtp5_default"], nc["Ultra"]["dmtp5_possible"]), (False, True))
        self.assertEqual((rows["qwen4-35b-a3b"]["dmtp5_default"], rows["qwen4-35b-a3b"]["dmtp5_possible"]), (None, None))
        self.assertEqual(nc["Compact"]["native_fit"]["placement"]["vram_gb"], 22.5)
        self.assertEqual(rows["qwen4-35b-a3b"]["shared_dirs"], [])
        # Strata 0.2.38: Muse-Glimmer 1.5 30B, one folder, the drafter as an option; planned for one card
        gl = {r["model"]: r for r in all_rows if r["family"] == "glimmer"}
        self.assertEqual((gl["Q8_0"]["native"], gl["Q8_0"]["folder"], gl["Q8_0"]["own_path"]), ("glimmer", "glimmer", False))
        self.assertEqual([(f["name"], f["bytes"]) for f in gl["Q8_0"]["files"]],
                         [("Muse-Glimmer-1.5-30B-Q8_0.gguf", 29), ("mmproj-Muse-Glimmer-1.5-30B-Q8_0.gguf", 2)])
        self.assertEqual(gl["Q8_0"]["option_files"], {"dflash": {"name": "dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf", "bytes": 1}})
        self.assertEqual(gl["Q8_0"]["build_files"], ["Muse-Glimmer-1.5-30B-Q8_0.gguf"])
        self.assertEqual((gl["Q8_0"]["native_fit"]["cards"], gl["Q8_0"]["native_fit"]["asked"]), (1, ["Q8_0", 24.0, 64.0]))
        self.assertNotIn("asked", gl["GSQ-RCO-IQ3_S"]["native_fit"])   # already one card: Strata's own row
        # Strata 0.2.40: DeepSeek-V4.1-Flash-1214, the shards of the build and the files all builds share
        ds = rows["deepseek41"]
        self.assertEqual((ds["native"], ds["folder"], ds["own_path"]), ("dsv41", "deepseek41", False))
        self.assertEqual(sum(f["bytes"] for f in ds["files"]), 219)
        self.assertEqual(ds["build_files"], ["DeepSeek-GSQ-RCO-IQ1_S-00001-of-00002.gguf", "DeepSeek-GSQ-RCO-IQ1_S-00002-of-00002.gguf"])
        self.assertEqual(ds["native_fit"], {"mode": "ssd_spill", "asked": ["GSQ-RCO-IQ1_S", None, [{"vram_gb": 16.0}, {"vram_gb": 24.0}]]})


if __name__ == "__main__":
    unittest.main()
