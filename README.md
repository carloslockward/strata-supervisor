# Strata Supervisor

A web UI for [Strata](https://github.com/Niko1221/Strata), the local LLM server for large
mixture-of-experts models (Qwen) on consumer GPUs. It is built `FROM` the official Strata
image: one container, no Docker socket, no Strata code changed. It drops into Unraid or any other
Docker host with an NVIDIA or AMD GPU.

Strata's own Docker image loads one model, fixed by environment variables, at container start. This
project keeps the container running without a model and lets you manage several model configs and
load or unload them by hand in the browser.

*Unofficial private project, not affiliated with, endorsed by, or supported by Niko1221 or the Strata
project.*

![Dashboard: the loaded model with live figures, drafter and experts, load with temperatures and power, memory, and the configs in groups](docs/images/dashboard.png)

## Features

- **Several model configs**, one TOML file each, editable in the UI or on the host. Several configs
  of the same model are fine (e.g. different contexts).
- **Load and unload only by hand.** Nothing loads at container start, nothing loads or swaps by
  itself. Switching models needs no container restart.
- **Dashboard** as the start page: what the loaded model does right now (phase, speed, queue, context,
  drafter and experts, from Strata's `/metrics`; a "?" on each tile explains it), a line with each graphics
  card's load, temperature and power draw and the CPU's load and temperature, a line with VRAM, RAM and swap,
  and every config with a load or stop button. Configs can be sorted into groups of your own (drag and drop)
  or grouped by model. Buttons lead to the test chat and to the logs, also while a model loads.
- **Test chat** on each config's page: a quick check of the loaded model, answers formatted as Markdown
  (or as the raw text), its thinking folded away and the speed under each answer. Messages written while
  an answer runs wait in a queue. Configs that read pictures take pictures too (button, paste or drag and
  drop; a click shows one bigger); they are marked `pictures` wherever configs are listed. Nothing is saved.
- **Strata's catalog in the form**: models grouped like in Strata's desktop app (Qwen3.8-Flash-Next,
  Qwen3.6-35B-A3B, Tencent Hy4-Flash, Inkling-2-Mini, Ling-3.2-Air, Qwen4-35B-A3B, NemoChonk-Nano-95B-A7B,
  Muse-Glimmer 1.5 30B and DeepSeek-V4.1-Flash-1214), with download size, `ON DISK` and a fit marker for your cards and RAM. Or
  pick a folder of your own GGUF files.
- **Multi-GPU through roles** (main, helper, off), passed as `--gpu-roles`. Card numbers come from
  `nvidia-smi`, never from the code.
- **RAM mode per model**: all experts in RAM, only what no card holds, a RAM budget, or straight
  from the model files. The budget respects the container's RAM limit.
- **Plan and Check download** ask Strata what a load would need, without changing anything.
- **Downloads page**: fetch models without loading them, also while another one is loaded; a queue you can reorder and
  pause, with updates of model files in it.
- **Models page**: Strata's downloads and your own GGUF folders with size and the configs using
  them; delete with confirmation. Models that keep all builds in one folder get a heading of their own with
  one row per build and the files the builds share below it; an unfinished download is one entry.
- **Hardware page**: the system, the CPU and each graphics card (architecture, driver, power limit,
  temperature) with bars for load, VRAM and power; read and write speed of a disk you choose.
- **Settings page**: the supervisor's own settings; what the dashboard shows, the disk whose load is
  shown, and when the download queue may run (time window, beside a loaded model or not).
- **TOML View**: a switch shows a config's file, or the settings file, as text to edit in the browser.
- **Logs** of the launch, the engine and the supervisor, with the API key hidden.
- **One port** for the web UI and the API: the UI passes everything under `/v1` on to Strata. A separate
  API port (container port `8080`) is optional; apps that use it talk to Strata directly.
- While no model runs, the API answers `503` with "No model loaded in Strata." and
  `GET /v1/models` lists nothing.
- **Light and dark mode**: **Theme** at the bottom of the sidebar chooses System (follows your device, also when it
  changes), Light or Dark; the browser remembers the choice.
- **Offline mark**: when the container stops answering, the browser tab shows a red `!` on its icon
  and "(offline)" after its title, so an old tab is easy to spot.

## Screenshots

The test chat with a picture:

![Test chat: a picture and a question, the answer as a formatted Markdown list with folded thinking and its speed](docs/images/chat.png)

All model configs, and one of them with what Strata reports about it:

![Model configs with load and stop buttons](docs/images/model-configs.png)

![Model page with settings and memory figures](docs/images/model-page.png)

The settings form: one role per graphics card and the RAM mode, with an estimate for each mode:

![Settings form with card roles and RAM modes](docs/images/settings-cards-ram.png)

The downloaded model files, and the start checks, cards and memory of the container:

![Models page with Strata's model files, one heading per model family](docs/images/models-page.png)

![Hardware page with system, CPU and a graphics card with its details and bars for load, VRAM and power](docs/images/hardware-page.png)

The dashboard in dark mode:

![Dashboard in dark mode: load and memory lines and the configs in groups of your own](docs/images/dashboard-dark.png)

## Requirements

- A graphics card Strata supports, with the matching image (see "Image tags" below):
  - NVIDIA: driver 580 or newer (575 or newer for `cuda12`); on Unraid the Nvidia-Driver plugin, elsewhere
    the NVIDIA Container Toolkit (`--gpus all`).
  - AMD RX 7000, RX 9000 or Strix Halo: the `amdgpu` kernel driver (built into Unraid), the devices
    `/dev/kfd` and `/dev/dri` in the container, and `--group-add video`.
- Disk space: 60 to 190 GB per model, on a fast disk.
- RAM: depends on the model and RAM mode; see Strata's `docs/MODELS.md`.
- amd64 only, like Strata's images.

## Quick start

### Unraid

Install **strata-supervisor** from Community Applications, or add
[`unraid/strata-supervisor.xml`](unraid/strata-supervisor.xml) as a template. Then follow the
[user guide](docs/USER-GUIDE.md).

### Docker

```sh
docker run -d --name strata-supervisor --gpus all \
  -p 8081:8081 \
  --ulimit memlock=-1:-1 --shm-size 2g \
  -e ALLOWED_HOSTS=192.168.1.10,myserver -e TZ=Europe/Vienna \
  -v /srv/strata/data:/data \
  -v /srv/strata/config:/config \
  ghcr.io/sognix/strata-supervisor:latest
```

AMD (here an RX 7000):

```sh
docker run -d --name strata-supervisor \
  --device /dev/kfd --device /dev/dri --group-add video \
  -p 8081:8081 \
  --ulimit memlock=-1:-1 --shm-size 2g \
  -e ALLOWED_HOSTS=192.168.1.10,myserver -e TZ=Europe/Vienna \
  -v /srv/strata/data:/data \
  -v /srv/strata/config:/config \
  ghcr.io/sognix/strata-supervisor:latest-rocm-gfx110x
```

Open `http://<server>:8081`. Nothing is loaded at start. Apps use `http://<server>:8081/v1` as the API.
For a separate API port, add `-p 8080:8080` and use `http://<server>:8080/v1`
([user guide](docs/USER-GUIDE.md#one-port-or-two)).

### Image tags

`ghcr.io/sognix/strata-supervisor`, one image per Strata flavor:

| Tag | Cards |
| --- | --- |
| `latest` (= `latest-cuda13`) | NVIDIA RTX 20 to 50, driver 580 or newer |
| `latest-cuda12` | older NVIDIA (GTX 10, P40, P100, V100) or driver 575 to 579 |
| `latest-rocm-gfx120x` | AMD RX 9000, Radeon AI PRO R9700 |
| `latest-rocm-gfx110x` | AMD RX 7900, 7800, 7700, 7600 |
| `latest-rocm-gfx1151` | AMD Ryzen AI Max (Strix Halo) |

Each release also has fixed tags such as `1.0.0` / `1.0.0-rocm-gfx110x` and `1.0` / `1.0-rocm-gfx110x`. `dev`
and `dev-<flavor>` follow the main branch and are for testing.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `UI_PORT` | `8081` | Web UI port inside the container, also the API under `/v1` (change only with host networking) |
| `PORT` | `8080` | Strata's own API port inside the container; map it only for a separate API port |
| `API_KEY` / `API_KEY_FILE` | empty | Inference key, 16 characters or more. Empty: one is made once and kept in `/data/state/api-key` |
| `ALLOWED_HOSTS` | empty | Host names or IPs the UI answers to, comma separated (not for `/v1`, which Strata checks). Recommended, see [Security](#security) |
| `TEST_SYSTEM` | empty | `true` marks this container as a test system: a red TEST on the logo and the tab icon |
| `TZ` | UTC | Your time zone, e.g. `Europe/Vienna`, for the times in the logs and the download window. Unraid sets it by itself; instead you can mount the host's `/etc/localtime` read-only |
| `PUID` / `PGID` | `99` / `100` | Owner of the files written to `/config` |
| `ON_DEMAND` | empty (off) | `1`: a model that is not loaded loads for the next API request, and unused models unload again ([Loading on demand](#loading-on-demand)) |
| `KEEP_ALIVE` | `5m` | With `ON_DEMAND`: how long an unused model stays loaded (`5m`, `1h`, `300`); `-1` keeps it until unloaded by hand |
| `IDLE_UNLOAD` | `1` | With `ON_DEMAND`: `0` turns the idle unload off completely |
| `LOAD_TIMEOUT` | `5m` | With `ON_DEMAND`: how long a request waits for its model to load; `0` waits without a limit |
| `MAX_QUEUE` | `512` | With `ON_DEMAND`: requests that may wait for a model at once; more get a busy error |

| Path | Content |
| --- | --- |
| `/data` | Strata's models, prepared data, state and the API key. Needs lots of room |
| `/config` | One TOML file per model config in `models/`; the supervisor's own settings in `supervisor-settings/` (the config groups, the Settings page, and `last-seen-version` for the changelog popup after an update) |
| `/models` | Optional: your own GGUF files, one sub-folder per model. Writable if the Models page should be able to delete there |

`docker stop` must finish within Unraid's "Docker Stop Timeout" (10 s by default). The supervisor stops
a loaded model within 8 s.

### Model configs

One flat TOML file per config in `/config/models/<name>.toml`. These files decide: every load passes
`--save-preset <name>`, never `--preset`, so nothing old from Strata's presets comes back.

```toml
model = "Q2_0"
family = "qwen"
context = "64k"
kv = "int8"
vision = "off"
gpu_roles = "0=main,1=helper"
ram_mode = "budget"          # normal | resident-experts | budget | mmap-experts
ram_budget_gib = 28
vram_reserve_mib = 512       # optional, first card in Strata's order (the helper when split)
extra_set = ["prefill=65536"]
```

Changes to the loaded model apply at its next load.

### Loading on demand

With `ON_DEMAND=1`, the API loads a model when a request names it and it is not loaded, the way Ollama does. Only one
model is loaded at a time: a request for another model waits until the running requests have ended, then swaps.
A model that no request has used for `KEEP_ALIVE` unloads again (`IDLE_UNLOAD=0` turns that off). The model list
(`/v1/models`) shows which model is loaded, so OpenWebUI's green dot and Eject work with the **llama.cpp**
connection type. Models are never downloaded by a request: load each one once from the web UI first. The
details are in the [User guide](docs/USER-GUIDE.md#loading-on-demand-openwebui-and-other-apps).

## Security

**The web UI has no login.** Anyone who can reach port 8081 can load and unload models, delete model
files and read the API key. Run it only on a trusted network and don't expose it to the internet.
Set `ALLOWED_HOSTS` to the names you open the UI with: the UI then refuses other host names, which
stops web pages on other sites from reaching it through DNS rebinding. Changes are accepted only as
JSON `POST` requests whose `Origin` matches the host.

The inference API is Strata's own and needs the API key, on the web UI port under `/v1` and on a separate
API port alike. Requests under `/v1` go on to Strata unchanged and skip the UI's own checks above; Strata
checks them itself, as it does on its own port.

To report a vulnerability, see [`SECURITY.md`](SECURITY.md).

## Known limitations

- One image per Strata flavor is published: `cuda13`, `cuda12`, `rocm-gfx120x`, `rocm-gfx110x` and
  `rocm-gfx1151`. Tested on real cards: only `cuda13` (RTX 3090 + RTX 5060 Ti) and `rocm-gfx110x`
  (one RX 7900 XTX). Intel Arc (`sycl`) is not built.
- The UI depends on some internals of Strata (catalog, log lines, folder layout). A new Strata
  version may need an update of this project; the Strata version is pinned in the `Dockerfile`
  (`STRATA_VERSION`).
- Qwen3.6-35B-A3B runs on the main card (Strata's own engine path for it); on NVIDIA a second card can hold more of
  the experts (Strata 0.2.45).
- Inkling-2-Mini (Strata 0.2.19) runs on an engine of its own and can use several cards: up to 4 NVIDIA or 2 AMD
  cards.
- Ling-3.2-Air and Qwen4-35B-A3B (Strata 0.2.25 and 0.2.26) run on engines of their own, on one card, the one you choose
  as main. With "Strata's choice" Strata decides: with two NVIDIA cards it split Qwen4 over both, which was slower in our
  test. Their own settings (thinking, memory tier, PLE table, Loop, …) are in the form; the expert ones under Advanced.
- NemoChonk-Nano-95B-A7B (Strata 0.2.35) runs on an engine of its own. Strata offers it on NVIDIA and on AMD
  RX 7000 / RX 6000, since Strata 0.2.42 also on RX 9000 and Strix Halo (not tested). It runs on
  one card plus RAM, or on two cards, which then need less RAM.
- Meta Muse-Glimmer 1.5 30B (Strata 0.2.38) runs on an engine of its own, on one card or split over several: up to 8 NVIDIA
  or 2 AMD cards. Two AMD cards answer one request at a time.
- DeepSeek-V4.1-Flash-1214 (Strata 0.2.39) runs on an engine of its own. It is a very big download (224 GB and more), and
  Strata asks for a card with 12 GB and 64 GB of RAM. Thinking effort and parallel requests are not offered: Strata
  does not pass the effort on for this model and plans its memory for one request. It runs slowly on the cards tested here.
- Tencent Hy4.1-Flash (Strata 0.2.43) runs on an engine of its own, on one card or two of the same make
  plus RAM and SSD. It is a very big download (about 94 GB and more), and Strata names 48 to 128 GB of RAM.
  Builds of the older Hy4.0 (`SQ-64`, `SQ-96`, `SQ-128`) can no longer be downloaded; files already on disk stay in the list.
- Only one model is loaded at a time. Strata's "one model per card" mode is not supported.
- Tuning (`--tune`) is not offered.

## Documentation

- [`docs/USER-GUIDE.md`](docs/USER-GUIDE.md) - installing, getting models, settings, troubleshooting,
  [tested models with speeds](docs/USER-GUIDE.md#14-tested-models)
- [`CONTRIBUTING.md`](CONTRIBUTING.md) - building, testing and running it yourself
- [`AI/IMPLEMENTATION.md`](AI/IMPLEMENTATION.md) - background, decisions and test results (written
  as working notes for AI coding agents, but readable for humans too)
- [`CHANGELOG.md`](CHANGELOG.md) - what changed in each release

## Support

This is a private hobby project, maintained in spare time. Bug reports with the details the issue
template asks for are welcome and get looked at; feature requests too, but without any promise.
For problems with Strata itself (model quality, speed, engine crashes), please check the
[Strata repository](https://github.com/Niko1221/Strata) first.

Build with usage of AI (Claude, Local AI Models).

## License

Copyright (c) 2026 sognix, MIT License, see [`LICENSE`](LICENSE).

The image is built on the official Strata image (MIT) and contains everything in it; see
[`NOTICE.md`](NOTICE.md) for Strata's license and the third-party components.
