"""Tests for reading the engine's memory figures from its log. Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.host import memory  # noqa: E402
from strata_webui.strata import engine_report  # noqa: E402

# Lines as engine 0.1.55 wrote them for coder IQ1_M on an RX 7900 XTX (resident RAM mode), shortened.
OLD_RUN = """[strata] 2026-11-04 15:22:31 engine started: /opt/strata/components/engine/strata --serve
strata generate: expert cache 9000 slots, 17.00 GiB of VRAM; policy is
strata generate: resident RAM mode: 9.99 GiB of experts in RAM (page-locked), 9000 in the GPU cache
"""
NEW_RUN = """[strata] 2026-11-07 05:01:31 engine started: /opt/strata/components/engine/strata --serve
strata generate: --batch: 3 slot sessions on CUDA0 (0.56 GiB each); 17.97 GiB free
strata mtp: draft layer loaded, 839 MiB of VRAM (experts 675, dense 111), files read in 0.14 s (5764 MiB/s)
strata generate: loaded 23.42 GiB at 3.14 GiB/s
strata generate: expert cache 8114 slots, 15.44 GiB of VRAM; policy is
strata generate: resident RAM mode: 11.37 GiB of experts in RAM (page-locked), 8114 in the GPU cache; adaptive swaps
strata serve: conversation cache sized from the free RAM: 8192 MiB for up to 4 parked conversations
strata serve: 900 MiB of VRAM free with everything loaded
"""


class EngineReportTest(unittest.TestCase):
    def test_last_run_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "m.engine.log"
            log.write_text(OLD_RUN + NEW_RUN)
            report = engine_report.memory_report(log)
        self.assertEqual(report, {
            "started": "2026-11-07 05:01:31", "sessions": 3, "session_gib": 0.56, "mtp_gib": 0.82, "arena_gib": 23.42,
            "vram_experts_gib": 15.44, "ram_experts_gib": 11.37, "conversation_gib": 8.0, "vram_free_gib": 0.88})

    def test_normal_mode_keeps_the_whole_arena(self) -> None:
        lines = NEW_RUN.replace("resident RAM mode", "something else").splitlines()
        self.assertEqual(engine_report.parse(lines)["ram_experts_gib"], 23.42)

    def test_split_adds_the_caches(self) -> None:
        lines = ["strata generate: expert cache 100 slots, 10.00 GiB of VRAM", "strata generate: expert cache 50 slots, 5.50 GiB of VRAM"]
        self.assertEqual(engine_report.parse(lines)["vram_experts_gib"], 15.5)

    def test_conversation_cache_passed_by_control(self) -> None:
        # Strata v0.2.22 (#7044): on a PC with a lot of RAM Control passes the cache in the engine's arguments, and the
        # engine writes no "sized from the free RAM" line. The arguments are shortened.
        started = "[strata] 2026-11-27 10:00:00 engine started: /opt/strata/components/engine/strata --serve --batch 3"
        report = engine_report.parse([started + " --conversation-cache-mib 16384 --prompt-cache 1"])
        self.assertEqual(report, {"started": "2026-11-27 10:00:00", "conversation_gib": 16.0})
        self.assertEqual(engine_report.parse([started + " --conversation-cache-mib 0"])["conversation_gib"], 0.0)
        self.assertNotIn("conversation_gib", engine_report.parse([started + " --conversation-cache-min-tokens 1024"]))

    def test_native_expert_limits(self) -> None:
        # The line as strata-inkling started on the 7900 XTX (Strata 0.2.22), shortened.
        line = ("[strata] 2026-11-27 13:48:22 engine started: /opt/strata/components/shapes/inkling2/engine/strata-inkling --serve "
                "--native /data/m.gguf --max-context 32768 --vram-experts-gb 12.00 --parallel 3 --draft off")
        self.assertEqual(engine_report.parse([line]), {"started": "2026-11-27 13:48:22", "native_vram_cap_gib": 12.0})
        both = engine_report.parse([line + " --ram-experts-gb 3.25 --ssd-experts"])
        self.assertEqual((both["native_ram_cap_gib"], both["native_ssd"]), (3.25, True))

    def test_nemochonk_pack_limits(self) -> None:
        # NemoChonk-Nano-95B-A7B's .strata builds (Strata 0.2.35): serve writes --ram-gib at every start, --vram-gib
        # only with a VRAM reserve (serve/nemochonk_kind.py memory_args; worded from its source, the numbers made up)
        line = ("[strata] 2026-12-19 18:00:00 engine started: /opt/strata/components/shapes/nemochonk/engine/strata-nemochonk --serve "
                "--model /data/NemoChonk-Nano-95B-A7B-Compact.strata --ctx 131072 --ram-gib 17.5")
        self.assertEqual(engine_report.parse([line]), {"started": "2026-12-19 18:00:00", "native_ram_cap_gib": 17.5})
        both = engine_report.parse([line + " --vram-gib 20 --vram-gib1 14"])
        self.assertEqual(both["native_vram_cap_gib"], 20.0)

    def test_qwen36_lines(self) -> None:
        # Worded as engine/src/qwen35/q36_engine.cu prints them (Strata v0.2.17); the numbers are made up.
        hybrid = ["strata-q36: 2 sessions (--batch): 1.51 GiB of VRAM each at a context of 32768 (3.02 GiB in all), 12.00 GiB free before them",
                  "strata-q36: hybrid experts: 120 of 256 per layer in VRAM (9.30 GiB), all 19.80 GiB in pinned host memory, the rest"]
        self.assertEqual(engine_report.parse(hybrid),
                         {"sessions": 2, "session_gib": 1.51, "vram_experts_gib": 9.3, "ram_experts_gib": 19.8})
        all_vram = engine_report.parse(["strata-q36: every routed expert in VRAM (19.80 GiB) in 4.1 s"])
        self.assertEqual(all_vram, {"vram_experts_gib": 19.8, "ram_experts_gib": 0.0})

    def test_experts_on_the_helper_card(self) -> None:
        # as the engines wrote them on two cards (Strata 0.2.45)
        hy4 = "HY4_FLASH_PEER_TIER dev=1 layers=11/41 moe=11.12GiB dense_tp=(lm:1 attn:1 shexp:0 d1=2.91GiB d0=1.37GiB) upload_ms=35201.5"
        q36 = "strata-q36: CUDA1: 5240 experts, 9.36 GiB on the second card (131 of 256 per layer, 600 MiB kept free there, after card 0's first 125)"
        self.assertEqual(engine_report.parse([hy4]), {"helper_experts_share": 11 / 41, "helper_experts_gib": 11.12})
        self.assertEqual(engine_report.parse([q36]), {"helper_experts": 5240, "helper_experts_gib": 9.36})

    def test_qwen4_and_ling_lines(self) -> None:
        # Qwen4 on the main engine (every card since Strata 0.2.34): worded as its source prints it; strata-ling32 the same
        main = engine_report.parse(["strata generate: expert cache 5120 slots, 9.75 GiB of VRAM; policy is",
                                    "strata generate: Q4S page-locked tier: 4096 experts (1024 without a slot, then the coldest the prompt path "
                                    "borrows; 4096 asked), 6.50 GiB of RAM, 3.1 s; the decode window reads the misses over PCIe"])
        self.assertEqual(main, {"vram_experts_gib": 9.75, "ram_experts_gib": 6.5})
        ling = engine_report.parse(["tier store ready: 17.20 GiB on the card, 38.50 GiB pinned, start-up fill 12.3 s"])
        self.assertEqual(ling, {"vram_experts_gib": 17.2, "ram_experts_gib": 38.5})

    def test_no_run_or_no_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "m.engine.log"
            self.assertIsNone(engine_report.memory_report(log))
            log.write_text("strata generate: something\n")
            self.assertIsNone(engine_report.memory_report(log))


class ContainerUsageTest(unittest.TestCase):
    def test_shmem_is_split_from_the_file_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(memory.container_usage(root), {})
            (root / "memory.stat").write_text("anon 100\nfile 1000\nshmem 600\ninactive_file 300\n")
            self.assertEqual(memory.container_usage(root), {"anon": 100, "shmem": 600, "file_cache": 400})


class Strata0247Test(unittest.TestCase):
    def test_nemochonk_pool_with_elastic_memory(self) -> None:
        # seen on the server, Strata 0.2.46
        line = ("[ncx] experts: POOL 9266 exact-size hot slots + 128 scratch x 1.92 MiB (14.61 GiB VRAM, elastic VMM), pinned RAM 22.54 GiB, "
                "pageable RAM 0.00 GiB, seeded 9266 hot experts in 61.2s")
        found = engine_report.parse([line])
        self.assertEqual((found["vram_experts_gib"], found["ram_experts_gib"]), (14.61, 22.54))

    def test_nemochonk_on_two_cards(self) -> None:
        found = engine_report.parse(["[ncx] experts: PEER EP-2 (host-staged), GPU0 8.49 GiB (37.7% of bytes, heat share 0.261, target 0.25) + GPU1 14.04 GiB; "
                                     "room was 17.23 / 14.07 GiB; load 81.7s"])
        self.assertEqual((found["vram_experts_gib"], found["ram_experts_gib"]), (22.53, 0.0))
        found = engine_report.parse(["[ncx] experts: PEER-POOL (host-staged), GPU1 14.04 GiB (4000 experts) + GPU0 POOL 9.10 GiB (2900 hot + 128 scratch) "
                                     "+ pinned RAM 19.50 GiB + pageable RAM 0.00 GiB"])
        self.assertEqual((found["vram_experts_gib"], found["ram_experts_gib"]), (23.14, 19.5))
        # seen with Strata 0.2.48; the helper's part by itself, for the dashboard
        found = engine_report.parse(["[ncx] experts: PEER-POOL (host-staged), GPU1 12.03 GiB (4936 experts) + GPU0 POOL 15.79 GiB (7580 hot + 128 scratch, "
                                     "elastic VMM) + pinned RAM 18.69 GiB + pageable RAM 0.00 GiB"])
        self.assertEqual(found, {"vram_experts_gib": 27.82, "ram_experts_gib": 18.69, "helper_experts": 4936, "helper_experts_gib": 12.03,
                                 "helper_in_cache_mib": True})

    def test_hy41_program_names(self) -> None:
        for program in ("strata-hy4", "strata-hy4-gguf"):
            found = engine_report.parse([f"[strata] 2026-12-30 18:00:00 engine started: /x/{program} --native m.gguf --expert-vram 12.5 --kv int8"])
            self.assertEqual(found["native_vram_cap_gib"], 12.5)


if __name__ == "__main__":
    unittest.main()
