# Strata web UI: implementation, decisions and findings

Audience: Claude sessions working on this repo. Facts, decisions and test results; the code is the source for how things are built. Section numbers are referenced from code comments, so keep them stable. End-user documentation: `README.md` and `docs/USER-GUIDE.md`.

**State (2026-12-19):** released and in Unraid Community Applications (`v1.x`), built on Strata 0.2.35. This file holds the current state; dated local runs, how things looked with earlier Strata versions and the full list of update checks are in `AI/HISTORY.md` (moved there on 2026-12-19 to keep this file short).

Target system: Unraid, NVIDIA RTX 3090 (24 GB) + RTX 5060 Ti (16 GB), 48 GB RAM, 48 GB swap. Multi-GPU is mandatory.

## Goals and scope

- Small web UI inside the official `cuda13` image: one container, no second container, no Docker socket. Built with `FROM`, no Strata code changed. New Strata versions may change CLI details (section 15). License not checked; only matters if the image is distributed publicly.
- **Several models managed, only one loaded.** Load and unload only by click. No auto-load, no auto-swap, unless `ON_DEMAND=1` (section 16). Nothing loads at container start.
- Flow like llama-swap without automation: the container runs only the supervisor and the UI. Loading starts a Strata instance via `strata launch`; unloading ends it, and another model can follow without a container restart.
- **Per-model settings** live in `/config/models/<name>.toml`, separate from model data in `/data` (Unraid default `/mnt/user/appdata/strata-supervisor`), editable outside the container. TOML because Python's stdlib reads it (`tomllib`); files are flat, a small own writer saves them. On load they are translated into `strata launch` flags.
- **The supervisor's own settings** live in `/config/supervisor-settings/`, never beside the model configs (user, 2026-12-15: model configs stay independent of the supervisor's settings; no mount of their own, so the template and old installs need nothing). First file: `model-config-groups.toml` (until v1.2.2 `dashboard-model-groups.toml`; renamed by `migrations.py`; user, 2027-01-02, because the Model configs page shows them too), the groups of the configs (`web/dashboard_groups.py`: `[[group]]` tables with `name` and `configs`, names unique without regard to case, a config in at most one group, empty groups kept; written atomically with `PUID`/`PGID`; `GET`/`POST /api/dashboard-groups`, the page sends the whole list; deleting a config takes it out of its group). A file that cannot be read is shown as an error and left as it is. `last-seen-version` (the changelog popup) moved there from `/config` (until v1.2.2, `migrations.py`). Then one file per section of the Settings page: `dashboard.toml`, `disks.toml` (`web/settings.py`, section 7, "Settings page and disks").
- **Ownership in `/config`:** the container runs as root. `PUID`/`PGID` (default `99:100`, `nobody:users` as usual on Unraid) set the owner of every file and folder the supervisor creates in `/config`, with write permission for owner and group.
- **Ports via env vars:** `PORT` for the inference API (default `8080`, already in the image; passed as `--port "$PORT"`, the `strata` wrapper reads it too). `UI_PORT` for the web UI (default `8081`). In bridge mode `-p` decides the host port anyway; the vars matter for `--network host` or port clashes.
- **One port for web UI and API (v1.0.7, user's decision 2026-11-27):** the web UI passes every request under `/v1` on to `127.0.0.1:$PORT` (`web/proxy.py`), so mapping only `UI_PORT` is enough. Strata keeps listening on `PORT` as before; a host port mapped to it reaches Strata directly ("two ports"). The Unraid template has no "API port" entry any more: Unraid's template update (`DockerClient.php`, branch 7.3, it walks only the remote template's `Config` elements and adds or updates those) leaves an existing install's "API port" entry and its value in place, so old installs keep two ports; new installs get one, and a second one is added by hand (container port 8080). Read from the source, not yet seen on the server. An empty port value was rejected: Unraid then takes `Default`, and with that empty too it maps `-p ':8080/tcp'`, a random host port (`Helpers.php`, `xmlToCommand`). The proxy passes the request unchanged (Host, Origin, Authorization; only hop-by-hop headers dropped), so Strata checks it exactly like a direct call: its API key (header based, no trust in loopback; `serve/server.py` `_authorized`), its Host check (skipped with a key) and Origin rules. `ALLOWED_HOSTS` and the UI's Origin check do not apply to `/v1`. Answers without `Content-Length` (SSE) go back chunked, each piece flushed; when the client goes away, the upstream connection is closed so Strata stops. Nothing listening on `PORT` (a model starting) gives a 503 in the placeholder's error shape. Only `/v1` and below: Strata's own page and routes such as `/status` stay on `PORT`.
- **Placeholder on `PORT`** while no model serves: HTTP 503 with "No model loaded in Strata." in the JSON error format; `GET /v1/models` returns an empty list. Not a proxy itself, loads nothing (the web UI's `/v1` proxy reaches it like Strata). It releases the port before a load (`strata launch` treats a busy port as a conflict) and takes it back as soon as nothing listens, whether after unload, error or crash. The launch process ends when the model is ready while the server runs on in its own session (section 5, point 5), so a bind attempt is the test: it fails while Strata listens. No attempt while a launch runs or an unload is in progress; retries a few times if the port is still busy briefly; the UI shows an error if it never works. While loading, nothing answers on the port. Tested OK (section 13).
- Both cards are used, the second card's VRAM is needed.
- NVIDIA (`cuda13`) is the target. Since 2026-11-07 CI publishes every Strata flavor the UI can drive (section 14); AMD (`rocm-gfx110x`) is also the local test platform (7900 XTX). Flavor is a build ARG; the card query sits behind a small interface (`nvidia-smi` or `/sys/class/drm` + KFD); the rest of the code knows no vendor. AMD counts as tested on this one card only.
- Local tests with a real model only after the user's explicit OK: they take GPU, RAM and disk, and the desktop app must have no model loaded. Pick models via `--plan` first. Download each model once and reuse it.
- **RAM mode per model (decision 2026-11-03).** One choice per model, with a short UI text each, sorted from most to least RAM:

  | Mode | Flag | RAM need | UI text |
  | --- | --- | --- | --- |
  | Normal | none | most: all experts, also those on the cards (Q2_0: 34 GB per `MODELS.md`) | **Normal.** All experts stay in RAM, including those on the cards. Uses the most RAM. No reads from the SSD. |
  | Only what no card holds | `--set resident-experts` | much less: only experts not in VRAM | **Only what no card holds.** Experts kept on a graphics card are left out of RAM. Uses much less RAM. No reads from the SSD. |
  | RAM budget | `--resident-budget-gib N`, through a preset file (section 7, "Settings Strata drops") | at most N GiB | **RAM budget.** Keeps up to N GiB of experts in RAM and reads the rest from the SSD when needed. Can be slower. |
  | From the model files | `--set mmap-experts` | least fixed RAM; the kernel keeps what is free | **From the model files.** Reads experts straight from the model files. The system frees this RAM when other programs need it. Uses the least fixed RAM. Can be slower. |

  - Order of "only what no card holds" and "budget" depends on N, so the UI shows estimated GB, not just a rank.
  - The UI computes the estimate from expert size and VRAM. `gpu_fit.fit()` only fits "only what no card holds"; it underestimates Normal (section 10).
  - Speed of the modes is not measured on the server. Modes with SSD reads are marked "Can be slower".
  - Combining modes (e.g. `resident-experts` + budget) is unchecked; it is a single choice.
- No authentication for now, LAN only; can be added later (section 5, point 8).
- No specific target model. IQ3_S below is only a checked example.
- Language: everything in the repo is English.

### Settled at build start

- **API key (2026-11-04):** `API_KEY`, else `API_KEY_FILE`, else the key in `/data/state/api-key`, else a new one. Passed to every launch via `--api-key-env`, so it stays the same across model switches (without it Strata makes one key per preset). The UI shows it only on click.
- **Tuning:** not in the first version. Command-line starts skip it without `--tune`.
- **Leftovers after a hard kill:** after a kill or power loss `/data/state` may hold a `stale` state. The UI must not hang on it. Unchecked whether `strata launch --stop` or the next start cleans it. A start after a container restart still loads nothing.
- **Deleting models:** the Models page deletes folders (section 14).

## 1. Result

- The UI is buildable inside the official image: one container, own supervisor, no Docker socket, CLI wrapping over `strata launch`.
- RTX 3090 + RTX 5060 Ti is a supported combination per docs and code; both run with `cuda13`.
- The split runs in a container on Unraid (server test 2026-11-03, section 12).

## 2. Basis and limits of the analysis

- Read: Strata docs `DOCKER.md`, `TERMINAL_LAUNCH.md`, `MANAGEMENT_PROTOCOL.md` fully; `TERMINAL.md`, `MULTI_GPU.md`, `MODELS.md`, `MCP_SERVER.md`, `TERMINAL_QUALIFICATION.md` partly. Source at tag `v0.2.9`: `docker/entrypoint.sh`, `docker/strata-wrapper.sh`, `strata_cli/launch/cmd.py`, `runner.py`, `settings.py`, `params.py`, `strata_control/runtime.py`, `gpu_roles.py`, `setup.py`, `apps/host/server/gpu-roles.mjs`, `apps/host/src/lib/gpu-roles.ts`, `apps/desktop/scripts/cards-e2e.mjs` (large files searched, not read fully). `docker/Dockerfile` and `docker/healthcheck.sh` from `master`. Image config of `0.2.9-cuda13` from the registry.
- Docs were loaded from `master`, not `v0.2.9`; they may differ slightly from the image. `entrypoint.sh` is identical on both. Docs still say `0.2.7`; current is `v0.2.9` (2026-10-31). Default branch is `main`.
- Of the desktop app's sliders only "Leave 20 %" is mapped (section 10).

## 3. Image facts

Registry config of `0.2.9-cuda13`: entrypoint `/usr/bin/tini -- /opt/strata/entrypoint.sh`, cmd `run`, healthcheck `/opt/strata/healthcheck.sh` (30 s interval, 8 s timeout, 2 h start period, 3 retries), port `8080/tcp`, volume `/data`, stop signal `SIGTERM`, about 785 MB compressed.

Env vars in the image:

```text
STRATA_COMPONENTS_DIR=/opt/strata/components
STRATA_INSTALL_DIR=/data/install
XDG_STATE_HOME=/data/state
XDG_CONFIG_HOME=/data/config
HOME=/data/home
PORT=8080
LANG=C.UTF-8
PYTHONUNBUFFERED=1
PYTHONNOUSERSITE=1
STRATA_IN_DOCKER=1
NVIDIA_VISIBLE_DEVICES=all
NVIDIA_DRIVER_CAPABILITIES=compute,utility
```

Paths:

- Terminal `/opt/strata/terminal/bin/strata`, Python 3.12 `/opt/strata/terminal/python/bin/python3`.
- Wrapper `/usr/local/bin/strata`: sets `STRATA_API_KEY` from `/data/state/api-key` and `STRATA_URL` from `PORT`.
- Models `/data/Strata-data/models` (not `/data` directly), packs `/data/Strata-data/packs`, draft layer `/data/Strata-data/mtp`.
- Run configs and logs `/data/install`; state, presets, tuning, key `/data/state`.

The container runs as root (a known limit per Strata's docs).

## 4. Image behavior

### What the official entrypoint does

It `exec`s other commands right away, so its parts cannot be reused. The supervisor repeats:

1. Create `/data/state`, `/data/home`, `/data/install`, `/data/Strata-data`.
2. (Dropped with Strata 0.2.16.) Up to 0.2.13 the entrypoint linked `/data/install/third_party/llama.cpp` to `/opt/strata/seed/third_party/llama.cpp`. Since 0.2.16 Strata needs no llama.cpp (gguf-py ships in `/opt/strata/terminal/third_party/strata-gguf-py`), the image has no `/opt/strata/seed`, and the supervisor no longer creates the link. An old link in an existing `/data` is left in place; nothing reads it.
3. Delete run configs (`/data/install/strata-*.json`) that point to missing paths under `/opt/strata/components/` (e.g. after an engine update). Model files stay. Each gets a `Strata Supervisor info:` note on the Hardware page that stands only while the file is missing: `Report.current_notes()` drops it once Strata wrote the file again at that model's next load (user, 2026-12-18: a message goes once it no longer applies). The other start notes stay until the next container start.
4. Check the engine: `strata components engine --output json` must report `"usable": true`.
5. Check that `/dev/nvidia[0-9]*` exists.
6. Read the key from `API_KEY` or `API_KEY_FILE`, pass it via `--api-key-env STRATA_LAUNCH_KEY` (keeps it out of the process list).
7. After start, write the key with mode 0600 to `/data/state/api-key` (`strata launch --show-key --preset NAME`).
8. Fixed flags: `launch --no-tui --access lan --port "$PORT" --data-dir /data/Strata-data`.

Added by the supervisor (not in the entrypoint, 2026-12-13): after step 3, for every Strata runtime state file `/data/state/strata/runtime/launch-<config>.json` left behind, `strata runtime cleanup --profile launch-<config>`, then `strata runtime status` for the same profile. Such a file is left when the container was killed with a model loaded (SIGKILL, power loss, crash; an Unload or a normal `docker stop` removes it); `runtime status` then says `stale` / `owner_host_lost` until the profile's next start, which the page showed as a red banner while that config loaded. At container start nothing runs (no model is ever loaded on its own), so every such file is a rest. Strata's `cleanup()` (`strata_control/runtime.py`, `_recover_stale()`) clears it only when the owner's lease and the recorded engine (PID and start time) are gone; the supervisor deletes nothing itself. `stopped` afterwards: a `Strata Supervisor info:` note (log, Hardware page); anything else: a warning with Strata's error and `next_action` behind `Strata error:`, loading stays allowed (`host/startup.py` `_clear_lost_runtimes()`).

Optional: warnings for missing AVX2, short API key, `/data` not a volume. The memory-limit warning is dropped (a RAM limit is wanted, see "Container requirements"); the UI shows the limit instead. Migration from the 0.1.x layout and the `/data/models` guard are not needed.

Env var to flag mapping: `MODEL`/`FAMILY` → `--model`/`--family`, `MODEL_PATH` → `--model-path`, `CONTEXT` → `--context`, `PARALLEL` → `--parallel`, `KV` → `--kv`, `VISION` → `--vision`, `GPU`/`GPUS` → `--gpu`, `GPU_ROLES` → `--gpu-roles`, `TUNE`/`RETUNE`/`TUNE_ALLOW_SMALL` → `--tune` (once)/`--tune-allow-small`, `STRATA_SET` → one `--set` per entry, `PRESET` → `--preset` and `--save-preset`. `GPU_ROLES` and `GPU`/`GPUS` exclude each other.

### Does `strata launch --stop` end the container?

No, only the model. In the original, the entrypoint's watchdog loop (three failed status checks, 10 s apart) ends the container; we have no such loop. From `_stop_all` in `cmd.py`: without `--preset` it stops all `launch-*` profiles; it acts on `ready`, `starting`, `failed`, `stale`; exit code is always 0, even on failure (check status instead); internal timeout 180 s, but Unraid kills after `DOCKER_TIMEOUT` (10 s).

### Download-only command?

`strata launch` has none. The internal `setup.py` has `--yes --no-start` ("install only, do not start the model"), called that way by `runner.py`; undocumented, may change. `STRATA_CONTROL_INSTALL=1` turns on control mode (also used by the Dockerfile). Used by the download queue since 2026-12-30 (section 7, "The download queue"); a normal load still downloads by itself. `strata downloads` (0.2.46) is no way for this: it only fetches what a folder with model files in it lacks. `strata launch --plan` (`--output json`) shows what would be downloaded. Interrupted downloads resume. Cancel during download: section 5, point 4.

### RAM and VRAM settings

All go through `--set KEY=VALUE`. `split_setting` accepts `prefill=65536`, `--prefill=65536` and `STRATA_*=1`; unknown names only warn.

| Setting | Meaning |
| --- | --- |
| `--vram-reserve-mib` | VRAM kept free for other programs |
| `--vram-reserve-later-mib` | separate reserve for later cards, default is `--vram-reserve-mib` |
| `--resident-experts` | low-RAM mode: experts on a card are left out of the RAM copy |
| `--resident-budget-gib` | RAM budget for experts, rest read from disk |
| `--mmap-experts` | map experts from the model files |
| `--expert-cache` | how many experts stay in VRAM |
| `--kv-resident` | how much KV cache stays in VRAM |
| `--pcie-frac` | share of the PCIe link for expert transfers |
| `--adapt-every` | how often the engine re-picks VRAM experts |
| `--prefill` | prompt tokens per pass |

`--low-ram` is not a `launch` flag (only `setup.py` from a source checkout). The engine `--help` omits several of these flags, but the binary contains all strings (section 11).

### Management bridge or MCP instead of CLI wrapping?

No. The management bridge (`python -m strata_control.management`) is a one-shot stdin/stdout process, no HTTP; per its docs no streaming, no recovery when start/stop/restart end unclear, needs qualification before production; mutating actions need plan + execute. MCP (`tools/strata_mcp.py`, in the image) is stdio for AI clients, has `strata_install` with progress and `strata_stop` via `POST /unload`, but does not fit the `strata launch` lifecycle.

### Container requirements

- Confirmed: `--ulimit memlock=-1:-1`, `--shm-size 2g`.
- **No `--stop-timeout 120` (2026-11-03).** Unraid 7.3 ignores it: WebUI stop sends `POST /containers/<id>/stop?t=<DOCKER_TIMEOUT>` (`stopContainer()` in `DockerClient.php`); array stop and shutdown run `docker stop --time=${DOCKER_TIMEOUT:-10}` (`rc.docker`). `DOCKER_TIMEOUT` is global, default 10 (*Settings → Docker → "Docker Stop Timeout"*). Only `restartContainer()` sends no time.
- **Decision:** `DOCKER_TIMEOUT` stays at 10 s. On UPS switch-over the server must shut down fast; a hard kill of Strata is fine (model files are read-only, kernel frees VRAM/RAM, downloads resume). Strata stopped in 4.4 s on the server (section 12).
- **RAM limit:** host RAM was about 95 % used in the server test (section 12), so the container gets a RAM limit. User's decision for the server: `--memory 25g --memory-swap -1`, no `--ulimit memlock` (`DESIGN.md` section 4). The template sets no limit by default. Interaction of the limit with `memlock` is open (section 9). With per-model RAM modes, swap is only a fallback.

## 5. Rules for driving `strata launch`

Things where the obvious approach is wrong. Code comments refer to these numbers.

1. **Use `launch`, not the runtime host path.** `launch` itself uses `strata_control.runtime` internally; the official entrypoint goes this way too.
2. **Roles, not GPU checkboxes.** Per card `main`, `helper` or `off` via `--gpu-roles`, never `--gpu` (two exceptions, section 6: Hy4.1-Flash, and NemoChonk with several requests at once). Sources disagree on `--gpu` (entrypoint says first setup only and deletes differing configs; `runner.py` writes cards per launch). `--gpu-roles` is written on every start.
3. **Verify `--stop`.** Exit code 0 means nothing; poll the state (point 5). Only `stopped` counts as unloaded. The supervisor's stop budget stays under the 10 s of `DOCKER_TIMEOUT` (8 s).
4. **Cancel during download or load.** `--stop` alone is not enough. The original sends SIGINT to the launch process, waits up to 30 s, sends SIGTERM, then runs `--stop`. 30 s is too long under Unraid; the supervisor uses shorter waits. SIGINT must not be ignored in the child (the original needs a Python detour because `sh` ignores SIGINT for background jobs).
   - **Process group (2026-11-04, `runner.py` `run()`/`_spawn()`):** `setup.py` does the download as a child of the launch, same process group. On SIGINT the launch does not end it (`_stop_children()` runs only on `Cancelled`/`LaunchError`). So the launch runs in its own session and SIGINT, SIGTERM, finally SIGKILL go to the whole group. The Strata server has its own session and is not affected. Verified locally (section 13).
5. **Model state only from status.** The server runs on in its own session (`start_new_session=True` in `runtime.py`) after the launch ends, so a PID says nothing. States: `ready`, `starting`, `failed`, `stale`, `stopped`.
   - `launch --status --output json` is not enough: with a running model a plain-text line per model follows the JSON on stdout (`cmd.py`, `_say`), so `json.loads(stdout)` fails. If used, read only the first line.
   - An empty list proves no stop: `running_launches()` shows only `ready` and `starting`. Per profile use `strata runtime status --profile launch-<name> --output json`. Only `stopped` is unloaded; any other state blocks a model switch and is shown.
   - Output (`runtime.py`, `v0.2.9`): always `ok`, `profile`, `state`, `host_pid`, `owner_id`, `child_pid`, `profile_revision`, `shutdown_timeout`; depending on state `phase`, `error`, `exit_code`, `engine_exit_code`, `log_tail`, `instance_id`, `model_state`. `stopped`: no process, `"ok": true`. `starting`: `phase` is `loading`, `verifying_generation` or `ready_file_not_matched`. `ready`: probe answer succeeded. `failed`: process ended, start or probe error. `stale`: control process gone, `"ok": false`, `"error": "owner_host_lost"`, exit code 6.
   - **Trap:** a profile without a state file reports `stopped`, not "not found". A wrong profile name looks like a clean stop. The UI only queries names it assigned itself. An invalid name raises `ProfileError("runtime commands require a saved profile name")`.
   - Per `TERMINAL.md` it reports the last successful start or check, not live engine health; `strata runtime verify` does a fresh check.
   - CLI wrapping (`strata_cli/cli.py`, `_runtime()`): one JSON line `{"schema_version": 1, ...}` with the `runtime.status()` fields flat beside it, no plain text after.
   - **Launch result:** with `--output json` a launch can exit 0 with `"serving": false`, `engine_problem` and `message`. Exit 0 does not mean a model runs. "Downloading" and "loading" come from the running launch process and its output.
6. **Config files are authoritative (user's decision).** The per-model files in `/config` decide. The UI also passes `--save-preset <name>` with a fixed name per model so profile `launch-<name>` and tuning results persist. Native presets live in `launch-presets/` next to the profile folder; the UI never reads them and never passes `--preset NAME` (that loads old `extra` settings and lays new `--set` values over them, so a setting deleted from the file would survive). `--save-preset NAME` alone loads nothing old (`settings_from_args()`). Unchecked: whether tuning results survive, and how existing run configs behave.
7. **Model path:** see section 3. Installed list: `strata models list --installed --output json`.
8. **Security (user's decision: no password for now, LAN only).** Model control and HTTP layer stay separate so a login can be added. Still required: start processes with argument lists only, never a shell; validate `--set` format (it sets arbitrary engine flags and `STRATA_*` vars); inference `API_KEY` at least 16 chars, separate from the UI, active with `--access lan`; against foreign websites: changes only via POST with JSON, `Origin` must match `Host`, optional allowed-hosts list against DNS rebinding (`ALLOWED_HOSTS`, default empty, recommended in template and guide); model names and paths must not leave the allowed directories, especially for delete (container runs as root).
9. **Tag:** base image `ghcr.io/niko1221/strata:<STRATA_VERSION>-<STRATA_FLAVOR>`, two build ARGs, defaults `0.2.9` and `cuda13`. The version is set only in the `Dockerfile`, for all flavors.
10. **Changing settings:** with `--no-tui` a launch refuses other settings while a model runs, and `--yes` never restarts. So stop, then start (or `--restart`). A different `--port` would start a second server next to it; the port stays fixed.
11. **Always pass `--vision` explicitly.** `launch` enables images by default when model and engine can; `DOCKER.md` says `VISION` defaults to `off`, but the entrypoint passes nothing when it is empty. Do not rely on a default.
12. **Own healthcheck.** The original probes `/v1/models` with the key and is dead without a model. Ours checks the UI port, no 2 h start period.
13. **Logs.** `strata_cli/logs.py` is "bounded request activity", probably no engine logs. The UI uses the launch output and the logs in `/data/install`. Engine log: `/data/state/strata/launch/<preset>.engine.log` (in the server test `docker.engine.log`); the split lines are there, not in `docker logs`.

## 6. Multi-GPU

### How the split works

Pipeline parallelism, not tensor parallelism. No NVLink or P2P needed; x4 and x1 slots work; mixed cards are intended. **Both cards compute** their own layers.

| Where | Holds | Does |
| --- | --- | --- |
| Helper | front layers, copy of dense weights, own KV cache for the full context, prompt buffer, experts of its layers | computes its layers; the first card runs the image reader by default |
| Main | back layers, same copies and buffers, experts of its layers, output head, draft layer (about 0.8 GB) | computes its layers, verifies draft predictions |
| RAM | expert arena, once for all cards | CPU pool computes experts that no card holds |

Decode runs the cards one after another per verify window (the faster waits for the slower). Prefill overlaps. The decode gain comes mostly from fewer CPU experts.

### Roles on the target system

- **3090 `main`, 5060 Ti `helper`.** Strata picks the faster card (SMs × max clock; within 5 % more memory wins). Engine log: 3090 82 SMs × 1.73 GHz vs 5060 Ti 36 SMs × 2.60 GHz; the server plan chose the 3090 as main.
- **Never hardcode card numbers;** they follow PCI order. The UI reads name and number from `nvidia-smi`.
- **Numbering (NVIDIA):** `--gpu-roles` uses `nvidia-smi` numbers (server: 0 = 3090, 1 = 5060 Ti). Inside the container the engine counts differently (CUDA0 = 5060 Ti, CUDA1 = 3090), roles still land right. The `strata launch` plan counts from 1 ("GPU 1 RTX 3090, GPU 2 RTX 5060 Ti"). The UI shows only `nvidia-smi` numbers and must not map `CUDA0`/`CUDA1` or "GPU 1"/"GPU 2" texts directly onto them.
- **Numbering (AMD, `setup.py` `amd_gpus()`, `v0.2.9`):** Strata reads the KFD topology `/sys/class/kfd/kfd/topology/nodes/<n>/properties` in node order, skips CPU nodes (`gfx_target_version` or `simd_count` 0), and counts GPU nodes. Neither `/sys/class/drm/card*` order nor PCI address. Integrated AMD GPUs get a number but are unsupported. Name and VRAM from `/sys/class/drm/renderD<drm_render_minor>/device`. Main PC: 7900 XTX is card 0, the Intel iGPU does not appear. `/sys/class/kfd` is visible in the ROCm container (section 13). Unchecked: whether `HIP_VISIBLE_DEVICES`/`ROCR_VISIBLE_DEVICES` shift numbers.
- Cards without a role are `off`. `cuda13` needs driver 580.65 or later.

### Limits and costs

- Each card holds the full-context KV cache and the dense weights, so the 16 GB card limits the useful context. Each extra card costs about 2 GB of buffers.
- `--vram-reserve-mib` applies to the first card (here the 5060 Ti), `--vram-reserve-later-mib` to later cards (here the 3090); label the fields with card names.
- `--resident-budget-gib` works in the split from engine 0.1.40. For UD models `setup.py` still recommends one card, and `--yes` without cards takes only one; always pass cards explicitly.
- Image reader runs on the CPU below 24 GB and on the card from 24 GB (about 1–1.4 GB VRAM). Effect when the 5060 Ti is first: open. `--vision gpu|cpu` decides.
- `--mtp off` saves about 1 GB VRAM but is slower.
- A slow extra card can slow a good pair down. The UI must make "3090 only" and "5060 Ti only" easy to compare.

### Qwen3.6-35B-A3B: an engine path of its own (Strata 0.2.17)

Family `qwen36` runs on its own engine `strata-q36` (`engine/src/qwen35/q36_engine.cu`), not the layer split. Found in the sources on 2026-11-20, then run locally on 2026-11-20 (`AI/HISTORY.md`):

- **One card.** `setup.py` `install_own_path`: "runs on one GPU so far". The engine sets no device itself and takes the first visible card. `serve/server.py` `child_env` sets `CUDA_VISIBLE_DEVICES`/`HIP_VISIBLE_DEVICES` from the roles' `gpu` list, helpers first and main last, so with a helper the engine ran on the helper (server: the 5060 Ti instead of the 3090) up to 0.2.44, and the form allowed only main and off.
- **Second card (Strata 0.2.45, CUDA only).** `apply_cards()` now puts the main card first for this engine and adds `--peer-device 1` when exactly two cards are on: the helper holds a second store of experts (`q36_engine.cu` `PeerTier`, 600 MiB kept free there), the RAM copy of all experts stays when not all fit on the main card. Form: `ENGINES.own` `oneCard`/`cardLimit` follow the backend, a new config starts on the main card (`startOneCard`), `ownPathEstimate` gives the helper's share as `onPeer`. Run on 2026-12-29 (3090 main, 5060 Ti helper): 125 of 256 experts per layer on the 3090, 131 on the 5060 Ti, none on the CPU; the helper serves writing only, prompts stream to the main card; slower than the 3090 alone (`AI/HISTORY.md`).
- **Skipped options.** In serve mode the engine skips every option it does not know, with the line `strata-q36: ignoring <opt> (not an option of this engine)`: `--kv`, `--resident-experts`, `--resident-budget-gib`, `--mmap-experts`, `--vram-reserve-mib`, `--vram-reserve-later-mib`. The plan accepts all of them without a warning (checked with `--plan` in the test container). The form does not send RAM mode and reserve for these rows. `--kv` is still passed (the form always sends it); it changes nothing.
- **Its own options** from the Advanced lines: `expert-vram=GiB` (since Strata 0.2.47 through a preset file, section 7, "Settings Strata drops") (the experts' share of the card; `setup.py` uses card − 3 GiB − reserve). It reaches the engine: `--set expert-vram=8` gave `--expert-vram 8` on its command line and 6.88 GiB of experts on the card instead of 11.79.
- **Memory** (`strata_control/own_path_fit.py`, catalog `context_fit`): the card holds `fixed_gb` (dense weights, buffers, staging, one session's state) plus `context × 47,104 B` per session; the experts get the rest. When not all fit, the engine keeps a copy of every expert in host memory, page-locked ("hybrid"). There are no RAM modes and no conversation cache in RAM (that is Flash-Next's engine, `generate.cpp`). The UI's estimate (`ownPathEstimate` in `js/estimate.js`) follows this; it takes `experts_gb` from the catalog (21.3 for UD-Q4_K_XL, the engine pinned 18.75 GiB), so it is on the safe side. `fixed_gb` is Strata's strict figure (Windows log); on Linux the card holds more experts than the estimate says.
- **Ornith-1.5-35B-A3B (Strata 0.2.23, #7134).** Family `ornith` in `OWN_PATH_FAMILIES`, arch `qwen35moe` like Qwen3.6, builds `Q4_K_M`, `Q5_K_M`, `Q6_K`, `Q8_0`. The probe marks it `own_path` (from `own_families()`), so the rules above apply without a name check; `runner.py` picks the `--kv` widths by arch, so `OWN_KV_FORMATS` has `ornith` with `fp16`/`fp8`. Not run.
- **Log lines** (`engine_report.py`, matched in the local run): `strata-q36: N sessions (--batch): X GiB of VRAM each`, `strata-q36: every routed expert in VRAM (X GiB)`, `strata-q36: hybrid experts: … in VRAM (X GiB), all Y GiB in pinned host memory`.

### Hy4-Flash and Inkling-2-Mini: engines of their own (Strata 0.2.18 and 0.2.19)

Two families with an engine program and `.strata` files of their own, not GGUF: Tencent Hy4-Flash (`hy4-flash`, 0.2.18, engine `strata-hy4`, shape `hy4`) and Inkling-2-Mini (`inkling-2-mini`, 0.2.19, engine `strata-inkling`, shape `inkling2`). Found in the sources of v0.2.19 on 2026-11-22 (`strata_control/hy4_family.py`, `hy4_fit.py`, `inkling_family.py`, `inkling_fit.py`, `setup.py` `install_hy4_flash`/`install_inkling2`, `tools/strata_mcp.py`, `strata_cli/launch/runner.py`). Local runs and the changes of each Strata version since: `AI/HISTORY.md`.

- **Listed.** `strata_mcp.py` puts them into `model_table()` and `own_families()` (keys `own_path`, plus `hy4` or `inkling`) once a download source is configured or the files are on disk. The image ships `data/hy4-sources.json` and `data/inkling-sources.json` (public Hugging Face repos `strata-engine/Hy4-Flash-Strata` and `strata-engine/Inkling-2-Mini-Strata`, checked: not private, not gated), so both are always listed. The probe sets `native` (`hy4`/`inkling`) and `own_path` false for them, so the Qwen3.6 rules do not apply.
- **Engines in the image.** The signed feed of v0.2.19 has `hy4` and `inkling2` shape packages for every flavor we build (`cuda12`, `cuda13`, `rx7900`, `rx9070`, `halo`); `tools/docker/fetch-engines.py` fetches them and the image copies them to `/opt/strata/components/shapes/`.
- **Files.** One folder per family, `models/<family>`, for every build (`strata_mcp.expected_files`, `Catalog.model_folder`); `model_files.py` finds it by the family name or a `.strata` file in it (an Inkling GGUF build with pictures off leaves only `.gguf` files there). Hy4-Flash: `Hy4-Flash-SQ-64/96/128.strata` (62.0/89.6/113.7 GB), the Engram file `Hy4-Flash-Engram-Q8.strata` (67.6 GB) that every build shares and the engine reads from the SSD while it answers, and `Hy4-Flash-Vision.strata` (0.9 GB). Inkling-2-Mini (since 0.2.23, owner decision 2026-11-26): Strata offers `SQ-20` (file `Inkling-2-Mini-SQv2-20.strata`), `SQ-15` (14.3 GB), `SQ-10` (10.5 GB), `GSQ-RCO-IQ3_S` (ISTA-DASLab, 11.4 GB) and `UD-Q4_K_XL`; the picture reader is `Inkling-2-Mini-Vision-v2.strata`, the drafter DFlash 2, `dflash2.safetensors` (Strata's pre-quantized copy, 0.55 GB) beside every build (`files_of(build, vision, drafter=True)`). The probe passes the file list (`files_of`, `size_of`); the Models page lists such folders file by file, and the download progress counts only this build's files.
- **Older Inkling builds and files (0.2.23).** The other nine Unsloth GGUF builds are `legacy_models`: `model_table()` lists one only while installed, with `offered: False` (probe `offered`; `strata launch` refused them until 0.2.42, probe `loadable`, section 7). The 0.2.22 `Inkling-2-Mini-Vision.strata` and `Inkling-2-Mini-SQ-20.strata` are still used where the file of the current name is missing (`VISION_FILES`, `model_file_in`; probe `old_files`, counted as used only then); a run config that uses one has `update_available` (`inkling_family.has_newer_file`; probe `update`, the update arrow, section 7). The old drafters `mtp.safetensors` and `dspark-Inkling-2-Mini-Q8_0.gguf` are no longer fetched or used (probe `retired_files`; the Models page marks them "old drafter, not used since Strata 0.2.23"). Without `dflash2.safetensors` the engine starts with `--draft off` (`inkling_kind.drafter_args`); `strata update` would fetch it, the supervisor never runs that.
- **Settings.** No RAM modes, VRAM reserve, draft layer or tuning (`runner.py` `is_native_strata_family`); `serve/hy4_kind.py`: the engine refuses flags it does not know, so `to_flags` leaves out RAM mode and reserve for these families. KV format: none for Hy4-Flash; Inkling-2-Mini `fp16`, `fp8`, and on CUDA `k8v8`, `k8v4` (`launch/settings.py` `inkling_kv_modes`; `safe_inkling_kv` turns those two into `fp8` on HIP/Metal/SYCL with a note), passed as `--kv` (`model_config.OWN_KV_FORMATS`, `""` = Strata's default `auto`: fp8 on NVIDIA, fp16 elsewhere). Pictures: `--vision on|off` (setup takes any word but no/none as on). Drafter: Hy4's DFly2 is inside the model file, on by default. Inkling's DFlash 2 defaults to `auto` (`inkling_family.default_drafting`): before the first start of a placement `runner.probe_drafting` starts the engine plain and drafting, decodes two prompts and keeps the drafter only at 1.10x or more (`strata_control/inkling_probe.py`, result saved in the run config; launch lines "Measuring whether drafting makes this model faster …", then "Drafting on|off: a 128-token probe …"); with the layers split over several CUDA cards the engine leaves it off (#6741). `strata launch --drafting off` switches it off for both (the form's "off"); the form's default reads "on (built into the model file)" for Hy4 and "Strata's choice (measured at the first start)" for Inkling (the `drafter` entries of `ENGINES` in `js/catalog.js`). `--draft on|off` (Inkling only) is not used. Parallel: Hy4 1 (`ensure_profile` sets none), Inkling 1 to 64. Contexts: Hy4 8K–128K (default 128K); Inkling up to 1M (Strata's own default 128K since 0.2.25, stepped down when it does not fit, `Catalog.inkling_context`; the UI always passes the config's `--context`).
- **Cards (0.2.20).** `--gpu-roles` gives `multi` as card numbers, helpers first and main last; `_multi_gpu_cards` turns them into card dicts (this fixed a 0.2.19 `AttributeError` with two or more NVIDIA cards, `AI/HISTORY.md`). Hy4-Flash: up to 4 cards on every backend (`[:4]`), `--layer-split auto` when `hy4_fit.should_layer_split` says so (unequal VRAM over 15 %, mixed archs, no NVLink: so always on our server), else expert parallel. Inkling-2-Mini: CUDA up to 4 cards with `--gpus N --layer-split auto` (`inkling_fit.multi_gpu_flags`); HIP and SYCL up to 2 with `--gpus 2`. With more cards the slice drops the last ones, which is the main card, so the form warns above the limit. With several cards setup passes no `--vram-experts-gb`/`--ram-experts-gb`; the engine places the experts itself. Before 0.2.20: Hy4 one card, Inkling `--gpus 2` on NVIDIA only. Not run with several cards (one card on the main PC; server untested).
- **Memory.** Strata's placement for this computer is in the catalog row (`hy4`/`inkling`: `placement` with `vram_gb`, `ram_gb`, `ssd_gb` of experts, `mode`: `full_vram`, `ram_vram_zero_ssd`, `near_resident_ssd`, `cross_tier_ssd`), at the default context with pictures on. The UI shows it and does not copy the rules (`nativeEstimate` in `js/estimate.js`). SQ-64 needs about 62 GB, so with `--memory 25g` most experts come from the SSD. The engines' memory log lines are not read yet (they are in the C++ sources, not looked at).

Reference numbers (none from this card pair): 2× 2080 Ti 22 GB decode 35.2 → 51.0 tok/s (+45 %), prompt 11.6K 672 → 908 tok/s; 5080 + 3090, Coder, 32K: decode about equal to the 5080 alone, best K=26 84/110 tok/s; 2× 3090 x16 + x4: K=31 114–119 tok/s, K=27 130–136 tok/s.

### Ling-3.2-Air and Qwen4-35B-A3B; Hy4-Flash GGUF builds (since Strata 0.2.25)

Found in the sources of the `0.2.27` image (Control 0.1.74.4) and the tag on 2026-12-05 (`strata_control/ling32_family.py`, `ling32_fit.py`, `qwen4_family.py`, `qwen4_fit.py`, `hy4_gguf.py`, `setup.py` `install_ling32_air`/`install_qwen4`/`install_qwen4_gguf`/`install_hy4_flash_gguf`, `tools/strata_mcp.py`, `strata_cli/launch/cmd.py`, `settings.py`, `runner.py`, `catalog.py`, `serve/server.py`; engine sources `engine/src/ling32/ling32_main.cpp`, `engine/src/q4lite/q4_main.cpp`).

- **Listed.** `own_families()` marks them `own_path` plus `ling32` or `qwen4`; `model_table()` rows carry the fit under the same key. The probe has both in `NATIVE_KINDS`, so the native rules apply (folder `models/<family>`, file lists, `own_path` false). Engines: `strata-ling32` (shape `ling32`); Qwen4 runs on Strata's main `strata` engine since 0.2.34 (before on `strata-q4-lite`, shape `q4_lite`).
- **Ling-3.2-Air** (`ling-3.2-air`, build `SQ-96`): `Ling-3.2-Air-SQ-96.strata` (86.8 GB), `…-Vision.strata` (0.9 GB), `…-MTP.strata` (1.0 GB). One card (its planner reads the biggest card), parallel 1 (`settings.max_parallel`), no `--kv` (runner passes it only to non-native families and Qwen4). Memory tiers A (all in VRAM), B (VRAM + RAM), C (also SSD); the fit row has `tier`, `placement` (GB) and `mode` (`cross_tier_ssd` for C). Contexts up to 256K. Strata fetches its model file in two parts (`….strata.part-01`, then `.part-02.part`), copies each finished part into `….strata.joining` and renames that at the end; its own progress line stays at 0 meanwhile, and `model_files.files_bytes` counts the finished parts or the copy, whichever is bigger, plus the running part. On a 24 GB card with 45 GB for the container it runs in tier C (0.2–0.3 tok/s from a USB SSD in the local run).
- **Qwen4-35B-A3B** (`qwen4-35b-a3b`), as of Strata 0.2.35. **Strata's own builds** `Compact`, `Balanced`, `Ultra` (`.strata`, up to 1M, `qwen4_fit.contexts_for`): `Compact` and `Balanced` have a v3 file since 0.2.30 under the same local name (Compact 15.3 GB, Balanced 24.9 GB; `MODEL_FILES`, v2 told apart by size and the `.done` SHA-256, `FILES_V2`, `generation_of`; an old v2 keeps working and gets `update_available`, "Qwen4 v3 update" below). Each comes with a PLE table (`…-PLE-Q4.gguf` 11.5 GB or `…-PLE-Q8_0.gguf` 21.8 GB, `--ple q4|q8`; Strata takes Q8 when the RAM holds it), `…-Vision.strata`, `…-MTP.strata` and, with Loop on, `…-Loop.safetensors` (0.15 GB); the probe passes `option_files` (both tables, the Loop file) so the download count and the Models page follow the config's `ple`/`loop`. Since 0.2.34 they run on Strata's main `strata` engine on every card (`strata-q4-lite` is gone): setup converts a build once into `models/qwen4-35b-a3b/main/<build lowercase>/` (`main_paths`, `MAIN_SUBDIR`: dense GGUF, `pack/`, profile, `mtp/rt`, `vision/`; probe `main_made`, listed with its build), and `strata launch` moves a run config still written for `strata-q4-lite` itself before it plans the start (`runner.py` `move_saved_tier()`; lines "Converting the model for the main engine …", "layer N done, … s", "Moved to the main engine."; a failed move stops the launch with Strata's line). Up to `MAIN_PARALLEL_MAX` (8) requests (`main_parallel_offered`; probe `parallel_max`); Strata's default is fitted to the card on NVIDIA and 1 on AMD, 1 with Loop on. Pictures where `vision_ready` (probe `reads_pictures`); on AMD the main engine reads them on the CPU on purpose (`qwen4_kind.amd_main_cpu_reader()`).
- **Qwen4 GGUF builds** (one request at a time, up to 1M): Unsloth's `UD-IQ3_XXS`, `UD-IQ4_XS`, `UD-Q4_K_M`, `UD-Q4_K_XL`, `UD-Q5_K_XL`, `UD-Q6_K_XL`, `UD-Q8_K_XL`; ISTA-DASLab's `GSQ-RCO-IQ2_S`, `-Q2_K_XL`, `-IQ3_XXS`, `-IQ3_S` (NVIDIA and AMD only, `gsq_hidden`; the draft layer is block 40 of shard 1) and the K-quants `GSQ-RCO-Q3_K_XXS`, `-Q3_K`, `-Q3_K_XL`, `-Q4_K_S` (`KQ_BUILDS`, public since 0.2.33, each with its own draft layer in its file); SC117's `GSQ-RCO-IQ2_S-abliterated` and `-IQ3_XXS-abliterated`; UkisAI's `UkisAI-GSQ-RCO-IQ2_S`, `-Q2_K_XL`, `-IQ3_XXS`, `-IQ3_S`, whose shard 1 is named `Swift-Qwen4-35B-A3B-GSQ-RCO-<quant>-00001-of-00002.gguf` without the build id (probe `build_files`: shard 1 of `gguf_files` for every GGUF build). Shard 1 is the build's own; shard 2 is the PLE table, shared by its type (`GGUF_PLE_SHARDS`: `IQ4_NL` = `…-UD-Q4_K_XL-00002-of-00002.gguf` for Q4_K_XL, IQ4_XS, IQ3_XXS; `Q5_1` = `…-UD-Q5_K_XL-00002…`; `Q8_0` = `…-UD-Q6_K_XL-00002…` for Q6, Q8 and the GSQ-RCO builds); `mmproj-…BF16.gguf` with pictures. A file one build lists goes to that build on the Models page, a file several list stays shared (`filesListedBy`). The K-quants and `GSQ-RCO-IQ3_S` take `--ple default|bf16` (0.2.32): setup then fetches `Qwen4-35B-A3B-ngram-BF16.gguf` (40.96 GB) in place of shard 2 and keeps the choice in the run config (`qwen4_ple`; `gguf_ple_options`, `ple_choice_words`, `gguf_ple_role`); the probe passes `ple_choices` per build and `option_files` with `replaces`. After the download setup makes the build's trunk view (`trunk40.gguf` for `UD-Q4_K_XL`, `trunk40-<build>.gguf` for the others, `gguf_trunk_view`), the draft layer folder (`mtp-rt`, `mtp-rt-blk40` for the builds with the draft layer in their own file, `gguf_mtp_rt_name`) and `expert-profile-40x256.bin` (`GGUF_PROFILE_FILE`); probe `gguf_made` (the trunk view goes with its build, the folder and the profile stay shared, the folder used only with MTP not off). The first load of a GGUF build takes several minutes. Setup stamps files it made with `<file>.prepared.json` (a folder keeps `.strata-prepared.json` inside, `prepared_files.stamp_path`); `model_files.MARK_SUFFIXES` treats it like `.done`.
- **Qwen4 fit row** (`strata_mcp.py` `qwen4_fit_row`): the files Strata fetches on this computer (`files`, `download_gb`), the whole build's need on the card and in RAM in GiB (`placement`, `mode` `resident`/`hybrid`/`unified`/`drive`), `backend`, `update_hint`, `dflash2_ready`, `dflash2_note`, `dflash2_hint`. The probe takes those files and that size, without the picture reader where `vision_ready` is false. KV: `int8` (default), `fp16`, `k8v4`, `q4_0`, and `fp8` on CUDA only (`KV_CHOICES`, `KV_BACKENDS`). One card (Strata fits it on the biggest card; `install_qwen4` mirrors the roles).
- **Qwen4 drafters.** The MTP sidecar (see "Drafter" below), or DFlash2 by name (`--drafting dflash2`, the form's "Drafter" field) where Strata's gate opens (`drafting.qwen4_arch_ok`: NVIDIA sm_75+ and Pascal/Volta, AMD by card class with its own window, Intel, Mac); the probe passes `dflash2` (from the fit row's `dflash2_ready`, else `qwen4_family.dflash2_ready`) and Strata's lines `dflash2_note` (why not here) and `dflash2_hint` (measured slower), shown unchanged under the field. Since 0.2.28 a start fetches no drafter nobody named (#7918, `runner.drafter_fetch_allowed`: only `--drafting mtp|dflash2` or `--mtp on`); a new download and the update arrow (it runs `setup.py` itself) still fetch it, and since 0.2.32 a missing Qwen4 draft layer is fetched at the load (`qwen4_mtp_repair`). When Qwen changes the MTP weights, a launch renews a draft layer that setup stamped (`runner.refresh_old_drafter`, `drafter_source.state()`); an unstamped one stays as it is.
- **Newer files of Unsloth's builds** (0.2.46, "Dynamic v3.5"). Eleven `UD-*` builds have a new shard 1 under the same name; `Q2_K_XL`, `Q3_K_XL` and `Q6_K` also have the same size. Strata accepts the earlier ones (`GGUF_SHARD1_ALT`, `gguf_shard1_pins()`), downloads nothing and sets no `update_available`. The probe gives `shard1_pins` (`{file, pins: [[bytes, SHA-256], …], newer}`, the one downloaded now first; `newer` is false for a build with a revision of its own: `UD-Q8_K_XL` stays on the earlier file until CUDA reads a BF16 head, and its other pin is the newer one). `model_files.older_revision()` tells an earlier file by the SHA-256 in its `.done` mark, else by the size; `api._with_revision()` then sets the row's `update` (also when Strata says "not installed": the start checks remove the run settings when an image brings another engine, and Strata counts a build as installed only with them), `_mark_updates()` the entry's (`revision: true`; user's decision 2026-12-30: it is a model update, so it looks like one).
  - **The update** (`api._update_revision()`): setup keeps an earlier file it finds, so `set_aside()` renames it to `<file>.before-update` (with its mark), and setup runs as for Inkling (`Launcher.install(what="revision", before, after)`). When setup has ended, however it ended, `settle_aside()` deletes the old file if the new one has a mark with a SHA-256 (Strata writes it only after the check), else it puts the old one back. The run counts as running until that is done, so no load can start between. A stop of the container in the middle is settled at the next start (`settle_all()`, `supervisor.py`). The `.part` stays; setup goes on from it only when it picks the same source again, else it drops it and starts anew (`setup.py` `_claim_part()`; run on 2026-12-30: Hugging Face, then ModelScope). Free space asked for: the new file, the trunk view (setup writes the new one beside the old) and 1 GiB.
  - Setup makes `trunk40-<build>.gguf` and the pack again by itself: their stamp holds the source's full SHA-256 (`prepared_files.source_identity()`).
  - **Progress:** `api._with_older_shard()` counts an earlier file that is whole with its own size, else "all files of this build" would stop short of 100 %.
- **Qwen4 v3 update** (0.2.30/0.2.31). Running setup again does not update a v2 file; Strata's way is `strata models update <build>|--config FILE [--check] --output jsonl` (`tier_update_cmd.py`; runs `setup.py --update-tier`; events `progress` `{step, done, total}`, `line` `{text}`, then `result` `{updated, needed, failed, rebuilt, route_changed, note, engine_failed}`; exit 0 also when the update failed). It installs a newer Qwen4 engine first when needed (`qwen4_update.engine_plan`), downloads v3 into `.v3-update` in the folder, checks it, swaps it in (v2 as `.v2-old` meanwhile) and deletes v2 last; a killed update is put back at the next check (`recover`). The probe passes `tier_update` `{file, new_bytes, hint}`; `api._mark_updates` marks that file (its name is also v3's, so not via `old_files`) with Strata's words from `screens.py` (`model_files.STRATA_TIER_UPDATE_TEXT`, without "Press u to update.") plus the hint, and ours (`SUPERVISOR_TIER_UPDATE_TEXT`); the arrow runs `Launcher.tier_update` (same rules and state as `install`, `install_state()["what"] == "tier"`), whose follower turns the events into log lines (one per 5 %) and the result into the error (Strata's `note`).
- **The Coder's drafter by name** (0.2.32, `drafting.NAMED_ONLY_FAMILIES`, `AUTO_DFLASH2_NAMED`): Auto starts DFlash2 on RTX 4090 (`sm_89`) and RTX 50 (`sm_120`), the draft layer elsewhere; `--drafting mtp|dflash2` by name. `model_config.DRAFTING_MODES` offers it to the Coder (`""`, `mtp`, `dflash2`) next to Qwen4's (`""`, `dflash2`); with the Coder's draft layer off (`mtp = "off"`) a drafter is refused.
- **Drafter.** Both have an MTP sidecar, switched with `--mtp auto|on|off` (`settings.MTP_MODES` gained `auto`; runner reads `s.mtp` for them, `--drafting` does not reach Ling; the image's runner also maps `--drafting off` to Qwen4's MTP). `to_flags` passes `--mtp` for them, `--drafting off` stays for Hy4-Flash and Inkling-2-Mini.
- **Options of their own** (`strata launch` flags; `model_config.FAMILY_OPTIONS`): Ling `--thinking on|off`, `--tier auto|A|B|C`, `--vram-budget-gib N`, `--ram-budget-gib N`, `--turbo-ssd`, `--expert-skip off|medium`, `--cpu-coexec N` (1–64); Qwen4 `--effort off|low|high|xhigh`, `--ple q4|q8` (`default|bf16` for the GGUF builds that offer it, 0.2.32), `--loop on|off`. Empty sends nothing (Strata's choice, for `--expert-skip` "as installed"). A value for another family is refused.
- **Hy4.1-Flash GGUF builds (0.2.43, more in 0.2.45)** (AngelSlim, `IQ2_CH`, `IQ2_AH`, `Q4_K_M`; `strata_control/hy4_gguf.py`, `hy4_flash.py`): two shards each, `Hy4.1-flash-<build>-0000N-of-00002.gguf`; shard 2 (Engram, 63.4 GB) is the same for every build; plus the drafter `Hy4.1-flash-DFly2.1-Q8_0.gguf` (0.9 GB) and the picture reader `mmproj-Hy4.1-flash-bf16.gguf` (1.0 GB). They replace the `.strata` builds `SQ-64/96/128` and the Hy4.0 GGUF builds `Q4_K_M_MTP_Q8_0`/`…_Prune25`; `data/hy4-sources.json` names no source any more, so the `SQ-*` builds are listed only while on disk (`offered` false). Listed for every card vendor (`hy4_gguf_visible`), not on a computer without a supported card (`STRATA_HY4_GGUF_SHOW=1` lists them there too).
  Supported since 2026-12-26 (probe field `hy41`; `mc.is_hy41()`: every version of the family but `SQ-*`). `IQ2_CH` run on an RX 7900 XTX on 2026-12-26 with Strata 0.2.44 and on 2026-12-29 with 0.2.45 (`AI/HISTORY.md`), and on NVIDIA on 2026-12-29 with 0.2.45, on one and on two cards; not run: the other builds, `--drafting mtp`, several requests and the own folder with real files. Our flags and own-folder handling were run through Strata's own parser, `defaults()` and `config()` in the 0.2.43 image, with tiny model files and a made-up card.
  - **Builds of 0.2.45.** ISTA-DASLab's `GSQ-RCO-IQ2_XXS`, `-IQ2_S`, `-Q2_K_XL`, `-Q3_K_S`: the model in one file (44 to 69 GB) plus the shared Engram table `Hy4.1-flash-Engram-BF16.gguf` (126.7 GB; alias `ngram.gguf`) and a drafter of their own name, `dfly-Hy4.1-flash-Q8_0.gguf`. Xylolabs' `IQ2_M`, `IQ3_XXS`, `IQ3_S`, `IQ4_XS`: two shards, their shard 2 is 35.6 GB. New picture reader for all: `mmproj-Hy4.1-flash-Q8_0.gguf` (0.8 GB); setup keeps `…-bf16.gguf` when it is there (probe `old_files`, `api._with_old_reader()`). `model_files.HY41_OWN_FILE` finds a build's pack by its own file, `own_models.HY41_COMPANION` knows the Engram names. None of the eight was downloaded or run.
  - **Load.** In 0.2.43 `strata launch --model IQ2_CH` refused to download ("… is a Hy4-Flash GGUF build: download it in the app (Models), or give its first file with …", `cmd.py`), so `api._hy41_launch()` gives the launch `--model-path <models/hy4-flash/…-00001-of-00002.gguf>` and, when a file this config needs is missing or half there, lets Strata's setup run first (`setup.py --yes --no-start --family hy4-flash --model B --vision yes|no [--mtp off] [--gpu N] --data-dir …`, `install_hy4_flash_gguf`: download, checks, pack `packs/hy4-flash-<build>`, run config). Both run as one process (`strata/setup_then_launch.py`), so output, state, progress and cancel are those of a launch. 0.2.45 would download by itself, but `build_config()` then calls `hy4_flash.defaults()` without the model's path, and with pictures on `vision_shard()` stops there; it also leaves most settings of the launch out (experts, KV format, context cache, parallel requests, drafter off). Both seen with Strata's own functions in the 0.2.45 image and placeholder files, so this stays. Setup rewrites its progress line all the time; `_follow()` keeps only the last one.
  - **Two programs (0.2.47, NVIDIA).** The engine package holds `strata-hy4` (Hy4.0's `.strata` builds) and `strata-hy4-gguf`. `hy4_flash.gguf_sibling_of()` should pick the second one, but the first carries a text that counts as the marker "gguf" (and "hip"), so a start took the wrong program and ended on two cards with "unknown arg --hy4-peer-device" (seen; one card not run). Fixed in 0.2.48 (run on two cards, 2026-12-31): `gguf_sibling_of()` takes the second one whenever it is there, so our `--engine-path` is gone.
  - **Engram table (0.2.47).** The GSQ-RCO builds take `Hy4.1-flash-Engram-IQ4_NL.gguf` (35.6 GB) in place of the BF16 table (126.7 GB): `hy4_engram` in the config, `--engram-quant` for setup, `option_files` (`bf16`, `iq4_nl`) for the sizes. With both on disk Strata takes BF16 (`hy4_gguf.find_local_engram()`), so `to_flags()` names the small one with `--engram`. Not downloaded, not run.
  - **Cards.** `hy4_flash.defaults()` refused `--gpu-roles` up to 0.2.46 (0.2.47 turns them into the same card list): the cards go as `--gpu N`, since 0.2.45 `--gpu N,M` with the main card first (`mc.cards_main_first()`), the one exception to rule 2 of section 5 (user, 2026-12-26). Two cards: both NVIDIA or both AMD, two at most (`--hy4-peer-device 1`, on AMD `--gpus 0,1`). Setup plans for one, so it gets the main card only. No roles: Strata takes the first card. Up to 0.2.46 Strata's server put the faster card last (`ordered_gpus()`), so the helper computed; fixed in 0.2.47, our `CUDA_VISIBLE_DEVICES` is gone. Run on 2026-12-29 and 2026-12-30 (`AI/HISTORY.md`); two AMD cards not.
  - **KV format.** The form's default is `""` (Strata's choice, no `--kv`): `hy4_flash.kv_format()` then takes int8 where the engine has it, else fp16. The AMD engine has int8 since 0.1.97 (Strata 0.2.45; start line `--kv q8`, run on 2026-12-29 on an RX 7900 XTX); 0.1.95 had none and refused `--kv int8` ("does not support Q8_0 KV"). We never pass `--preset`, so no earlier format stays. A new config starts with the engine's own first KV entry, for every family (`settings/run.js` `sync()`).
  - **Drafter tile.** `/metrics` says `engine.drafting` "off" while DFly2.1 runs (`engine.drafter` = "dfly2.1", drafted tokens 0; 0.2.44): `metrics._drafter_on()` and `draftingWord()` make it "no values delivered by Strata" unless the config turns drafting off.
  - **RAM.** The engine keeps the experts in RAM that are not fixed on the card, page-locked, up to a budget of its own; the rest stays on the SSD. In a container with a RAM limit the budget is the free part of the limit, and only the inactive file cache counts as free (`ram_budget_bytes()`): the active cache of models loaded before makes it smaller, a container restart clears that (`AI/HISTORY.md`). The first start also hashes shard 2 in full, later ones use a stamp.
  - **Settings.** `--kv int8|fp16`, `--context` up to 1M, `--vision on|gpu|cpu|off`, `--parallel` 1 to 16, `--drafting off|mtp` (default: DFly2.1 when its file is beside the model), `--resident-experts`/`--no-resident-experts`, `--expert-vram`, `--draft-tokens`; since 0.2.45 `--effort` (`hy4_flash.reasoning_level()`: off and high, for AngelSlim's builds also low and max; probe `effort_levels`) and `--kv-resident`. Engram table elsewhere: `--set engram=<file>`. Parked conversations go to `<data>/sessions/hy4-flash` (32 GiB at most; `--set session-cache-dir=off`). Two launch warnings from Hy4.0 are wrong here (parallel "is not used", "more than Hy4-Flash is set up for (128K)"); `launch_notes.py` says so under them.
  - **On disk.** `api._hy41_on_disk()` goes by the two shards. Strata goes by a run config, and `runner.ensure_model()` writes that as `strata-hy4-flash-q4_k_m.json` whichever build it starts.
  - **Own folder.** `own_models.hy41_first_shard()`: picture reader and drafter beside the shards are no second model, and Strata gets the first shard, because in a folder it counts the drafter as one (`multiple_model_groups`).
  - **Shared shard 2.** A second build gets it as a hard link, or a symlink where the disk has none (`hy4_gguf.deduplicate_shard2`); `model_files._keep_linked_builds()` moves the file to the link before its first name is deleted. Shard 1 takes the build's pack along.
  - **Speed health.** `strata launch --status --output json`, `running[].speed_health.summary`, asked once a minute while the live card is open (`api._speed_health()`).
  - Size: `IQ2_CH` is about 128 GB, setup wants about 40 GB more free, and Strata names 64 GB of RAM (it only warns with less).
- **`/metrics`** comes from Strata's Python server (`serve/server.py` `metrics()`), the same shape for every engine, so the dashboard needs nothing new; Ling adds `engine.ling32` (tier, experts per tier, lookahead hits).
- **Engine log lines** (`engine_report.py`): Ling prints its plan (Mode A/B/C), `tier store ready: X GiB on the card, Y GiB pinned, start-up fill Z s` and `MTP sidecar (--mtp-auto): loaded|not loaded …`; Qwen4's `.strata` builds on the main engine `expert cache N slots, X GiB of VRAM` and `Q4S page-locked tier: N experts (…), X GiB of RAM`; its GGUF builds the lines of Flash-Next's engine (`expert cache …`, `loaded X GiB at …`).

### NemoChonk-Nano-95B-A7B (Strata 0.2.35)

Mistral 5 NemoChonk-Nano-95B-A7B (95B, 7B active, 512 experts) on an engine program of its own, `strata-nemochonk`
(component shape `nemochonk`, Control 0.1.85, engine 0.1.85). Sources of the tag read: `strata_control/nemochonk_family.py`,
`nemochonk_fit.py`, `serve/nemochonk_kind.py`, `strata_cli/launch/runner.py`, `settings.py`, `cmd.py`, `catalog.py`,
`setup.py` (`install_nemochonk`), `tools/strata_mcp.py`.

- **Listed.** `own_families()` marks it `own_path` plus `nemochonk`; `model_table()` rows carry Strata's fit under the
  same key (`nemochonk_fit_row`: `placement` with `vram_gb`, `ram_gb`, `ssd_gb` in GiB for the whole build, `mode`
  `cross_tier_ssd` for tier C). The probe has `nemochonk` in `NATIVE_KINDS`, so the native rules apply. It is offered only
  where the feed has an engine for the backend (`nemochonk_family.SHIPPED_BACKENDS`, `engine_offered`): on Linux CUDA
  (`cuda13`, `cuda12`) and HIP for RX 7000 and RX 6000 (packages `hip-rx7900`, `hip-rx6000`), since 0.2.42 also RX 9000
  and Strix Halo (`hip-rx9070`, `hip-halo`; our `rocm-gfx120x` and `rocm-gfx1151`, not run). Since 0.2.36 the engine is in Strata's image
  (`/opt/strata/components/shapes/nemochonk/engine/0.1.87-…`, `tools/docker/fetch-engines.py`); a load fetches a
  newer one from the update feed itself (0.1.88 of the 0.2.36.1 hot fix, seen locally).
- **Files** (`models/nemochonk`, `nemochonk_family.FILES`): `NemoChonk-Nano-95B-A7B-Ultra.strata` (50.7 GB),
  `…-Compact.strata` (38.2 GB), `…-Vision.strata` (1.7 GB, with pictures on), `…-DMTP5.strata` (1.1 GB, with the
  drafter on; `files_of(build, vision, dmtp5)`), the folder `tokenizer/`
  (`tekken.json`, `tokenizer.json`, chat template, about 55 MB, downloaded by setup) and `tokenizer-serve/` (made by the
  server at the first start, `SERVE_TOKENIZER_DIR`). Probe: `files` the build and the picture reader, `option_files`
  `{"dmtp5": …}`, `shared_dirs` the two tokenizer folders (the Models page counts them as used by every NemoChonk
  config).
- **ISTA-DASLab's GGUF builds (0.2.42).** `GSQ-RCO-IQ3_S` (40.0 GB, Strata's recommendation), `-IQ3_XXS` (37.0),
  `-IQ2_S` (34.1), `-IQ2_XS` (31.1), `-IQ2_XXS` (28.1), files `NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-<quant>.gguf`
  (`nemochonk_family.GSQRCO_MODEL_FILES`), on the same ncx engine; DMTP5, picture reader and tokenizer are shared with
  the `.strata` builds, the picture reader's default place too (`GSQRCO_VISION_GPU_MIN_GIB`, 40; since 0.2.45 24, since 0.2.47 0: always the card). Named "GSQ-RCO · IQ3_S"
  like the app (`nemochonkVersionLabel()`, `plainLabel()`). Read, not run: `runner.apply_nemochonk_choices()` and
  `derive_config()` still ask for `.strata` and so add the old community flags (`--mmproj`, `--mtp-dir`, `--elastic`);
  ncx skips flags it does not know, and `_pack_keys()` sets `--dmtp5` and `--vision` from the run config.
- **Drafter tile.** `/metrics` says `off` also while the engine drafts (`drafting.engine_info()` looks for `--draft` and
  `--mtp`, the engine gets `--dmtp5`) and counts no drafted tokens (seen in 0.2.42). `draftingWord()` (`js/drafter.js`)
  ignores the word when the engine itself says that it drafts (`engine.nemochonk.drafting.on`, passed on as `drafter_on`
  by `metrics.py`); the tile then says "no values delivered by Strata". The file on disk proves nothing: Strata's choice
  can start without it.
- **Drafter default (0.2.36).** DMTP5 is on by default on the cards whose engine drafts with it
  (`nemochonk_family.default_dmtp5`, `draft_arch`, `DRAFT_DEFAULT_MIN_VRAM_GIB`: e.g. Ampere and Ada from 24 GB,
  Blackwell and RDNA4 from 16 GB, RDNA3 from 20 GB, Strix Halo, DGX Spark, Arc B70, the Mac); setup then fetches the
  file at the install. `--mtp on` on another card is refused (`DRAFT_NOT_ON_THIS_CARD_WORDS`) and fetches nothing. A
  build installed by 0.2.35 has no DMTP5 file and starts without it, with Strata's line
  `DRAFT_NOT_DOWNLOADED_WORDS`, until `--mtp on`. The probe asks Strata for this computer (`nemochonk_drafting()`:
  `nemochonk_fit.default_drafting` and `drafts_here` with `Catalog.computer()`'s cards, as `runner.py`
  `nemochonk_dmtp5_default` does; the fit row's own `dmtp5` is planned without the card and is always off on a
  discrete card): row fields `dmtp5_default`, `dmtp5_possible`; `api.models()` adds `dmtp5_on_disk` (the file in the
  family folder). The form's and the overview's "Strata's choice" says on or off for this card, for an installed build
  by the file on disk ("off: its file is not downloaded, choose on" without it); the download count (`downloadGb()`, `api.nemochonk_drafts`) adds DMTP5 with `on` (where the card drafts) and
  with Strata's choice only for a build not installed yet; the Models page counts a DMTP5 file on disk as used by
  every NemoChonk config but `off`.
- **Launch.** `runner.apply_nemochonk_choices`: for our `.strata` builds the engine (`ncx`) takes `--ctx`,
  `--vision FILE --vision-mode cpu|gpu`, `--dmtp5 FILE`, `--peer-device N`, `--vram-gib`, `--ram-gib`; `--kv`, `--tier`
  and `--gpus` are dropped (ncx plans the cache, the tiers and the experts itself; `nemochonk_tier` is only a word in
  the run config). `--kv bf16|q8_0|q4_0` (`nemochonk_family.KV_FORMATS`, new in `settings.KV_MODES`) is for community
  GGUF files on the other engine path. The form: no KV format and no tier for the Strata builds
  (`model_config.OWN_KV_FORMATS` still accepts the three values), drafter `--mtp on|off` ("" = Strata's choice, off;
  `model_config.MTP_FLAG_FAMILIES`, no `auto`), `--effort off|low|high|xhigh` (Strata maps `xhigh` to the model's
  `max`, `nemochonk_family.REASONING_ALIASES`; `FAMILY_OPTIONS` shares `effort` with Qwen4, the form keeps one field
  per family), parallel 1 (`PARALLEL_MAX`). Pictures off, on, or on with the reader on the card or the CPU
  (`--vision gpu|cpu`; `model_config.READER_CHOICE_FAMILIES`, `readerChoice` in `js/catalog.js`; possible since 0.2.35,
  `vision_device()` "the person's word wins", offered since 2026-12-21: before, the form had the on/off rule of the
  other native families by mistake). With `on` Strata picks the device (0.2.36: `gpu` on a discrete card of 40 GB or
  more and on unified memory, else `cpu`, `VISION_GPU_MIN_GIB`; since 0.2.45 from 24 GB, since 0.2.47 on every card; new launcher flag `--vision-mode cpu|gpu`, an alias).
  Since 0.2.47 the reader is on the card only while it reads: about 1400 experts move to RAM and are back after 0.1 s (seen). Before,
  on the card it cost about 4 GiB of experts: the reader (1.68 GiB) and the room `nemochonk_kind` keeps free beside
  it (`DRAFT_HOLD_VISION_GIB`, 1.9 GiB; seen locally: 16.09 → 12.10 GiB of experts). Strata 0.2.36 no longer runs community GGUF files of the
  model (`GGUF_UNSUPPORTED_WORDS`). **KV formats since 0.2.47:** `apply_nemochonk_choices()` passes `--kv` on for Strata's own builds too:
  `bf16` (default), `q8_0`, `q4_0`, `fp8`; the form offers them. `fp8` needs an RTX 50, else the engine takes `q8_0` (seen on the 3090).
  `setup_flags()` leaves `fp8` out, as `runner.py` `setup_args()` does.
- **VRAM reserve ("GPU memory for other apps").** `serve/nemochonk_kind.memory_args` builds the memory flags at every
  start: `--ram-gib X` (the experts the card cannot hold, pinned in the RAM free at that moment less the profile's
  reserve, 2 GiB for "performance") and, only when the person set a VRAM reserve, `--vram-gib` (card less the reserve)
  and `--vram-gib1` for the second card. The reserve comes from `--vram-reserve-mib` among the person's own engine
  options, which `--set vram-reserve-mib=N` puts there (0.2.36: a drafting start also keeps 0.35 GiB free,
  `drafting_hold_gib`). So `to_flags()` passes the first card's reserve for NemoChonk
  (the form's first field, "GPU memory for other apps", one number for every card); without it the engine fills the
  card up to its own 0.375 GiB margin, also over what the desktop or other programs use.
- **Cards.** At most two (`nemochonk_fit.MAX_GPUS`; with more, `launch_plan` keeps the two with the most VRAM). Since
  0.2.36 the second card is used (`--peer-device`) only on CUDA and only when every expert fits in the two cards' VRAM
  (plan tier `vram`): ncx's peer mode has no pool and stopped (exit 6) or hung otherwise (#10329, #10433). Else Strata
  runs on the lead card (the stronger of an unequal pair, `asymmetric_pair()`) with the rest in RAM and warns. The
  engine's new `--peer-pool` (#10437) is not used by Strata's launcher. The form: card limit 2 with the usual warning,
  a note under the cards.
- **Two cards do not work in 0.2.42** (run on 2026-12-25, RTX 3090 = card 0, RTX 5060 Ti = card 1, `GSQ-RCO-IQ2_XXS`, 32K,
  pictures on). Strata plans both cards and passes `--peer-device 0`, the real number, where the engine wants the number
  among the visible cards; it answers "peer device 0 is not a second visible CUDA device" and runs on one card with all
  experts (22.5 GiB) pinned in RAM. `setup.py` corrects the number only without card roles, and Strata sets roles by
  itself too. Roles `0=main,1=helper`: the 5060 Ti alone, 74 to 84 tok/s; Strata's choice: the 5060 Ti alone (78) or, with
  an older run config, the 3090 alone (122); `0=main,1=off`: the 3090 alone, 124 tok/s, with and without the drafter. So a
  new config starts on the main card only (`startOneCard`); saved configs stay as they are. Strata's fit
  row plans two cards too (all in VRAM, about 3 GiB of RAM), so the probe asks the same planner again for the biggest
  card alone (`nemochonk_one_card_fit()`). **0.2.45** (2026-12-29, same cards, a fresh run config, `0=main,1=helper`): still
  `--peer-device 0` and "not a second visible CUDA device", but `apply_cards()` puts the main card first now, so the 3090 runs
  it alone (140 to 160 tok/s), the 5060 Ti stays empty.
- **Two cards since 0.2.49.** Setup writes the helper's number among the visible cards now, and `runner.apply_nemochonk_peer()` and
  `serve/nemochonk_kind._peer_pool_args()` put an old `--peer-device` in a saved run config right at every start, so our own correction
  (`api._nemochonk_peer()`, 0.2.47 and 0.2.48) is gone. From 36 GiB together on Strata uses both cards, with `--peer-pool` when not every
  expert fits. New configs start with both cards on. Two AMD cards: `--peer-pool` too (read, not run); Strata issue #12785 (nonsense text there)
  was closed with 0.2.49, so the form's warning is gone.
- **RAM limit for experts (0.2.49).** `nemochonk_ram_budget_gib` -> `--ram-budget-gib N` -> `nemochonk_ram_budget_gib` in the launch config;
  `memory_args()` takes the smaller of it and its own `--ram-gib`, so it can only lower the figure.
- **Several requests (0.2.48).** `PARALLEL_MAX` 4 on one NVIDIA card (`settings.check_parallel()`), with a growing context cache; no drafter, no parking, pictures run
  alone. Probe `parallel_max` (`nemochonk_parallel()`: 1 on AMD). `model_config` refuses it with two cards, `kv_grow` off or a `kv_resident` size. Setup gets
  `--parallel N` too and then leaves the DMTP5 file out; `--mtp on` is not passed then (`drafter_not_used()`), else `nemochonk_layer_needed()` runs setup at every load.
  **With a second card in the computer** Strata's `check_parallel()` refuses it ("supports up to 1 concurrent requests"): it counts every usable card and
  not the roles, a card on `off` too (Strata bug, run with its own function in the 0.2.48 image). So `to_flags()` gives `--gpu <main card>` in place of the roles
  (`one_card_requests()`), only for more than one request. The form (user, 2026-12-31) switches no card by itself: more than one request
  with more than one card in use (also Strata's choice) shows a yellow `Strata Supervisor warning:` at the top of section 2, the number is red and Save
  refuses, until the user lowers it or leaves one card on (`updateRequestsWarn()` in `js/settings/run.js`, engine flag `splitOneRequest`, Muse-Glimmer too).
  Run on 2026-12-31 with 2 and 4 requests (`AI/HISTORY.md`).
- **Said by name since 0.2.48.** Setup writes the KV format and the number of requests into the run config, and a launch that says nothing keeps them. So `to_flags()`
  always passes `--parallel 1` and `--kv auto` for Strata's choice; `auto` takes `--kv` out, and the engine picks (bf16, smaller under pressure). `--kv bf16` pins it.
- **RAM: least and full.** Strata's plan counts only the experts the card does not hold (`GSQ-RCO-IQ2_XXS` on 24 GB:
  7.1 GiB), but the engine keeps a copy of every expert in RAM as far as there is room (22.5 GiB; the same in the runs with
  0.2.35 and 0.2.36). The probe adds it as `ram_full_gb` (experts, embeddings, picture reader on the CPU), and the fit
  text and the memory card show both. The verdict follows Strata's figure.
- **Engine log lines.** The `engine started` line carries the final arguments (`--ram-gib`, `--vram-gib`; read as
  `native_ram_cap_gib` / `native_vram_cap_gib`, the right column of the memory card), and ncx prints
  `[ncx] experts: POOL N exact-size hot slots + 128 scratch x 3.19 MiB (16.73 GiB VRAM), pinned RAM 30.48 GiB, …`
  (`engine_report` `ncx_pool`) and `[ncx] PLAN: … = 23.61 GiB of budget 23.98 GiB`. `/metrics` has
  `engine.nemochonk` (tier, experts per tier); the dashboard reads the generic keys only.
- **Local run** (2026-12-19, RX 7900 XTX, `Compact`, details in `AI/HISTORY.md`): without a VRAM reserve the first start failed at the picture reader (`vision load: CUDA: out of memory`: ncx had planned 23.61 of 23.98 GiB while the desktop held about 0.9 GiB); with `vram_reserve_mib = 2048` it loaded with the reader on the card. Text answers right, 78 tok/s after two slow first requests.
- **Local run** (2026-12-21, Strata 0.2.36, same config: `Compact`, 32K, pictures on, drafter Strata's choice,
  `vram_reserve_mib = 2048`): Strata fetched engine 0.1.88 at the load, started without the drafter (the 0.2.35 install
  has no DMTP5 file; Strata's line said so), the picture reader on the CPU (`--vision-mode cpu`, 1.75 GiB RAM),
  16.09 GiB of experts on the card, ready after 148 s; container 33.9 GB. A picture request (red square, 128×128)
  answered right ("The picture shows a red square.", 78 tok/s): the 0.2.35 picture bug is fixed. With `vision = "gpu"`
  (same day): `--vision-mode gpu`, reader on the card (1.68 GiB), 12.10 GiB of experts, the picture answered right
  (75 tok/s).

### Muse-Glimmer 1.5 30B (Strata 0.2.38)

Meta Muse-Glimmer 1.5 30B, a dense model (52 layers, no experts) in `.gguf` files on an engine program of its own,
`strata-glimmer` (component shape `glimmer`, engine 0.1.90, in Strata's image under
`/opt/strata/components/shapes/glimmer`). Sources of the tag read: `strata_control/glimmer_family.py`, `glimmer_fit.py`,
`serve/muse_kind.py`, `serve/server_parts/engines.py`, `strata_cli/launch/runner.py`, `settings.py`, `setup.py`
(`install_glimmer`), `tools/strata_mcp.py` (`glimmer_fit_row`), and the engine (`engine/src/glimmer`).

- **Listed.** `own_families()` marks it `own_path` plus `glimmer`; the fit row is under the same key, in GiB for weights,
  drafter and picture reader, without the context cache. The probe has `glimmer` in `NATIVE_KINDS`. With two or more
  cards Strata's row plans two, each as big as the biggest (`glimmer_fit_row`); the probe asks `glimmer_fit.fit_row`
  again for the biggest card alone (`one_card_fit()`), because one card is our default. `mode` `hybrid_cpu_ffn`: the
  feed-forward part of some layers runs on the CPU from RAM (badge "partly on CPU"); `feasible` false: "too big".
- **Files** (`models/glimmer`): one `.gguf` per build, the shared picture reader `mmproj-…-Q8_0.gguf` (2.1 GB, with
  pictures on) and the drafter `dflash-…-Q4_K.gguf` (1.6 GB, `option_files.dflash`). The reader has `Q8_0`, a build's
  name, in its own, so the probe names each build's file (`build_files`) and the dashboard uses it (`ownFileNames()`).
  The tokenizer goes to `packs/<tag>/tokenizer`.
- **Download size.** Strata's progress line counts model and reader, not the drafter; the page's second bar ("all files
  of this build") covers it. Strata lists a build as installed while its run config is there, also after its files were
  deleted or a download was cancelled; `_runs_setup_again()` (`web/api.py`) sees that when a load starts, and the drafter
  is counted then too.
- **What a launch keeps.** Setup writes KV format, number of requests, drafter and reader place into the build's run
  config, and `strata launch` changes only what it is told (`runner.py`, the `glimmer` branch of the native choices).
  So `to_flags()` always passes `--kv` (`auto` for Strata's choice) and `--parallel` (1 for 0, Strata's
  `DEFAULT_PARALLEL`). The drafter has no word for "Strata's choice": after `off` it stays off until `on`; the same for
  the reader's place after `cpu` or `gpu`. The form's hints say so.
- **Cards.** The engine takes one or two (`--gpus 1|2`; the NVIDIA engine up to 8 since 0.2.49), splits the layers by VRAM and keeps the head and the drafter on
  the last visible card, which is the main one (helpers come first). With two the AMD engine refuses `--parallel` above 1, so the
  form and `to_flags()` do too; the NVIDIA engine answers them in lanes that share the weights since 0.2.49 (`glimmer_main.cpp`, `n_lanes`). A new config starts on the main card only (`startOneCard` in `js/catalog.js`).
- **Strata bug worked around (0.2.38).** `--gpus` is written by setup only (`launch_plan`), from the cards of the install;
  `runner.apply_cards()` changes the visible cards but not the argument. Installed on one card and launched on two, the
  engine takes the first visible card, the helper; installed on two and launched on one, it asks for two cards that are
  not there. `to_flags()` therefore passes `--set gpus=N` with the number of cards in the roles (nothing for Strata's
  choice). Checked in the image with Strata's own `derive_config()` and `muse_kind.engine_args()`, without a start: the
  argument is absent or wrong without it and right with it. `gpus` is not allowed in the free `--set` list for this family.
- **Options.** `--effort low|medium|high|xhigh` (default `xhigh`; Strata reads `off` as `low`, so it is not offered),
  `--mtp on|off` for the drafter, `--vision on|off|gpu|cpu`, contexts 4K to 1M, up to 64 requests. No RAM mode. VRAM
  reserve on NVIDIA since 0.2.49 (`--set vram-reserve-mib=N`, `serve/muse_kind.py` `vram_reserve_args()`; the AMD engine reads the flag and does nothing with it).
  Pictures on the card on every card since 0.2.49 (`VISION_GPU_MIN_GIB` 0).
- **Drafter tile.** Since 0.2.42 `/metrics` says `dflash2` when the engine got a drafter file (`--draft FILE.gguf`,
  `drafting.engine_info()`), else `off`; the tile shows the word as it is (before, it was always `off`).
- **Picture reader on AMD.** Since engine 0.1.91 (Strata 0.2.39) the HIP engine honours `--vision-mode` too
  (`glimmer_hip_engine.cu`, `vision_policy`, `set_use_gpu()`); in 0.2.38 it always loaded the reader into RAM.
- **Local run** (2026-12-22, Strata 0.2.38, RX 7900 XTX, `GSQ-RCO-IQ3_S`, 32K, pictures on, Strata's choice for the
  rest): download, cancel, resume, load, chat and unload through the web UI. 17.1 GB download with drafter; engine line
  with `--gpus 1`; `[glimmer] ready: … kv_global=fp16 … draft=1 … cpu_ffn=0/0`; 19.7 GiB VRAM used in all (about 2.4 GiB
  of it the desktop), 3.0 GiB container RAM. Text right (83 tok/s), picture right ("It is a red circle.", 84 tok/s);
  16 % of the drafted tokens kept. The engine ignores Strata's `--prompt-cache-spread` with a line in the log.
- **Picture on the AMD card** (2026-12-23, Strata 0.2.40, same card and config): `vision mmproj loaded on GPU`, picture
  right ("It is a red circle."), encoded in 5.8 s, answer 85 tok/s, 23.1 of 24.0 GiB VRAM in use with the desktop.
- **One request and `/metrics`** (2026-12-24, Strata 0.2.41, same config): with `--parallel 1` Strata no longer runs this engine
  over slots, so `live.running` and `live.parallel` are null (DeepSeek's too); the Queue tile then counts 1 while it reads or
  writes (`runningCount()`, `js/units.js`). Text and a wide picture right, 57 to 63 tok/s.
- Two cards are not run yet.

### DeepSeek-V4.1-Flash-1214 (since Strata 0.2.39)

A mixture-of-experts model (40 layers, 384 experts each) in split `.gguf` files on an engine program of its own,
`strata-dsv41` (component shape `dsv41`, engine 0.1.91). Family id `deepseek41`. 0.2.39 named files that are not on Hugging Face; 0.2.40
has the published ones, so older images cannot install it. Read in the tag v0.2.40: `dsv41_family.py`,
`dsv41_fit.py`, `serve/dsv41_kind.py`, `runner.py`, `setup.py` (`install_dsv41`), `strata_mcp.py`, `ds4_main.cpp`.

- **Listed.** `own_families()` marks it `own_path` plus `dsv41`; the fit row under that key is in GiB. `mode` `ssd_spill`:
  part of the experts is read from the SSD. `feasible` false: a card under 11.5 GiB. With several cards the row counts
  each as big as the biggest (`dsv41_fit_row`). `model_table()` leaves the row out of its answer in 0.2.40, so the
  probe asks `dsv41_fit_row()` itself (`own_fit()`).
- **Files** (`models/deepseek41`): five shards per build (`build_files`), shared the Engram table (110.6 GB), the drafter
  `dspark-…-MXFP4.gguf` (8.5 GB) and the picture reader `mmproj-…-Q8_0.gguf` (0.5 GB). `files_of()` takes its options by
  keyword only.
- **What `strata launch` does not pass on.** `runner.py` does not name this family among the native ones:
  `setup_args()` leaves out `--effort`, `--mtp` and `--parallel`, and `derive_config()` sets none of them. So the form
  offers no effort, and the drafter's file is always in the download size.
- **One request at a time.** Since Strata 0.2.41 the number in the launch profile reaches the engine
  (`dsv41_kind.engine_args()`, up to 8). Without `--parallel` the launch fills one in by the main card's VRAM
  (`settings.fit_parallel()`: 2 from 20 GB, 3 from 24, 4 from 32), while setup plans the memory for one. So `to_flags()`
  always passes `--parallel 1`, and the form offers no more.
- **Drafter off, pictures.** `--drafting off` works at the
  start (`dsv41_kind.engine_args()` turns it into `--dspark off`). `--vision gpu|cpu` would run setup at every load
  (`desc_matches()` compares it with `yes`), so pictures are on or off.
- **Strata bug worked around (0.2.40, still in 0.2.41).** `--gpus` stays as setup wrote it, like Muse-Glimmer's:
  `--set gpus=0,1,…` with one number per card in the roles, counted over the visible cards. The name is refused in the free
  `--set` list for this family. (0.2.40 also needed `--set prompt-cache-spread=off`; fixed in 0.2.41.)
- **Download progress.** `strata launch` writes its line only every 10 % when its output is no terminal (`cmd.py`
  `_printer()`), 22 GB here, so the bar stood at "0.0 of 223.5 GB". From 50 GB on `ownDownload()` (`js/model-state.js`)
  shows the Supervisor's own count for the whole download, for every family counted file by file (`exact` in
  `_download_size()`), also while Strata says "The model files are on this computer; checking them" but the Engram table
  still loads (`writing`: a `.part` file written in the last minute, `model_files.being_written()`). The Models page counts an unfinished file by what the disk holds (`_disk_bytes()`): its length has
  holes. Both seen in the first download (2026-12-23), as were cancel and resume.
- **Drafter tile.** `/metrics` says `off` (`drafting.engine_info()` looks for `--draft`, the engine gets `--dspark-gguf`),
  so `draftingWord()` (`js/drafter.js`) ignores the word for this family unless the config turns the drafter off.
- **Local run** (2026-12-23, RX 7900 XTX, `GSQ-RCO-IQ1_S`, 32K, pictures on, container 45 GiB, files on a USB SSD), all
  through the web UI: download 223.5 GB at about 42 MB/s, cancel and resume, start 2 min 14 s, chat, picture, unload.
  The first prompt (31 tokens, Strata's own check) read in 47 s; "Vienna" after 48 s (0.6 tok/s), the picture ("It is a
  solid red circle on a white background.") 26 tokens at 1.7 tok/s, encoded on the card in 0.1 s; 32 of 56 drafted tokens
  kept. Engine log: 15.21 GB of experts on the card, a RAM store of up to 35.6 GB, the rest read from the files; 24.0 GiB
  VRAM, 34 GiB container RAM and still growing, 0.4 GiB swap. The engine log's figures are not read into the memory table yet.
- **Local run with 0.2.41** (2026-12-24, same config): ready after 163 s, the engine line has neither `--prompt-cache-spread` nor
  `--parallel`, `--gpus 0`; "Vienna" at 0.5 tok/s, the picture described rightly.
- **Checked in the container before the load** (2026-12-23): list, form, Strata's plan and `strata launch --plan` (223.5 GB
  for `GSQ-RCO-IQ1_S`, both `--set` accepted). Strata's plan text says "Drafting: MTP" for it.

### Ling-3.2-Air: the picture reader's place (offered since Strata 0.2.38)

`--vision gpu|cpu` reaches the engine as `--vision-device` (`runner.py` `derive_config`, `setup.py`
`ling32_vision_choice`), so Ling is in `READER_CHOICE_FAMILIES`. Read in the sources of 0.2.38, not run:
- `on`: the engine's `vision_default_backend()`, the card from 24 GiB (`24 << 30` bytes) of the total the card reports,
  else the CPU. A 24 GB card that reports a little less gets the CPU.
- On the card: since 0.2.47 nothing is held back; for a picture some experts give way and come back after it (up to 0.2.46 1.6 GiB
  were held back, loaded at the first picture, freed after 120 s idle). On the CPU: about
  1 GiB RAM and `--vision-max-pixels 1000000`.
- Strata keeps both in the run config: a launch with `on` leaves `--vision-device` as it was, and one with `gpu` leaves
  the pixel limit setup wrote for the CPU (only `off` removes them). Passed on as it is; the user guide says so.

### How the desktop app does it

Same layer split as `strata launch`. The host lists cards and shows combinations with a recommendation (`gpu_options`, memory math in `strata_control/gpu_fit.py`); per card Main/Helper/Off (`GpuRoles.tsx`; shared test vectors `tests/data/gpu_roles_vectors.json`). It writes to the run config:

```json
{"gpu_roles": {"1": "main", "0": "helper"}, "gpu": [0, 1], "gpu_order": "as_given"}
```

`gpu` lists helpers first, main last. The server reads `gpu_roles`; if `gpu` differs after a hand edit, `gpu` wins and the log says so. Engine splits layers (`layer_split: auto`). `strata launch --gpu-roles` writes the same structure via `gpu_roles.mirror` (`runner.py`), so the UI never touches the run config. `gpu_roles.py`/`gpu_fit.py` are in the image but internal. The app is a Node host with web frontend; this UI stays a small Python server without Node. "Run multiple models" (one model per card) is out of scope.

## 7. Further notes

- **RAM need:** a model fits when RAM holds the experts plus about 10 GB (`MODELS.md`). With 48 GB only Q2_0 (34 GB experts) and IQ2_XS (35.5 GB) fit in Normal mode; IQ3_XXS (43 GB) and IQ3_S (50 GB) do not. Swap does not count.
- **IQ3_S / IQ3_XXS on the server:** possible via low-RAM mode. `setup.py` picks it when RAM < experts + 10 GB (`low_ram_needed`); `--resident-experts` then keeps only experts no card holds, also in the split from engine 0.1.40. Evidence: `MULTI_GPU.md` community report #1447, 2× 3090, 32 GB RAM, GSQ-RCO IQ3_S with `--resident-experts`: about 137 tok/s decode, 1,798 tok/s prefill.
- **Own estimate for IQ3_S** (formula from `low_ram_gpu_gb`/`low_ram_resident`, split as 38 GB effective VRAM, KV counted on both cards, int8, MTP on, no reserve; Strata itself counts the longer KV once, section 10):

  | Cards | Context | Experts in VRAM | Experts in RAM | RAM incl. 10 GB |
  | --- | ---: | ---: | ---: | ---: |
  | 3090 only | 32K | 18.0 GB | 32.0 GB | 42.0 GB |
  | 3090 only | 128K | 16.7 GB | 33.3 GB | 43.3 GB |
  | 3090 only | 512K | 11.3 GB | 38.7 GB | 48.7 GB |
  | Split | 32K | 32.0 GB | 18.0 GB | 28.0 GB |
  | Split | 128K | 29.3 GB | 20.7 GB | 30.7 GB |
  | Split | 512K | 18.5 GB | 31.5 GB | 41.5 GB |

  A VRAM reserve lowers these. KV at 512K int8 needs about 6.75 GB more per card than at 32K (`setup.py`), about 7.2 GiB total (app formula). Pinned RAM cannot be swapped, so swap does not rescue a tight run; the RAM limit only protects the host.
- **"Leave 20 % for my work" (desktop app, `apps/host/server/native-resources.mjs`):** profile `work` keeps a fifth of VRAM free on a card with display (at most 1536 MiB on cards up to 16 GB), 512 MiB on cards without display, and limits CPU workers. The UI maps this to the reserve fields.
- **Plan without loading:** `strata launch --plan --family qwen --model iq3_s --context 512k --gpu-roles 0=main,1=helper`. `qwen` is the ISTA-DASLab packs (`DOCKER.md`).
- **KV format** (`DETAILS.md`): `fp16` 2112 B/cell; `int8` (default) 1056 B; `k8v4` 816 B (−23 %, 8-bit keys, more precise than `q4_0` on long documents, prompts 2–5 % slower; 3090 Coder at 198K 99 vs 85 tok/s); `q4_0` 576 B (about half, about 4 % faster at 128K, perplexity on long documents 8–12 % worse, needle tests pass). KV per card at 512K: int8 about 7.2 GiB, k8v4 5.6, q4_0 4.0. For big contexts try `k8v4` first. The form offers all.
- **Strata's own web pages** (`--open` server page, browser monitor, desktop Node host) exist only while a server runs or only on loopback; none can load a model.
- **Disk for own GGUF files:** IQ3_XXS: shard 1 47 GB (RAM + VRAM), shard 2 29 GB (lookup table on SSD), about 76 GB. Draft layer 5.2 GB, image reader 0.9 GB.
- **Tuning:** skipped without `--tune`. Quick about 20 min, thorough up to 2 h; reused for identical settings.
- `strata update` is not the update path in the container; the engine belongs to the image.
- **Status sources:** `strata runtime status` (used), `strata status --json`, `strata monitor --once`, `/metrics`, `nvidia-smi`, `/proc/meminfo`. `GET /health` needs no key; everything else needs `Authorization: Bearer <key>`.

- **Strata's model list is cached** (`web/api.py` `_catalog_cache`, the probe takes about 0.5 s on the test SSD), without a timer (user's choice, 2026-12-13; before, 600 s): the list of builds comes from the image and Strata reads nothing online here (`strata_mcp.py` calls `feed_models_setup(fetch=False)`, the feed's cache file only), so only what is on disk changes, and that is read on events: at the first request after the container starts; when the page opens a view that shows what is on disk (Models page, config list, a new config, a config's Settings tab: `GET /api/models?fresh=1`; the two lists show at once with the list they have and are updated when the answer comes, `main.js` `FRESH_AFTER`; the forms wait for it, `FRESH_FIRST`, while the page before stays greyed with a turning ring from 150 ms on, `#view.waiting`); after a delete; after the update button's setup run; and after every `strata launch` that has ended (`_after_launch()`, in the status read that first reports the end, once per launch; also the trained contexts), because a load can download a model or write Strata's run settings again, and `installed` follows the run settings, not the files. A fresh read does not empty the cache first: `models(fresh=True)` calls `get(fresh=True)`, and `commands.Cached` hands the last valid value to every other request while it computes (one computation at a time; a fresh request takes another's result only if that began after it asked; `invalidate()` during a computation makes its result not valid). The dashboard's "not downloaded yet" uses the files only (`AI/DESIGN.md`). Free space is not polled either: it is read with the download figures while a launch runs (`status.model.download.free_bytes`, `shutil.disk_usage` of Strata's models folder) and shown as "Strata Supervisor info: x GB free on the data disk" under the download bars while the download runs and 15 s after the folder last grew (`freeSpace()`); before a download Strata checks the space itself. Files copied by hand are the user's to watch.

### Own GGUF folders: Strata says which model they are (2026-11-30)

- **Why:** the form used to guess family and version from the first file's header (name, repo URL, `general.file_type`). A header without a provider word but with "Flash Next" became family `qwen` (Strata's own GSQ-RCO packs). OrcaRouter's `Qwen3.8-Flash-Next-Uncensored-GGUF` `IQ3_XXS` (header name "Qwen3.8 Flash Next Abliterated") was therefore set to `qwen IQ3_XXS`; on the server Strata then failed while preparing it (`The model could not be installed. Command failed (exit 1): python3`, exit code 6).
- **Now:** choosing a folder calls `POST /api/own-models/identify` (`own_models.identify`, `web/api.py` `identify_own_model`): `strata launch --plan --output json --yes --model-path <folder>`, with no `--model` or `--family`. Strata picks both from the files; the form takes `plan.model.family` and `plan.model.model`. On `ok: false` it shows `error.message` unchanged (Strata's words, so a better text from Strata needs no change here) and leaves family and version empty for a choice by hand. No guessing from the header any more (user's decision). Only folders the list offers; one question at a time; the answer is kept per folder until a file's name, size or mtime changes; a timeout or crash is asked again.
- **Measured (Strata 0.2.22, 7900 XTX test container):** Orca `IQ3_XXS` (2 shards, 85.2 GB) → `ok: true`, `family: unsloth`, `model: UD-IQ3_XXS`, title "Qwen3.8-Flash-Next (Unsloth) UD-IQ3_XXS", exit 0, 1.0 s. Orca `Q3_K_S` → `ok: false`, `error.code: 5`, "These files cannot be used as they are (this is not a model size Strata knows). Choose the matching model in the list, or check that every shard is in the folder.", exit 5, 0.3 s. OrcaRouter `Inkling-2-Mini-abliterated-GGUF` `Mix-16G` (one 15.7 GB file, architecture `inkling2_loop`) → `ok: true`, `family: inkling-2-mini`, `model: SQ-15`, own files used in place, only the picture reader to download (skipped with vision off); loaded and three chats correct (container RAM 5.3 GB, 17 GB VRAM). Not tried: a foreign architecture, an incomplete shard set (the list greys those out anyway), a call while a model loads.
- **Orca `IQ3_XXS` as Unsloth `UD-IQ3_XXS`** loaded locally with "Only what no card holds" (details in `AI/HISTORY.md`). Strata's `docs/ORCA.md` documents another way (source checkout, `iq_pack.py --compat-bf16`, `serve/server.py`) because ordinary quantization also compresses projections Strata's kernels read as BF16; that conversion does not happen on the `strata launch` path, so the quality is not measured.

### Error and info messages: who reports it (2026-12-02)

User's rule, for every message from now on: the supervisor is a wrapper, so a message Strata wrote is passed on unchanged behind `Strata error:`; a problem of the supervisor itself behind `Strata Supervisor error:`. Every such message is also logged (`[X]`, `docker logs` and the Logs page). One module does both, `core/messages.py` (`strata_error`, `supervisor_error`, `maybe`); a message the page asks for every two seconds is logged once until it changes or goes away (`key`).

- **Strata's:** a failed `strata launch` (the launcher keeps its last `strata: …` line, `failure_message`, status `model.launch_error`; before, a refused launch showed nothing on the page, only in the log), the error of `strata runtime status` (`model.error`), a refused plan (`plan.error.message`, or the plan's raw output), the identify answer for an own GGUF folder, an unload that did not finish, the catalog probe's failure.
- **The supervisor's:** start checks (`checks.errors`), the card query, the API-port placeholder (also its 503 reply to clients, logged once), the proxy's own replies on `/v1`, every refusal of the web UI's API (`server._error`), unreadable config files, `/models` that cannot be read.
- Not tagged: a folder's reason in the GGUF list (a hint why it is greyed out), Strata's answers passed through the proxy to API clients (they are Strata's replies, not ours).
- **Info** works the same way (user, 2026-12-02): `Strata info:` for Strata's own words, `Strata Supervisor info:` for ours, logged with `[i]` (`strata_info`, `supervisor_info`). Used first for the update of old model files (next point). Hints the page writes itself (the "no longer offered" and "update available" texts in the model list) carry the prefix but are not logged, because only the browser has them.
- **Newer files of an installed build (Strata 0.2.23, Inkling-2-Mini).** A catalog row with `update` (Strata's `update_available`: the run config uses the 0.2.22 `SQ-20` or picture reader, `inkling_family.has_newer_file`) shows "update available" in the form, which leads to the Models page. There the old file (in the row's `old_files`, while the file of the current name is missing) gets an info box with Strata's text (`model_files.STRATA_UPDATE_TEXT`, copied from `strata_cli/launch/screens.py`: "A newer file of this model is available (re-run setup for it); …") and ours ("Update will re-run the setup for it."), and a green download button before the bin (`POST /api/model-files/update`, `api._mark_updates`). It runs Strata's setup for that build in the background (`Launcher.install`, only while nothing is loaded; loads and deletes wait for it); status `update_run` drives the top bar ("updating <file>") and the turning arrow; the setup's output is not on the Models page but on the Logs page in "Launch output" (`Launcher.output()`, `launch_label` "update of <file>"; user, 2026-12-02), a failure is a banner with Strata's `[X]` line, the end is logged; then Strata's list is read again. Strata's own way is `strata install -- --family F --model M --yes`, but in Strata's Docker image (0.2.24) that stops with "this folder has no installer (setup.py)": the image sets `STRATA_INSTALL_DIR=/data/install`, and `strata_cli/cli.py` `_install` looks for `setup.py` there instead of in `/opt/strata/terminal`. So the supervisor starts `/opt/strata/terminal/setup.py --yes --no-start --family F --model M --vision yes|no --data-dir /data/Strata-data` the way `strata launch` does (`runner.py`: `STRATA_CONTROL_INSTALL=1`, `STRATA_NEED_ENGINE=1`, `PYTHONNOUSERSITE=1`, `PYTHONPATH` and cwd the Terminal folder; user's decision 2026-12-02, checked at every Strata update, section 15). Since 2026-12-14 (user's wish) the entry shows a bar while its update runs: `update_run.progress` `{label, done, total}`, for setup from its last `<label>: x / y GB (p%)` line (`launcher.setup_progress()`; the pipe's universal newlines split setup's `\r` updates into lines), for `strata models update` from its `progress` events ("Checking the v3 file" after its `checking …` line). Strata drops the mark as soon as the newer file is on disk while setup still fetches the drafter or checks, so `model_files()` keeps the mark of the running entry (`_running_mark`) until the run ends. Qwen4 v2 → v3 uses the same arrow with `strata models update` (section 6, "Qwen4 v3 update").
- Strata 0.2.24 to 0.2.42 (fixed in 0.2.43, run on 2026-12-26: `UD-IQ1_S` loads and answers): `strata launch --model UD-IQ1_S --family inkling-2-mini` refused a build that is no longer offered ("There is no model called 'UD-IQ1_S'"), although `model_table()` lists it as installed (`Catalog.resolve` asks `own_size_names()`, which has no `legacy_models`). A Strata bug; the supervisor passes the message on (user's decision 2026-12-02: no workaround). Since 2026-12-13 the page tells such builds apart: the catalog probe asks `Catalog.resolve()` for every build with `offered: false` (field `loadable`; offered builds are not asked), and `offeredBadge()` (`js/model-state.js`) shows red "no longer offered, Strata cannot load it" for `loadable: false`, yellow "no longer offered by Strata" otherwise (Models page, dashboard, config list, form; the form's hint then says to pick another version).
- **Busy API port while Strata serves (2026-12-10).** After a launch `Launcher.tick()` tries every second to take the API port back for the placeholder, so it notices at once when the model is gone. While Strata's server holds the port that bind fails, as it should, but `Placeholder.try_hold()` set its `error`, and `api.status()` logged `Strata Supervisor error: Port … is busy (Address already in use).` once after every load (the page did not show it: `shell.js` shows the placeholder's error only with no model active). Now `api._placeholder_error()` leaves it out while the active model's runtime state is `ready`; in every other state a busy port is still reported (another program, or a server that did not go away). Not decided in `tick()`: `strata launch` ends with exit code 0 also when the model did not start (`"serving": false`), so only Strata's runtime state tells.
- **During an unload (2026-12-13).** While `strata launch --stop` ends the engine, `strata runtime status` answers for about half a second with exit code 3 and `{"ok": false, "error": {"code": 3, "message": "The helper program that runs this model stopped by itself, or does not answer."}}`, without `state`; the port is still held by the ending engine. Both are expected while the Supervisor itself unloads (`Launcher.busy`): `api._model_state()` logs Strata's message as `Strata error:` but leaves it out of `model.error`, and `_placeholder_error()` reports nothing while `busy` (the unload takes the port back when it is done; a port still busy afterwards is reported). Outside an unload the same answer is a red banner. The busy port is likewise not reported while a load runs (`launch_running`, or Strata's state `starting` for about a second after `strata launch` exits); after a load that did not reach `ready` it is. `parse_runtime_status()` passes Strata's `error.message` on unchanged; before, the page said `exit code 3: status output has no state`.

### Plain words under Strata's chat errors (2026-12-19)

The Chat tab shows an error of a request as Strata sent it (`Strata error: …`). For a Strata error that says little to
a person, `js/chat-errors.js` (`explainChatError()`) adds a second banner below it, `Strata Supervisor info: …`, in
plain words (user, 2026-12-19). Matched by Strata's wording, so the line never shows once Strata stops sending that
error; Strata's text is never changed, and clients of the API get only Strata's answer (the proxy does not touch it).
No entry at the moment: the only one, NemoChonk-Nano-95B-A7B's `image_token_count N placeholders vs M image tokens`
(Strata 0.2.35), went with Strata 0.2.36, which fixed it (`serve/nemochonk_images.py`; checked locally). Remove an
entry once Strata no longer sends that text.

### Plain words under Strata's launch output (2026-12-25)

The same for a line of `strata launch` (Logs page): `launch_notes.explain()` gives our `Strata Supervisor info: …` line,
`Launcher._follow()` puts it below Strata's. When the launch ended with that line, the note also stands under the red banner
(`Launcher.launch_note()`, status `launch_note`, `js/shell.js`; 2026-12-30). The entry for Qwen4 on AMD
(`hipMemCreate failed: out of memory`, Strata issue #12437) went with Strata 0.2.48: engine 0.1.100 still writes that line once, then takes the memory
in one block ("falling back to contiguous VRAM allocation") and has all 10240 experts of `Compact` on the card without our `--set vram-elastic=`
(run on 2026-12-31, RX 7900 XTX, pictures off), so `api._amd_elastic()` is gone too. `Balanced` and `Ultra` not run. "Growing context cache" = "off"
still sends `--set kv-grow=off` and `--set STRATA_HIP_VMM=0`: Strata's server puts `--kv-grow` back on AMD (`serve/qwen4_kind.py` `extra_args()`, read in
0.2.48); the engine then says "--kv-grow is off (HIP VMM unavailable on this platform)" and loads (run on 2026-12-30, 0.2.46 and 0.2.47). Three entries
for Hy4.1-Flash: Hy4.0's warnings (parallel requests, context over 128K) and, since 0.2.45, "--effort is for Qwen4-35B-A3B only". DeepSeek's wrong "Pictures could not be switched on"
is gone since 0.2.45 (run on 2026-12-29), and so is our line for it. One for Muse-Glimmer since 0.2.49: "This engine does not list
--gpus": the engine takes the number `to_flags()` sets, its `--help` only leaves it out (`params.check_name()`, seen).

### Strata's own files, put right before a call (Strata 0.2.49, 2027-01-02)

Two Strata bugs sit in files Strata keeps in its install folder (`STRATA_INSTALL_DIR`, `/data/install`); `strata/state_fixes.py` corrects the files.

- **The saved hardware** (`.strata-mcp/hardware-cache.json`, used for 24 h; Strata issue #13149). With the file `strata_mcp.py` `hardware()` answers from it
  and reads the cards again in a thread, which imports `setup.py`; whoever asks for the models meanwhile gets the built-in table of 6 families. Run in the
  0.2.49 image without a card: our probe of v1.2.2 failed 4 of 4 times with the file there (no list at all), the one of today gave all models 4 of 4 times;
  `strata launch --plan` was right 3 of 3 times. `forget_hardware()` deletes the file before every call that lists or starts models (probe, `models list`, own
  folders, plan, load), and the probe imports `setup.py` first and reads the cards fresh. That also keeps old cards and an old free-RAM figure out.
- **Inkling-2-Mini's pictures.** Setup without pictures writes `"ui_vision_enabled": false` into the build's run config, `carry_over()` keeps it when setup
  runs again with pictures (it clears it for Muse-Glimmer and DeepSeek only), and `vision_policy()` then starts the server without the reader (run with
  Strata's own functions). `let_inkling_read_pictures()` takes the key out before a load with pictures (`api._before_load()`).

### Two NVIDIA cards together: `--tp` (Strata 0.2.49)

`strata launch --tp auto|on|off` for Qwen4, NemoChonk and Muse-Glimmer (`runner._tp_engine_value()`: `2`/`1`, Muse-Glimmer `1`/`0`); our option `tp` (`""`, `on`, `off`), NVIDIA only:
the form hides it elsewhere and `to_flags()` leaves it out. Without it: Qwen4 on two equal cards with a direct link (`tp2_auto_eligible()`), Muse-Glimmer on two equal
RTX 50 cards, NemoChonk not (Strata passes `--peer-device`). `on` needs exactly two cards and one request, and no Loop (`_validate()`); Qwen4 then also gets `--parallel 1`,
because Strata may choose more, and the form lets it have a second card (`ctx.tensorParallel()`, `js/settings/cards.js`). NemoChonk skips it with pictures on or unequal
cards and uses the second card for experts. A `tp=` line under Advanced from before keeps working and wins. Run on 2027-01-02 on two unequal cards (RTX 3090 + 5060 Ti): Muse-Glimmer ("loaded TP=2 sharded weights across 2 GPUs") and Qwen4 `Compact`
with `on`; two equal cards are not there. Taken off again, nothing of it stays in the start line.

### Settings Strata drops (Strata 0.2.47, 2026-12-30)

Since 0.2.47 `strata launch` compares every `--set` name with the flags in the engine's `--help` (`settings.py` `split_set_flags()`,
`runner.py` `_set_flag_surface()`), leaves unknown ones out and starts the model without them, with one warning line. The help of the main
engine lacks `--resident-budget-gib` and `--expert-vram`, although the engines take both, so the RAM budget and Qwen3.6's `expert-vram`
were lost (run with Strata's own functions and the engines of the image). Engines whose help lists no flags line by line are not checked
(NemoChonk, Muse-Glimmer, DeepSeek, Hy4.1-Flash, Ling), and `STRATA_*` variables never are.

- **Workaround:** only names given with `--set` are checked, those of a preset are not. `model_config.preset_extra()` names these flags,
  `Launcher._write_extra()` writes them to `launch-presets/strata-supervisor-extra-settings.json` (a plan: `…-plan-settings.json`) right
  before the start, `--preset` names the file, and it is removed after the launch. Cannot be written: the load is refused. Saved configs
  need no change. Run with Strata's own functions: both flags are in the engine's arguments. 0.2.49: both still missing in the main engine's flag list (`params.flag_list()`, run).
- **Whatever else Strata drops** (a typing error under Advanced, a flag of a later version) stands as a yellow banner on every page until
  the unload: Strata's sentence, ours, and "Open settings" (`launch_notes.dropped_line()`, `dropped_note()`, status `dropped`, `js/shell.js`).

### Parked conversations (2026-12-29)

`model_files.parked()` lists what an engine keeps of earlier chats on the SSD, per family (`PARKED_DIRS`), for the Models page and the dashboard
(`js/parked.js`): Hy4.1-Flash `sessions/hy4-flash` (0.2.45) and Qwen4-35B-A3B `conversation-spill/fp-<model>` (0.2.47, `--conversation-spill-persist`;
one card only, up to 32 GiB or a quarter of the free space, kept across restarts; since 0.2.48 only with
`conversation_spill_persist`, so what lies there is left over from 0.2.47 and the page says so). Flash-Next's engine uses folders of its own beside them
(`<pid>-<nonce>`), gone at its next start, so they do not count. Off for Qwen4: `conversation-spill-mib=0` under Advanced (`--set` takes the name since 0.2.49).

### Live figures from Strata's `/metrics` (2026-12-04)

The dashboard's live card (`AI/DESIGN.md` section 5) shows what the loaded model does: phase, speed, queue, context. Each tile has a short explanation behind its "?" (`TILE_HELP` in `js/pages/dashboard.js`, 2026-12-14); a new tile needs one, and its text must say what Strata's figure really is (the keys below). Source: Strata's `GET /metrics` on its own port (`terminal/serve/server.py` `Service.metrics()`, 0.2.24), JSON with `engine`, `live`, `requests` (newest first), `totals`, `conversation_cache`, `hardware`, `hardware_static`, `history`, `time`; with an API key set it needs the key (`_authorized()`). The desktop app polls it once a second (`app/host/server/supervisor.mjs` `pollMetrics()`).

- **Backend:** `strata/metrics.py` (`fetch()`, `summary()`), `GET /api/live` (`api.live()`, cached 1 s so several tabs cause one read). It asks `127.0.0.1:<Strata's port>/metrics` with the key only while the active model is `ready` and no launch or unload runs; otherwise `metrics` is null. A failure is a `Strata Supervisor error:` (key `live-metrics`, logged once). Only `engine` (`model`, `max_context`, `parallel`, `kv_dtype`, `drafting`, `engine`), `live` (state, phase, tokens, speed, queue), the newest request and `totals` are passed on; `hardware` is left out on purpose (temperature, power, fan and the like are not wanted, user 2026-12-03).
- **Context in use:** while a request runs `prompt_tokens + generated`, otherwise the last request's `prompt_tokens + output_tokens`.
- **Speed while reading and after a request (2026-12-13):** `live.tok_s` is set only while generating, so while `reading` the Speed tile shows `prefill_tok_s_mean` (Strata 0.2.29 sets it from the engine's `PP` lines during the read, `server.py`), only once `prompt_read` is set, and the Phase tile the request's `elapsed_s`. While writing the tile does not show `prefill_tok_s_mean`: Strata's figure is then not this request's read speed, and at the start of a read it can be the previous request's (measured 2026-12-13 with Inkling: 71.8 before the first `PP` line, 40.2 and 173.1 while writing, for a read of 2005 tok/s; `generate_batched()` does not reset it, `Service.metrics()` passes it while busy; Strata's desktop app shows the same figures). After a request its read speed is `(prompt_tokens - reused) / (prompt_ms / 1000)`, the desktop app's formula (`native-monitor.ts`).
- **Seen with Inkling-2-Mini** (`gguf-orca-inkling`, engine `strata-inkling-0.1.73`, 7900 XTX, 2026-12-04): `live.state` `idle` → `generating` with `phase` `thinking` then `answering`; `prompt_read`/`prompt_total` stay null for a short prompt; `tok_s` about 62, `prefill_tok_s_mean` 58; `live.parallel` 3 (active slots) while `engine.parallel` is 64; `live.slots[].state` stayed `idle` while `running` was 1, so the card does not use `slots`. Strata's own warm-up request after the load (16 tokens in, 1 out) shows up in `requests` and `totals`. Not checked: Hy4-Flash, Qwen3.6/Ornith, the Flash-Next GGUF builds, `reading` with a long prompt, `--batch`.
- **Drafter and Experts tiles (2026-12-13).** `metrics.py` also passes `engine.drafting_note`, `expert_slots`, `experts`, `expert_cache_mib`, the newest request's `drafts_offered`, `drafts_accepted`, `hit_rate`, `pcie_share`, `ram_blobs`, `file_blobs`, `file_mb`, and `totals.drafts_offered`/`drafts_accepted`. Strata's `server.py` (`StrataEngine`) reads them from the engine's `INFO expert_slots=` line and its `DONE` line; which engine sends which is up to the engine, so `expertTiles()` (`js/pages/dashboard.js`) shows only what is there; both tiles always show (user, 2026-12-13): without figures the Experts tile says "No values delivered by Strata for this model.", the Drafter tile always has its three lines "Strata measured:" (or "Strata:" with another sentence), "Last request:", "Since the load:", and a line without figures says "no measurement", "none, drafting is off" (`drafting` off or Inkling's probe off), "no drafted tokens yet" (a drafter is set, but only Strata's own warm-up request ran: 1 token, 0 drafts; seen with `test-qwen4-ud-iq3xxs`) or "no values delivered by Strata". Meaning, from Strata's `docs/DETAILS.md` ("--pcie-frac", the tiers) and `HOW_IT_WORKS.md`: the GPU computes the experts in VRAM (`hit_rate`, the VRAM share of the experts looked up) and the share sent over PCIe from the page-locked RAM copy (`pcie_share`, of all routed experts); the CPU computes the others in place, from RAM (`ram_blobs`) or read from the model files on disk (`file_blobs`, `file_mb`; low-RAM modes). The tile groups them under "GPU:" and "CPU:". `drafting_note`: Inkling's probe sentence (`strata_control/inkling_probe.py` `note()`, "Drafting on|off: a 128-token probe on this card measured 1.25x with drafting (code 1.60x, chat 0.97x) (plain decoding 92 tok/s); it needs 1.10x.") becomes "Strata measured: 1.25x with drafting (…), needs 1.10x" (`js/drafter.js`, Node test); any other sentence shows unchanged behind "Strata:". With drafting off the Drafter tile has an "off" badge.
- **What each engine filled** (local runs 2026-12-13, Strata 0.2.29, 7900 XTX, two requests of 200 tokens each):

  | Config | Engine | Drafter | Experts |
  |---|---|---|---|
  | `test-inkling-sq10` | strata-inkling 0.1.73 | `dflash2`, drafts, note (probe, on) | nothing |
  | `test-qwen4-ud-iq3xxs`, `test-qwen4-gsq-iq2s` (GGUF) | 0.1.79 | `mtp`, drafts, empty note | `expert_slots` = `experts` = 10240 (all in VRAM, 13.2 / 9.4 GB), `ram_blobs`/`file_blobs` 0, no `hit_rate` |
  | `test-qwen4-compact` (`.strata`) | strata-q4-lite-serve | `mtp`, drafts, empty note | nothing |
  | `test-ling` (`SQ-96`, tier C) | strata-ling32-serve | `off`, drafts 0, empty note (tile left out) | only `hit_rate` (0.037) |
  | `gguf-orca-qwen` (Flash-Next `UD-IQ3_XXS`, resident experts) | 0.1.73 | `dflash2`, drafts, empty note | all: 9254 of 24576 (18.8 GB), `hit_rate` 0.784, `pcie_share` 0.016, `ram_blobs` 7187, `file_blobs` 757 (298 MB) |

  Not run: Hy4-Flash, Qwen3.6, a Coder build, several cards, NVIDIA.

### Count of all files of a build while it downloads (2026-12-10)

Strata's progress line ("Downloading the model files: x of y GB") sums only the files of role `model` and `vision` (`tools/strata_mcp.py` `files_progress()`; `expected_files()` gives Inkling-2-Mini's `dflash2.safetensors`, 0.55 GB, the role `drafter`), so its bar stands at 100 % while setup still fetches the drafter (`setup.py` `inkling_fetch_dflash2()`, after the model files; seen 2026-12-04 with `SQ-10`, checked in the 0.2.29 image's sources). Strata's own DFlash2 progress in `runner.py` (`Downloading the DFlash2 drafter…`) is the other drafter path (`strata_control/drafting_fetch.py`, Qwen4) and does not cover it.

- **Backend:** `status.model.download` (`api._download_size()`, `{bytes, total_bytes}` of this build's files; the first "download marker" of 2026-11-07 is in `AI/HISTORY.md`) already had the right total; `_with_options()` now leaves `dflash2.*` out when the config turns the drafter off (`--drafting off`: setup does not fetch it). An unfinished file counts its finished pieces from `<file>.part.chunks` (`model_files.part_bytes()`), not the `.part` size: Strata writes the pieces at their own offsets over 16 connections, so the `.part` soon has its full length (after a resume at once). The list is written every 5 s in 32 MiB pieces (`setup.py` `_save_pieces()`, `DL_SAVE_EVERY`, `DL_CHUNK`); without it, or in a form this code does not know (`v` other than 1), the size counts.
- **Page:** `ownDownload()` in `js/model-state.js` gives a second line under Strata's, with its own bar: `Strata Supervisor info: all files of this build: x of y GB`, in the config header (`progressBlock()`) and the dashboard's loading card. Only where it adds something: the folder grew in the last 15 s, a file is still missing, and Strata's line has no figure below 99.5 %. So during the model files only Strata's line shows, and a total that counts a file Strata does not fetch here (e.g. a picture reader it leaves out) never shows a line that stands still. A progress line, not a message: not written to the log.
- **Since 2026-12-29** also for Flash-Next with its editions, Qwen3.6 and Ornith (probe field `download_files`: `strata_mcp.expected_files()` with the pinned sizes of `setup.fam_pin()`/`file_pin()`, read offline; without them the folder's size as before, which counts too much while pieces are missing). Strata's own line of a load is shown behind `Strata info:` (`taggedLine()`; user, 2026-12-29). And our line shows during the whole download from 10 GB on (`BIG_BYTES`, was 50 GB), because `strata launch` writes its own only every 10 %.
- **Tests:** `test_native_families.py` (`test_download_counts_finished_pieces`, `test_inkling_drafter_off`), `test/js/progress.test.mjs`.

### The download queue (2026-12-30)

Models fetched without a start, and the updates of model files, one after the other, also beside a loaded model. `web/downloads.py` keeps the order (`DownloadQueue`, a worker thread ticks every second); what an entry does, whether it may run and what it may delete comes from `AppState` (`web/api.py`).

- **Run:** `Launcher.install()` with `what="download"` and `model_config.setup_flags()`: `setup.py --yes --no-start` with the config's choices that decide the files, as `runner.py` `setup_args()` and `vision_word()` hand them on. Not told: Qwen4's DFlash2 drafter (as in Strata). It ends like a load's download: the build is checked and prepared.
- **Beside a loaded model:** `setup.py` `credit_running_strata_vram()` reckons with a running one; no lock against it was found outside the Mac path. `install()` and `tier_update()` refuse only while a model loads or unloads; `before` asks `_item_blocked()` again under the launcher's lock. An update waits for the unload of any model of its family (they share files; Flash-Next's editions count as one), a download only for its own build. Strata itself refuses the v3 update while the loaded model reads that file (`qwen4_update.running_model_uses()`).
- **One at a time:** up to 16 connections per file (`DL_CONNECTIONS`), shared files, no lock in `setup.py` against a second run.
- **Load:** refused while an entry runs, never by a waiting one. Cancel pauses the waiting ones, so a load can go in between.
- **Pause:** a flag on the entry (`held`), nothing else: the running one is ended by `cancel_install()` (SIGINT to its group, then SIGTERM, SIGKILL) and goes to place 1. "Pause queue" sets it on all.
- **Room:** `_no_room()`: what is missing plus `DOWNLOAD_RESERVE`, for Hy4.1 also `HY41_PREPARE`; looked at when it is added, before its start and when it is continued. Unknown for an old file of Inkling-2-Mini or Hy4.1; `setup.py` `disk_room_problem()` looks itself.
- **What is missing:** `_to_download()`, by the files being there whole, not by sizes (an older file of the same name does its job). In `/api/models` per config (`download`).
- **Delete on cancel:** `_discard_build()`: half files the config needs; whole ones only when the build was not complete before (`data["complete"]`) and no other build uses them (one a config wants, or with a file of its own on the disk); the files such a build takes only with an option (`option_files`: a drafter, a table) count as used. Through `model_files.delete()`. For an update only the half new file.
- **State:** `downloads` in `/api/status`; `POST /api/downloads/add|move|remove|hold|cancel|retry|pause|clear`. In memory only.
- **Tests:** `test/python/test_downloads.py`, `test/js/build-files.test.mjs`.

**When it may run (user, 2027-01-02):** `downloads.toml` of the Settings page: `[queue] beside_loaded_model`, `[window] enabled, from, to`. `AppState._downloads_held_back()` gives the reason why nothing may download now, or None; `_item_blocked()` says it for the waiting entries, and `DownloadQueue.tick()` ends the running one with it, the way a pause does, but the entry is not `held`, so it goes back to the top and on by itself. `settings.in_window()`: the end is the first minute outside, over midnight too, two equal times are the whole day. A Load that downloads first does not go through the queue and is not held back. The times are the container's: our image adds `tzdata`, because Strata's has no zone data and `TZ=Europe/Vienna` counted as UTC; without `TZ` and without a mounted `/etc/localtime` it is UTC, which the page shows (a container cannot see the host's zone by itself). Run on 2027-01-02 in the test container with a real update of 1.2 GB: stopped in the middle by the window, went on by itself, finished. Tests: `test_download_settings` in `test_web.py`, `test_held_back_…` in `test_downloads.py`.

### Load line: GPU and CPU load (2026-12-10)

The dashboard's card "Load" (`AI/DESIGN.md` section 5) shows how busy each card and the CPU are; not from Strata's `/metrics`.

- **Cards:** `host/gpus.py` `Gpu.load_pct`. NVIDIA: `utilization.gpu` as a seventh field of the existing `nvidia-smi` query (`NVIDIA_QUERY`; `[N/A]`/`[Not Supported]` gives None). AMD: `gpu_busy_percent` beside `mem_info_vram_*` in the card's sysfs device folder (read 12 % idle and 98 % while answering on the 7900 XTX). Both readable in the container without extra rights; the NVIDIA field not run on the server yet.
- **CPU:** `host/cpu.py` `CpuLoad`, status field `cpu_load` (`pct`, `cpus` = host cores): the host's CPU load from the first line of `/proc/stat`, which Docker does not namespace: non-idle ticks over all ticks between two status reads (idle and iowait count as idle, guest is already in user). Reads closer than 0.5 s (several tabs) keep the last figure; the first read has none. Until 2026-12-13 it was this container's cgroup `cpu.stat` time; on Unraid that stayed near 0 % while the server was busy, and the user wants the server's load.
- **Tests:** `test_gpus.py` (`test_load`, the NVIDIA fields), `test_cpu.py`.

### Settings page and disks (2027-01-02)

**Settings:** `web/settings.py`, one file per section in `/config/supervisor-settings/` (user: a mistake then touches one section only), each with tables: `dashboard.toml` with `[view]` (`load`, `memory`, `disks`) and `[model-tiles]` (`phase`, `speed`, `queue`, `context`, `drafter`, `experts`), `disks.toml` with `[monitor]` (`ids`). `FILES` holds names, defaults and comments; `clean()` checks by the default's type (true/false, a list of texts, one of several texts, or a time of day). A missing file, table or name means the default. `GET /api/settings` gives `settings` per section, `errors` (files that cannot be read: their defaults, and a save to them is refused, so the file stays as it is) and what the page offers (`disks`); `POST /api/settings` takes the sections that changed and writes only their files. The page (`js/pages/settings.js`) saves at every change; a new section is one entry in `FILES` and one in its `SECTIONS`.

**Dashboard section** (user, 2027-01-02): status field `dashboard` holds both tables in one, read by `shows()` and `tileRow()` in `js/pages/dashboard.js`. "Show on Dashboard" in the section Disks is the same setting as `disks` in `[view]`.

**Page views** (user, 2027-01-02): the view of the config list ("My groups" or "By model") and everything folded (its groups, the Models page's groups, the Hardware page's cards, the sidebar's config list) are in `page-views.toml`, the same for every browser; `js/page-views.js`. The theme and the sidebar's width stay in the browser's `localStorage`. The page shows a change at once and sends only the names that changed (`settings.write()` keeps the others). It reads them when it loads and when its tab comes to the front again, not at every poll, so a fold on one device does not move the list on another while somebody works there. What a browser had kept itself until v1.2.2 is brought along once by the first one that has something, as long as the server has only defaults (`takeOver()`; goes out with the entries of that version in `migrations.py`). Test: `test_page_views`.

**TOML View** (user, 2027-01-02): a switch on the Settings page and on a config's Settings tab shows the file as text instead of the normal controls. One module for both, `js/toml-view.js` (`tomlView()`: address, how to draw the normal controls, whether those hold something unsaved), with `js/save-notes.js` for the green line and the refused save. `GET`/`POST /api/settings/toml/<section>`, the same with `model-config-groups` for the config groups, and `/api/models/<name>/toml` (`{text, file, error}`). A save checks the text as the form's save does (`ConfigStore.parse()`, RAM budget; `settings.write_text()`) and then writes it as typed, so comments stay until the normal view saves and writes the file anew; the editor says so. Unknown names are refused; `settings.read()` itself skips them, so the file of a newer version still works. The settings file is shown with every setting it does not name yet, at its default (`settings.completed()`); nothing is written by looking. A file that cannot be read opens as text with its error, to be put right there. Only for configs that exist: a new one is made in the form. Unsaved text is asked about when the switch goes off, and by `main.js` before another page, a reload or a closed tab (a page's `unsaved()`); an unsaved form only when the switch goes on. Tests: `test_settings_toml`, `test_config_groups_toml`, `test_config_toml` in `test_web.py`.

**Disks:** `host/disks.py`; status field `disks`. The disk is chosen by the user, because it cannot be found in every case: `/data` under Unraid's `/mnt/user` is `shfs` (FUSE) without a device behind it (user, 2027-01-02; default none).

- **List:** the entries of `/sys/block` with a `device` link, so whole physical disks only; without optical drives, hidden NVMe paths and empty card readers. Software RAID, Unraid's `md` devices, device mapper, zram and ZFS volumes have no such link.
- **Remembered by `wwid`** (`/sys/block/<disk>/wwid` for NVMe, `device/wwid` for SCSI/SATA), not by name, which can change at a boot. No wwid, or the same one on two disks (cheap USB cases): the name.
- **Figures:** `/proc/diskstats`, not namespaced by Docker, so the host's: sectors read and written (512 bytes each) and the milliseconds with a request in flight, as the difference between two status reads. The load is that time's share, as `iostat`'s `%util`: an NVMe disk that answers many requests at once can do more at 100 %. Closer than 0.5 s: the last figures; more than 30 s apart (no page was open) or counters that went back: start over.
- **Speed bars** (Hardware page; user, 2027-01-02): no disk says how fast it can be, so the full length is `peak_bps`, the highest speed seen since the container started, read or write, at least 100 MB/s; one scale for both bars.
- The file takes a list of `ids` and the pages draw a list; the Settings page offers one disk so far.
- **Run** on the main PC in the test container (2027-01-02, SATA SSD on USB): reading a model file with `dd` showed 356 to 362 MB/s at 99 %. Not run on Unraid yet.
- **Tests:** `test_disks.py`, `test_settings_route` in `test_web.py`, `test/js/disks.test.mjs`.

### Test chat (2026-12-04)

The Chat tab of a config page (`chatTab` in `js/pages/chat.js`, `AI/DESIGN.md` section 5) sends `POST /v1/chat/completions` with `stream: true`, `model` = the config name and the whole conversation, through the proxy on the web UI port (`web/proxy.py`), with the key from `POST /api/key`. No backend code of its own. Strata's stream (Inkling-2-Mini, 0.2.24, seen 2026-12-04): `: keep-alive` comment lines, then `data:` chunks with `delta.reasoning_content` (thinking) and `delta.content` (answer), the last one with `finish_reason`, `usage` (`prompt_tokens`, `completion_tokens`, `completion_tokens_details.reasoning_tokens`) and `timings` (`prompt_per_second`, `predicted_per_second`, ...), then `data: [DONE]`. Thinking is not sent back in later turns. An error answer (`503` from the placeholder, or Strata's) shows as a banner, tagged by who sent it. Pictures: a user message with pictures has `content` as a list, a `text` part and one `image_url` part per picture with a `data:` URL (Strata's `serve/frontend.py` `IMAGE_PARTS`, `_image_source`; it also takes http(s) URLs and local paths, which the chat never sends; JPEG/PNG/BMP/GIF go in as they are, other formats are converted with Pillow; the server needs the config's vision entry). Checked 2026-12-04 with `test-inkling-sq10` (vision on, picture reader `Inkling-2-Mini-Vision-v2.strata`): a 256x256 PNG with a red square and a blue circle was described right, through the API and through the Chat tab. The web UI's CSP allows `img-src 'self' data:` so the page can show the pictures. Not checked: other families' streams (a `<think>` inside `content` would show as plain text), Hy4-Flash and Qwen pictures, big photos. Until the first word, `waitText()` shows the running time, with a picture in the conversation also that the CPU can take minutes; it does not claim where the picture is read, because Strata does not say it for every family.

Since 2026-12-14: **Markdown** with markdown-it (15.0.3, since 2026-12-15 15.1.0 for its security fixes, since 2026-12-19 15.1.1, a re-release without code changes), checked in as published on npm (`js/vendor/markdown-it.js` = `dist/browser/markdown-it.esm.min.mjs`, a self-contained ES module; SHA-512 checked against the registry's `dist.integrity` when it was added; licenses of it and of the packages it bundles in `NOTICE.md`). Not Renovate (user's choice): its version is checked at every Strata update (section 15). `js/markdown.js` makes one instance with `html: false` (raw HTML in an answer becomes text), `linkify: true`, links with `target="_blank" rel="noopener noreferrer"`; markdown-it's `validateLink` drops `javascript:`/`vbscript:`/`file:`/`data:` links (data: images only), and the page's CSP (`default-src 'self'`, no inline script) is the second wall. `answerBody()` sets its output as `innerHTML` and caches it per message until the text changes (the log is redrawn for every chunk). Node tests `test/js/markdown.test.mjs`. **Queue:** `chats` keeps `{list, queue, paused}` per config; `submit()` always appends to `queue` and starts `next()` when no answer runs; `next()` sends the queue's head with the whole conversation so far and calls itself after the answer, unless Stop or an error set `paused` (Send clears it). Nothing parallel: the next question must see the answer before it. **Drag and drop** on the chat card (`dragenter`/`dragover`/`dragleave`/`drop`, a depth counter for the children) goes through `addFiles()` like the button and paste. **Overlay:** `showPicture()`.

### The page's modules (2026-12-10)

`app/frontend/app.js` (2,600 lines) was split into native ES modules under `app/frontend/js/`, loaded by `<script type="module" src="/js/main.js">`; no build step, no npm. `web/server.py` serves `/js/<path>.js` only for lowercase names inside that folder (`JS_ROUTE`, test in `test_web.py`). Layers, each importing only from the ones above it:

- `state.js` (the shared `state` object: `status`, `models`, `view`, `activeLaunch`, `idleVramUsed`; a module cannot reassign another's binding, so all live here; `refresh()` runs one poll round, registered by `main.js`), `units.js`, `dom.js` (`el()`, `icon()`, cards, chips, banners), `api.js`.
- `catalog.js`: everything the UI knows about Strata's models. **`ENGINES`** holds one entry per engine kind (`flash`, `own`, `hy4`, `inkling`, `ling32`, `qwen4`): KV formats and their hint, the drafter's label and texts, parallel limit, card limit, one card or several, the notes of the Cards and Memory sections, the picture hint. `engineOf(row)` picks the entry; the form, the overview and the estimates read from it instead of comparing family names. A new family of Strata gets one entry here (and its options in `FAMILY_OPTIONS`). Also the plain names and groups (`VERSION_LABELS`, `EDITIONS`, `GROUPS`, compared with Strata's desktop app at every Strata update, section 15) and the catalog lookups.
- `estimate.js`: card roles, memory estimates, fit verdict. `catalog.js` and `estimate.js` use no DOM, so `test/js/` runs them in Node.
- `model-state.js` (state of the loaded model, progress line, load and unload), `shell.js` (sidebar, top bar, banners, offline mark), `config-groups.js` (the grouped config list of the dashboard and the Model configs page: groups, views, folding, drag and drop, search; each page passes its own row), `changelog.js`, `plan-view.js`.
- `pages/`: `dashboard.js`, `configs.js` (Model configs), `config.js` (a config's page and overview), `chat.js`, `logs.js`, `model-files.js` (Models page), `downloads.js` (Downloads page, the download button), `hardware.js`, `settings.js` (Settings page; `disks.js` beside `units.js` has the disks' texts). `toml-view.js` and `save-notes.js` are shared by `settings.js` and `config.js`.
- `settings/`: the form, one module per section (`model.js`, `run.js`, `cards.js`, `memory.js`, `advanced.js`) plus `checks.js` (the rules while typing) and `form.js`, which joins them through a shared `ctx` and runs `sync()` when the chosen version's engine changes (was `syncOwnPath()`).
- `theme.js`: the theme and its menu.
- `main.js`: router, poll loop (`tick()`), sidebar width, folding the config list, API key button.

**Patching instead of redrawing (2026-12-16).** Every poll round (`tick()`, every 2 s) runs `renderShell()` and the page's `update()`, and the pages build their content from the data each time. Until then that content replaced the old (`replaceChildren`), so every button was a new element each round: a click whose press and release fell on two elements was lost (measured headless: with a press held 0.4 to 1.6 s, 2 of 5 clicks arrived; the Load button was replaced 4 times in 8 s). Now the periodic places use `patch(parent, ...children)` / `patchElement(old, now)` from `dom.js`: the newly built nodes are compared with those on the page, and only text, attributes, classes and handlers that differ are changed; the elements stay. Rules: children are matched by `data-key` where a list sets one (sidebar configs, rows `row:<group or model>:<name>` and headings of the dashboard and the config list, Models page entries and builds), else by place; a node of another tag is replaced. Handlers given to `el()` live in `node.__on` behind one listener per event type, so the element on the page gets the newer copy's handlers; listeners added with `addEventListener` (drag and drop, sidebar icons) stay those of the first element, which is why a dashboard row's key includes its group. Not touched: the value of a field, an open `<details>`, and the classes `dragging`, `drop-here`, `focused` (`TRANSIENT`). A bar (`meter()`) carries `data-to`/`data-bar`, and patching sets the old fill's width, so it glides. Pages still built once per route are left as they were (the form, the chat log, the logs). The Load and Unload buttons show "Loading…" / "Unloading…" greyed at once after the click (`state.pendingLoad`, `pendingUnload`, `redraw()` in `state.js`).

## 8. Split test before the build (done 2026-11-03, passed)

Official image, Q2_0 with draft layer (about 71 GB), `GPU_ROLES=0=main,1=helper`, `--gpus all` plus `NVIDIA_VISIBLE_DEVICES=all` and `NVIDIA_DRIVER_CAPABILITIES=all` (as other GPU templates on the server). Other containers on host port 8080 must be stopped first. Card numbers: `nvidia-smi --query-gpu=index,name,pci.bus_id,memory.total --format=csv`. Pass criteria: `layer split` lines in the engine log, main on the 3090, VRAM on both cards, stop under 10 s, cards free afterwards, second start without download. Exit code 0 of `docker stop` proves nothing (the official stop handler always exits 0). Results: section 12.

## 9. Open points for the server

Done: split in container (yes), numbering (section 6), driver `580.196.07` (open-source, above `580.65`), `--gpus all` (yes), `--stop-timeout` (ignored), split needed (yes), RAM 48 GB + 48 GB swap, host RAM tight (about 95 %), `runtime status` fields (section 5), `nvidia-smi` in container (needs the Unraid NVIDIA driver plugin; UI reports a missing `nvidia-smi` clearly), model swap without restart (local yes, section 13), catalog in the image (yes, section 13), placeholder vs engine port (section 13).

Open:

- [ ] Split speed vs 3090 alone. The 5060 Ti is on a slow link (7.2 GB/s). Measurable via the UI.
- [ ] How much slower with part of the model in swap? With `resident-experts`/`mmap-experts` swap is rarely needed.
- [ ] RAM limit vs `--ulimit memlock=-1:-1`: pinned memory cannot swap. Test without or with limited `memlock`.
- [ ] IQ3_S (GSQ-RCO) in the split with `--resident-experts`; usable context.
- [ ] `--gpu` per launch or only at first setup? (irrelevant while only `--gpu-roles` is used)
- [ ] Do `--set vram-reserve-mib=N`, `resident-budget-gib` and the other RAM settings act as expected?
- [ ] Real fields of `--plan --output json` beyond those in section 10.
- [ ] What `strata logs` shows in the container.
- [ ] IQ3_S above 256K (rope scaling warning, section 10).
- [ ] RAM estimate per mode is rough (Normal = experts from catalog; "only what no card holds" = experts minus estimated card space; budget = N; files = none). Compare with real runs.

## 10. Local tests without Docker (2026-11-02)

Main PC, no GPU load, `strata-control-0.1.55` (`strata 0.2.9`, Python 3.12.15) in the scratchpad. Nothing on the system changed. Units follow Strata; formulas mix GB and GiB; 512K values are estimates.

**Desktop app IQ3_S run config** (`~/.local/share/strata/install/strata-iq3_s.json`): `--max-context 524288 --rope-scaling yarn --rope-scale 2 --kv int8 --expert-cache auto --prefill auto --spec 4 --spec-min-p 0.5 --vision (GPU) --pool-workers 15 --vram-reserve-mib 4915 --resident-budget-gib 40`. So the desktop runs with a RAM budget, not Normal. Rule in `native-resources.mjs`: budget when 80 % of RAM < experts + 10 GB; value `floor(RAM × 0.8) − 10`, min 8, max experts. 4915 MiB = a fifth of 24 GB. For 48 GB RAM the rule gives 28. The current app profile also sets `STRATA_RESIDENT_HEADROOM_GIB` (a fifth of RAM).

**`gpu_roles.recommend`** (speeds from memory): 3090 = 0 → `0=main,1=helper`, `gpu` `[1, 0]`; 5060 Ti = 0 → `1=main,0=helper`, `gpu` `[0, 1]`. The 3090 is main and last either way.

**`gpu_fit.options`** with 48 GB RAM, no extra context, no reserve (fit, RAM GB, SSD GB):

| Size | 3090 only | Split | 5060 Ti only | Recommended |
| --- | --- | --- | --- | --- |
| Q2_0 | fits, 17.6, 0 | fits, 3.6, 0 | fits, 25.6, 0 | 3090 only |
| IQ2_XS | fits, 19.2, 0 | fits, 5.2, 0 | fits, 27.2, 0 | 3090 only |
| IQ3_XXS | fits, 27.0, 0 | fits, 13.0, 0 | tight, 35.0, 0 | 3090 only |
| IQ3_S | tight, 34.8, 0 | fits, 20.8, 0 | spills, 38.0, 4.8 | **Split** |

The RAM column is not Normal mode: `gpu_fit.fit()` computes `in_ram = experts - on_gpu` (Q2_0 split: 37.6 GB "RAM + VRAM" − 1 GB `DENSE_EXTRA_GB` − 33 GB on cards = 3.6). Normal keeps all experts in RAM (`MULTI_GPU.md`); the server used roughly 30–35 GB (section 12). The 34 GB "experts in shard 1" are all experts; shard 2 is a 29 GB lookup table on SSD.

**`setup.py` with 48 GB and IQ3_S** (experts 50.3 GB, download 83.6 GB, 88.8 GB with draft): `low_ram_needed` true (also IQ3_XXS; false for Q2_0, IQ2_XS). `--resident-experts` fits: 3090 32K int8 (18.0 GB experts in VRAM) yes; 3090 512K (11.3) no, falls back to `--mmap-experts`; split 128K int8 (30.7) yes; split 512K int8/k8v4/q4_0 (25.3/26.8/28.3) yes. This formula counts the longer KV once; the real value is probably nearer section 7's table.

**512K warning** from `--plan` for IQ3_S: "512K is more than the model was trained on (256K). Setup adds rope scaling for it (experimental); answers may get less reliable." The UI shows plan warnings.

**Real CLI behavior:**

| Command | Result |
| --- | --- |
| `launch --list-presets --output json` | `{"schema_version": 1, "ok": true, "presets": []}` |
| `launch --status --output json` | `{"schema_version": 1, "ok": true, "running": []}` |
| `launch --stop`, also unknown preset | "Nothing from `strata launch` is running.", exit 0 |
| `launch --plan ... --output json` | exit 0, one line `{"schema_version": 1, "ok": true, "plan": {...}}` with `profile`, `settings`, `warnings`, `flags`, `steps`, `model`, `download`, `drafting`. Refusal: `{"ok": false, "error": {"code": N, "message": ...}}` |
| `--set 'bad name=1'` | refused: "is not a setting name" |
| `--set no-such-flag=1` | no warning in a plan without installed engine |
| `--gpu 0 --gpu-roles 0=main` | refused: "Use --gpu ... or --gpu-roles ..., not both." |
| `--gpu-roles 1=main,0=helper` on one card | refused: "There is no card 1 that this build of Strata can use." |
| `--model nope` | refused with model list |
| `--set resident-experts=` | flag without value, appears as `--set resident-experts` |

Consequences: `--plan` checks roles against visible cards (split plans only on the server). Without `--access` it plans `local`, so pass `--access lan`. Without `--save-preset` the profile is named after the settings (e.g. `launch-iq3_s-512k`), so the UI names profiles itself. Without `--vision` it planned `gpu` here; it depends on the cards. Engine help says `--gpu` takes "comma-separated nvidia-smi/PCI indices". `setup.py --help` confirms `--no-start`, `--low-ram {auto,on,off,resident,mmap}`, `--gpu-roles`.

## 11. Docker tests (2026-11-02)

Main PC, real image `0.2.9-cuda13`, no GPU in the container; everything removed afterwards.

- Image content: terminal `strata 0.2.9` build `0.1.55`, Python 3.12.15; engine `0.1.55-linux-x86_64-cuda-cuda13` for `sm_75`, `sm_86`, `sm_89`, `sm_120` (3090 is `sm_86`, RTX 50 is `sm_120`). Minimum driver per engine manifest `580.65`. Present: `/usr/bin/tini`, `/opt/strata/terminal/setup.py`, `/opt/strata/terminal/tools/strata_mcp.py`, `/opt/strata/seed/third_party/llama.cpp`.
- **Missing in the image:** `curl`, `wget`, `ps`, `ss`, `python3` on `PATH`, `nvidia-smi` (comes via the NVIDIA toolkit with `--gpus all`, confirmed in section 12). Supervisor and healthcheck use `/opt/strata/terminal/python/bin/python3` and `/proc`.
- Engine help omits `--vram-reserve-mib`, `--vram-reserve-later-mib`, `--resident-budget-gib`, `--layer-split`; the binary contains them plus `--resident-experts` and `STRATA_RESIDENT_HEADROOM_GIB`.
- Official entrypoint without NVIDIA card: exits after about 1 s with code 3, no download (`"usable": true` missing). **The supervisor must do this check itself:** per `TERMINAL_LAUNCH.md` `strata launch` downloads the model even without a usable engine and then exits 0 without starting anything.
- `--status`/`--stop` without model: exit 0, container keeps running. `--plan` with `--access lan --port 8080 --data-dir /data/Strata-data` gives valid JSON and only creates empty folders. `ulimit -l` is `unlimited`, `/dev/shm` 2.0 GB.
- Throwaway prototype (not in the repo) under `tini` with a `strata` stub (`test/python/fake_strata.py` today): own `HEALTHCHECK`/`ENTRYPOINT` work (healthy after about 2 s without a model); no zombies with double-forked children; `docker stop` with stub reacting to SIGINT 2.6 s; stub ignoring SIGINT/SIGTERM escalates to SIGKILL in 6.8 s (3 s + 3 s waits); real `strata launch --stop` in the SIGTERM path about 0.1 s.

## 12. Server test (2026-11-03)

Unraid, `0.2.9-cuda13`, engine `0.1.55 (cuda)`, driver `580.196.07`, qwen Q2_0, 64K, `VISION=off`, `GPU_ROLES=0=main,1=helper`. All criteria of section 8 passed.

- `nvidia-smi` in the container: 0 = RTX 3090 (24,576 MiB), 1 = RTX 5060 Ti (16,311 MiB). `strata components engine` reports `"usable": true`.
- CUDA numbering in the container is reversed: CUDA0 = 5060 Ti (36 SMs), CUDA1 = 3090 (82 SMs). Plan: "Main: GPU 1 RTX 3090. Helper: GPU 2 RTX 5060 Ti."
- Split: CUDA0 (5060 Ti) layers 0–17, CUDA1 (3090) layers 18–47 and head. 80 % of experts in VRAM, rest in host RAM. Auto `K=18`, predicted 29.7 ms per decode window. Links: 5060 Ti 7.2 GB/s (slow slot), 3090 24.1 GB/s. Split lines only in `/data/state/strata/launch/docker.engine.log`.
- VRAM: 3090 23,702 MiB, 5060 Ti 15,124 MiB, all Strata. The 3090 is at the limit: the plan wanted 796 MiB free, 388 MiB were free (CUDA sees only 23.56 GiB ≈ 24,125 MiB of the 24,576; the driver holds about 450 MiB).
- Host RAM about 95 % used, about 5 GB in swap; Unraid stayed stable. Strata RAM roughly 30–35 GB (user's estimate), fits Normal mode with all Q2_0 experts. Plan warning: "is a tight fit: tight: close other programs".
- Load of an installed model about 30 s to "Strata is serving", first token 1.1 s. `strata monitor --once` via `docker exec` shows `READY`, 3 slots.
- `time docker stop`: 4.4 s, both cards at 0 MiB afterwards. Second `docker start` without download.
- Not covered: stop via the Unraid UI, speed under load, IQ3_S, RAM limit with swap.

## 13. Local container test (2026-11-04)

Main PC, own image on `0.2.9-rocm-gfx110x`, 7900 XTX, 64 GB RAM, `/data` in a local folder, `/config` in `local-mounts/config`, `PUID`/`PGID` 1000. Models `coder IQ1_M` and `gyro Gyro-S` (about 58.5 GB each plus 5.2 GB draft layer).

- Start checks pass, backend `hip`, `/sys/class/kfd` visible, 7900 XTX is card 0, Intel iGPU absent.
- Catalog via `Catalog().strata.model_table()` works in the image. Family `qwen36` is app-only; `strata launch` does not know it, and its plan wrongly says "Nothing to download: the model is already on this computer". The UI skips families from `own_families()` like `Catalog.rows()`. (Up to Strata 0.2.13. Since 0.2.16 `strata launch` offers `qwen36` and the UI lists it, section 6, "Qwen3.6".)
- Placeholder: `GET /v1/models` 200 with empty list, else 503. Releases the port before a load; while Strata is `ready` its bind fails ("Address already in use"). Ten requests right before a load did not disturb the engine start.
- Load of `coder IQ1_M` with download, check and load: OK. Port 8080: 401 without key, real answer with key. VRAM 24,130 of 24,560 MiB.
- Unload 1.6 s: `stopped`, VRAM free, RAM back, placeholder has the port again.
- Cancel during download 0.6 s, no `setup.py` left (group signals, section 5, point 4). Next start resumed the download ("Getting the model files" instead of "Downloading the model files").
- Swap A → B (`gyro Gyro-S` after `coder IQ1_M`) without container restart, answer on 8080.
- `time docker stop` with a loaded model: 3.6 s, exit 0, VRAM free.
- Strata prints the start of the API key in its summary ("API key 1a2b3c4d5e••••"); the UI masks this line and the whole key in all logs.
- Plan texts count from 1 here too ("Main: GPU 1 RX 7900 series" for card 0).
- **RAM spikes with an almost full card (2026-11-07):** with `coder IQ1_M` loaded, free host RAM dropped by about 15 GiB for 1–2 s every 10–35 s; container `memory.stat` unchanged. Cause: with Strata's default reserve (700 MiB) only about 850 MiB VRAM stay free; when the desktop needs VRAM (a playing video) `amdgpu` evicts the expert cache (15.44 GiB) to system RAM (kernel memory, not the container's). With `vram_reserve_mib = 1000` the spikes stopped (user's test). Likely irrelevant on the headless NVIDIA server. Strata warns in the runtime log that it needs "of about 30 GB" RAM.

## 14. State of the build (last 2026-11-07)

Built with two Claude sessions (implementer + reviewer). Moved from a private repo to the public GitHub repo `sognix/strata-supervisor` on 2026-11-07 (image `ghcr.io/sognix/strata-supervisor`, files under `/opt/strata-supervisor/`; the Python package keeps the name `strata_webui`).

### What is built

| File | Content |
| --- | --- |
| `Dockerfile` | `FROM ghcr.io/niko1221/strata:${STRATA_VERSION}-${STRATA_FLAVOR}` (defaults `0.2.9`, `cuda13`), labels `strata.base` and `strata.flavor`, healthcheck on `UI_PORT`, entrypoint `tini` → image Python → `app/backend/main.py`; same tree under `/opt/strata-supervisor/` |
| `app/backend/strata_webui/host/startup.py` | start checks (section 4, steps 1–5), `PORT`/`UI_PORT`, API key |
| `app/backend/strata_webui/core/ownership.py` | `PUID`/`PGID` for everything created in `/config` |
| `app/backend/strata_webui/host/gpus.py` | card query: `nvidia-smi` or KFD topology (section 6) |
| `app/backend/strata_webui/host/memory.py` | RAM and swap of the container (`DESIGN.md` section 4) |
| `app/backend/strata_webui/strata/launcher.py` | load, unload, cancel, stop in 8 s, state only from `runtime status`, group signals, launch output per model, `PYTHONUNBUFFERED=1` |
| `app/backend/strata_webui/strata/placeholder.py` | 503 placeholder on `PORT` |
| `app/backend/strata_webui/strata/scheduler.py` | on-demand loading and idle unload (ON_DEMAND): queue, leases, keep-alive timer, the worker that loads and unloads (section 16) |
| `app/backend/strata_webui/strata/upstream.py` | plain GET to Strata's own port (`/v1/models`, `/v1/status`) |
| `app/backend/strata_webui/web/models_api.py` | on-demand model list, names, key check, the load checks (section 16) |
| `app/backend/strata_webui/web/proxy.py` | Strata's API under `/v1` on `UI_PORT`, passed on to `PORT` ("Goals and scope", "One port for web UI and API") |
| `app/backend/strata_webui/host/system_info.py` | the Hardware page's overview: system, CPU, card details (nvidia-smi `driver_version,power.limit,compute_cap`, AMD KFD and hwmon `power1_cap`) |
| `app/backend/strata_webui/migrations.py` | one-time steps from an older version (files in `/config` that got another name or place), all in the list `MOVES`; runs first at the container start, before the start checks. With the old and the new file both there the new one counts. An entry goes out again at the earliest with a 2.x version (user, 2027-01-02) |
| `app/backend/strata_webui/host/disks.py` | the server's disks, their speed and load |
| `app/backend/strata_webui/web/settings.py` | the Settings page's settings, one file per section in `/config/supervisor-settings/` |
| `app/backend/strata_webui/web/dashboard_groups.py` | the config groups in `/config/supervisor-settings/model-config-groups.toml` |
| `app/backend/strata_webui/web/downloads.py` | the download queue (section 7, "The download queue") |
| `app/backend/strata_webui/strata/model_config.py` | one TOML per model in `/config/models`, validation, translation to flags |
| `app/backend/strata_webui/strata/catalog.py` | `strata models list`, catalog via `Catalog().strata.model_table()` |
| `app/backend/strata_webui/strata/gguf.py`, `own_models.py` | GGUF header (architecture, name, `file_type`, trained context), folders in `/models`, trained context of Strata downloads, Strata's answer which model a folder is (`identify`) |
| `app/backend/strata_webui/strata/model_files.py` | Models page: list and delete Strata downloads (with packs) and own GGUF folders (a link only as link) |
| `app/backend/strata_webui/strata/engine_report.py` | memory values from the last engine log |
| `app/backend/strata_webui/core/` | command runner, cache, log buffer, log tails |
| `app/backend/strata_webui/web/api.py`, `web/server.py` | JSON API (logic) and HTTP |
| `app/frontend/` | "Strata Supervisor": pages Dashboard, Model configs (list; per config Overview, Chat, Logs, Settings), Models (files on disk), Logs, Hardware. Plain JS modules in `js/` (section 7, "The page's modules"). Design in `DESIGN.md` |
| `unraid/strata-supervisor.xml`, `unraid/strata-supervisor.png`, `ca_profile.xml` | Unraid template, icon (256 px PNG), Community Applications profile |
| `.github/workflows/build.yml` | job `test` (unit tests, page tests), then job `build` as a matrix, one parallel job per flavor: image build, smoke test without GPU, push to ghcr.io. One package, tags with flavor suffix (`:dev-<flavor>` on main, `:X.Y.Z-<flavor>`/`:X.Y-<flavor>`/`:latest-<flavor>` on tags `vX.Y.Z`); `cuda13` also gets the tags without suffix. Docker v2 manifest for Unraid's update check |
| `LICENSE`, `NOTICE.md` | MIT; Strata's MIT license and the components of the base image |
| `README.md`, `docs/USER-GUIDE.md`, `CONTRIBUTING.md` | overview and configuration; usage; building and testing |
| `test/js/` | tests of the page's pure modules (`catalog.js`, `estimate.js`) with `node --test`, no npm |
| `test/python/` | unit tests with fake `strata` (`test/python/fake_strata.py`); `test/python/dev_run.py` runs without Docker (moved from `tests/` on 2026-11-07) |
| `test/unraid/` | test of the Unraid template and its tag selection through a local CA feed (`UNRAID-TEST.md`) |

### Decisions during the build

- A failed start check does not end the container; the UI shows the error and blocks loading (the original exits 3).
- One API key for all models, always via `--api-key-env`.
- Launch in its own session, signals to the whole group (section 5, point 4).
- Own GGUF files may live under `/data` or `/models`. `/models` follows Strata's `docs/DOCKER.md`, optional path "Own GGUF files" in the template, writable since 2026-11-07 so the Models page can delete. Unchecked: whether Unraid skips an empty optional path cleanly.
- Blocked `--set` names: everything the form or launcher sets itself (RAM mode, VRAM reserve, `host`, `port`, `parallel`, `gpu`, `gpu-roles`, `api-key`, `vision`, `mtp`, `kv`, `max-context`).
- API key masked in all UI logs.
- Reviewer's evening review (11 points, all fixed), among them: ports are read before all other checks so the UI is reachable on `UI_PORT` even when `/data` is not writable; the page never polls overlapping (next round starts 2 s after the last ended); `nvidia-smi` cached 2 s; errors cached at most 10 s; a leftover `setup.py` is ended even when the launch already finished; saving leaves no `.tmp` files; invalid file names in `/config/models` are shown, not swallowed.
- **Flavors (2026-11-07, user's decision):** the image is published for every Strata flavor the UI can drive: `cuda13`, `cuda12`, `rocm-gfx120x`, `rocm-gfx110x`, `rocm-gfx1151` (cards per flavor: Strata `docs/DOCKER.md`). One ghcr.io package with tag suffixes, like Strata's own images, so Unraid's template `<Branch>` selection only switches the tag. `cuda13` is the default and also gets the tags without suffix. `sycl` (Intel Arc) is left out: `host/gpus.py` has no card query for it (`source_for_backend()` returns `None`), and Strata does not download models for Arc in the container (only own files). `main` is protected; dev images come from merges into `main` (a `push` event for Actions). Dependabot stays on GitHub Actions only; it cannot follow a base tag built from ARGs. New Strata versions are found by a version check script outside GitHub (since 2026-12-26, user's decision). Renovate's check (`renovate.json`) is switched off with `"enabled": false` in its Strata rule, because its branches conflicted with that; the rest of its config is kept, so removing that line brings it back. How it works when on: a regex manager reads `ARG STRATA_VERSION=` and checks it against the `<version>-cuda13` tags of `ghcr.io/niko1221/strata`, so a release without images (like `0.2.10`) is never proposed. Renovate opens a PR (label `strata-update`) that runs the full CI; PRs made with the workflow's own token would not start CI. One Unraid template with branches and a guide, not one template per vendor (CA policy prefers branches).
- **Releases (2026-11-07, user's decision):** own version numbers, first release `v1.0.0` (not Strata's numbers). Git tags `vX.Y.Z`, image tags without `v`. A tag build stops in job `test` unless `CHANGELOG.md` has `## [vX.Y.Z]` and the template's `<Changes>` has `### vX.Y.Z` (step "Release notes present"). Both are filled in the working folder before the tag is made (with "Built on Strata X" from the `Dockerfile`); branches, commits, merges and tags are the user's.

### Open

- Flavors without a real card test: `cuda12`, `rocm-gfx120x`, `rocm-gfx1151` (Strix Halo is an APU with shared RAM; the VRAM value and the fit and RAM estimates are probably wrong there). AMD gets `--device /dev/kfd --device /dev/dri --group-add video` (user's decision 2026-11-07): every AMD template in the CA feed does it, among them the community app Strata-AMD on the same base image. By name, not number, so the Unraid template needs no shell command. Whether it is needed at all while the container runs as root is unchecked.
- Server test with the published image (split, CUDA, stop via Unraid UI, 3090 only vs split, download marker).
- RAM limit and `memlock` (section 9); the template sets no `--memory` yet.
- RAM estimate without KV cache (section 9).
- **Strata install per version is shared (found 2026-11-07, untested):** Strata keeps one run config per version (`/data/install/strata-<tag>.json`). Loading own GGUF files ("Preparing … from your model files") rewrites it to `/models/…`. Afterwards the Strata config of the same version (no `model_path`) probably loads from `/models` too; deleting the own folder probably makes Strata download again. Check before trusting the "used by" column of the Models page.
- Copying a Strata model folder into `/data/Strata-data/models` by hand (`docs/USER-GUIDE.md`, section 5) is untested.

## 15. What to check after a Strata update (2026-11-07)

The UI depends on these places in Strata (written against `v0.2.9`). Check them for a new image tag (a version check script outside GitHub finds it, section 14).

**Read Strata's code from the image, not only from the Git tag** (found 2026-12-05): Strata rebuilt `0.2.27` under the same image tag after a hot fix (Control 0.1.74.4, `/opt/strata/terminal/VERSION`; the Qwen4 engine package 0.1.74.1), and the image's `terminal/` differs from the tag `v0.2.27` (e.g. `runner.py` takes `--drafting off` for Qwen4 only in the image). Copy it out with `docker create` + `docker cp …:/opt/strata/terminal` and diff that. CI builds from the tag name, so it always gets the image as it is at build time.

Last check: `v0.2.49` on 2027-01-02, against `v0.2.48` (sources of the tag compared for the points below; 12 more Unsloth builds of Qwen4, catalog check: 117 → 129 models, all match; new: `--tp`, NemoChonk's RAM limit, Muse-Glimmer on up to 8 NVIDIA cards with several requests and a VRAM reserve, pictures on the card on every card; fixed in Strata: NemoChonk's second card (run); two new Strata bugs, worked around: the saved hardware file and Inkling's pictures (section 7); on NVIDIA Flash-Next's engine stays at 0.1.97; update texts unchanged; the 435 files of the image's `terminal/` that the tag has too are identical, Control 0.1.101, engines for Qwen4, NemoChonk, Muse-Glimmer and Inkling 0.1.101; the main engine's flag list still lacks `--resident-budget-gib` and `--expert-vram`; `strata install` still refused in the image; `UD-IQ1_S` still loads; the update arrow downloads the newer files; loads on two NVIDIA cards and on one AMD card through the web UI: `AI/HISTORY.md`, "Section 15, loads with Strata 0.2.49"). Earlier checks, back to `v0.2.13`: `AI/HISTORY.md`. Since `v0.2.16` Strata's repo is split into `engine/`, `app/`, `terminal/`, `docs/` and `tools/`: the Python sources named below are under `terminal/`, the desktop app under `app/` (was `apps/`), the Docker files under `tools/docker/`. The image has no `/opt/strata/seed` any more (section 4, step 2).

- **Strata's own files** (section 7, "Strata's own files, put right before a call"): does a second reader wait for the import in `strata_mcp.py` `setup_module()` (then `forget_hardware()` and the probe's first lines can go)? Does `setup.py` `carry_over()` clear `ui_vision_enabled` for Inkling (then `let_inkling_read_pictures()` goes)?
- **Tensor parallelism** (section 7): `runner._tp_engine_value()`, which families take `--tp`, and the engines' own conditions.
- **Settings Strata drops** (section 7): does the `--help` of the main engine list `--resident-budget-gib` and `--expert-vram` by now (then `preset_extra()` and the preset file go)? Is a preset's `extra` still unchecked (`cmd.py` `settings_from_args()`)? Does the engine list every other name we pass with `--set`?
- **Catalog probe** (`strata/catalog.py`, `CATALOG_PROBE`): `strata_cli.launch.catalog.Catalog`, `.strata.model_table()` (sizes with `context_fit` for own-path families), `.strata.own_families()` (field `own_path`), `.tables()[1]` (field `tag`), `.contexts()`, `.contexts_for()`. `Catalog.rows()` lists every family of `model_table()` (0.2.16 on); the probe must list the same. Qwen4's `vision_ready`, `parallel_offered` and `PARALLEL_MAX` (probe fields `reads_pictures`, `parallel_max`, 0.2.28), `main_parallel_offered` and `MAIN_PARALLEL_MAX` (0.2.32). Qwen4's `ple_choice_words`, `gguf_ple_role`, `gguf_files` (probe fields `ple_choices`, `option_files`, 0.2.32). Qwen4's `is_gguf_build`, `gguf_trunk_view`, `gguf_mtp_rt_name`, `GGUF_PROFILE_FILE` (probe field `gguf_made`, 0.2.29). Since 0.2.28 `setup.py` also imports from `terminal/tools/` (`download_source`); without it `setup.py` fails, and Strata then quietly drops every family of `setup.py`'s tables.
- **Own-path engine** (`qwen36`, section 6, "Qwen3.6"): one card, the options it skips (`q36_engine.cu`, `strata::qwen35::run`), `own_path_fit.py`, its log lines.
- **Native `.strata` families** (`hy4-flash`, `inkling-2-mini`, section 6, "Hy4-Flash and Inkling-2-Mini"): the `hy4`/`inkling` keys of `own_families()` and of the `model_table()` sizes (`placement`, `mode`), `hy4_family`/`inkling_family` `files_of` and `size_of`, the folder `models/<family>`, the flags they refuse (`hy4_kind.py`, `inkling_kind.py`), `--drafting`, the parallel limit (`inkling_fit.MAX_PARALLEL`), the GPU rules in `install_hy4_flash`/`install_inkling2`. `model_config.NATIVE_FAMILIES` names them; a new family of this kind needs an entry there and in the probe's `NATIVE_KINDS`. Since 0.2.25/0.2.26 also `ling32` and `qwen4` (`ling32_family`/`qwen4_family` `files_of`, `qwen4_family.gguf_files_of`, the `qwen4` fit row's `files` and `download_gb`, `PLE_FILES`, `LOOP_FILE`), and their `--mtp auto|on|off` sidecar (`runner.py`, `is_ling32`/`is_qwen4`).
- **NemoChonk-Nano-95B-A7B** (`nemochonk`, section 6, "NemoChonk-Nano-95B-A7B", 0.2.35, 0.2.36): `nemochonk_family.FILES`, `DMTP5_FILE`, `TOKENIZER_DIR`, `SERVE_TOKENIZER_DIR`, `files_of()` (probe `files`, `option_files`, `shared_dirs`); `SHIPPED_BACKENDS` and the feed's `strata-nemochonk` rows for our flavors; `GSQRCO_BUILDS` and `GSQRCO_MODEL_FILES` (0.2.42); `runner.apply_nemochonk_choices` (does a `.strata` build still drop `--kv` and `--tier`, so the form offers neither?); `MAX_GPUS` and `asymmetric_pair()` and when `launch_plan` passes `--peer-device` (card limit 2, note under the cards); `default_dmtp5`, `draft_arch`, `nemochonk_fit.default_drafting` and `drafts_here` (probe `dmtp5_default`, `dmtp5_possible`), `DRAFT_NOT_DOWNLOADED_WORDS`; `VISION_GPU_MIN_GIB` (the picture hint); `PARALLEL_MAX`; `serve/nemochonk_kind.memory_args` and `person_vram_reserve_mib` (does `--set vram-reserve-mib=N` still become `--vram-gib`?); the `[ncx] experts: POOL …` line (`engine_report`); `REASONING_ALIASES` (xhigh = max).
- **Muse-Glimmer 1.5 30B** (`glimmer`, section 6, "Muse-Glimmer 1.5 30B", 0.2.38): `glimmer_family.files_of()`, `build_file()`, `size_of()`, `DFLASH_FILE` (probe `files`, `build_files`, `option_files`), `KV_FORMATS`, `REASONING_LEVELS`, `PARALLEL_MAX`; `glimmer_fit.fit_row()` and its keys `cards`, `mode`, `feasible`, `dflash` (does Strata's row follow the chosen cards now? Then `one_card_fit()` can go); does `runner.apply_cards()` set `--gpus` for `muse-glimmer` now (then `--set gpus=N` in `to_flags()` goes)? Does the AMD engine take several requests on two cards, more than two cards, or the VRAM reserve by now?
- **DeepSeek-V4.1-Flash-1214** (`dsv41`, section 6, "DeepSeek-V4.1-Flash-1214", 0.2.39): `dsv41_family.files_of()`, `shards_of()`, `size_of()`; `dsv41_fit.fit_row()` (`mode`, `feasible`, `placement`). Does `runner.py` name the family among the native ones now: `setup_args()` with `--effort`, `--mtp`, `--parallel` (then offer them, and the drafter's file follows the choice); `apply_cards()` with `--gpus` (then the `--set` in `to_flags()` goes)? Does a load with pictures on still say "Pictures could not be switched on" (else the entry in `launch_notes.py` goes)?
- **The drafter by name** (`model_config.DRAFTING_MODES`, `DRAFTING` in `js/catalog.js`): `drafting.NAMED_ONLY_FAMILIES`, `AUTO_DFLASH2_NAMED`, `SUPPORTED_FAMILIES` and `settings.DRAFTING_MODES`. A family that gains a drafter menu in Strata's app gets an entry.
- **Options of one family** (`model_config.FAMILY_OPTIONS`, `FAMILY_OPTIONS` in `js/catalog.js`): the `strata launch` flags in `strata_cli/launch/cmd.py` and `settings.py` (`TIER_MODES`, `EFFORT_MODES`, `PLE_MODES`, `LOOP_MODES`, `THINKING_MODES`, `--expert-skip`, `--cpu-coexec`, the budgets). A new flag a family brings goes into the form (user, 2026-12-05: common ones visible, expert ones under Advanced).
- **Hy4.1-Flash** (section 6, "Hy4.1-Flash GGUF builds"): does `cmd.py` still refuse to download `hy4_gguf.canonical(model)` (else `_hy41_launch()` and `setup_then_launch.py` can go), does `hy4_flash.defaults()` still refuse `--gpu-roles` (else roles again), `hy4_gguf.files_of()`, `KV_CHOICES`, `CONTEXTS`, `MAX_PARALLEL`, the setup flags of `install_hy4_flash_gguf()`, the two wrong warnings in `settings.py` (`launch_notes.HY41_LINES`), the name of the run config in `ensure_model()`, `speed_health` in `--status`, does the AMD engine take `--kv int8` now, does `/metrics` still say `drafting` "off" while DFly2.1 runs (else the `hy4flash` part of `metrics._drafter_on()` can go), `PENDING_BUILDS` (`Q3_K`, `SPARK-4Bit`: do they come?).
- **Card limits of the native families** (`cardLimit` of `ENGINES` in `js/catalog.js`): `install_hy4_flash` and `install_inkling2` in `setup.py` (how many cards, which backends, `_multi_gpu_cards`). No temporary Strata workarounds at the moment (the Inkling one was removed with 0.2.20, section 6).
- **`strata install` in the Docker image** (open since 0.2.24, user, 2026-12-02): does `docker exec <container> strata install -- --help` still stop with "this folder has no installer (setup.py)" (`STRATA_INSTALL_DIR=/data/install`, `strata_cli/cli.py` `_install`)? When Strata fixes it, `Launcher.install` goes back to `strata install`. Until then check that `strata launch` still runs `setup.py` the same way (`runner.py`, `STRATA_CONTROL_INSTALL`, `--yes --no-start`), because `Launcher.install` copies it.
- **Builds no longer offered** (refused by `strata launch` from 0.2.24 to 0.2.42, fixed in 0.2.43): does loading `test-inkling` (`UD-IQ1_S`) still work while its files and run config are there, and is the probe's `loadable` true? Without the run config Strata does not count it as installed and says "Inkling-2-Mini has no size UD-IQ1_S".
- **Update button:** a build with an older file must still show the arrow, and the arrow must fetch the newer file (Inkling-2-Mini's `old_files`, `has_newer_file`, the legacy builds; Qwen4 Compact/Balanced v2 → v3 through `strata models update`).
- **Qwen4 on the main engine** (probe field `main_made`): `qwen4_family.main_paths` and `MAIN_SUBDIR` (the folder the Models page gives to the build), and that `strata launch` still moves a run config written for `strata-q4-lite` itself (`runner.py` `move_saved_tier()`, 0.2.34). The supervisor has no move of its own since 0.2.34; if a launch stops moving such configs, Strata's `strata models move-to-main` is the way.
- **DFlash2 notes** (probe fields `dflash2`, `dflash2_note`, `dflash2_hint`, 0.2.33): the fit row keys `dflash2_ready`, `dflash2_note`, `dflash2_hint` in `strata_mcp.py` (`qwen4_family.dflash2_reason`, `dflash2_hint`).
- **Qwen4 v3 update** (`Launcher.tier_update`, 0.2.30/0.2.31): `strata models update` in `strata_cli/cli.py` and `tier_update_cmd.py` (the arguments, the JSON events `progress`/`line`/`result` and their keys, `STEP`), the update text in `screens.py` (`if r.update and r.family == "qwen4-35b-a3b"`, `model_files.STRATA_TIER_UPDATE_TEXT`), `qwen4_family.MODEL_FILES`/`FILES` and the `update_hint` key of the fit row (`strata_mcp.py`). The probe's `build_files` (shard 1 of `gguf_files`) for builds whose file names lack the build id.
- **markdown-it of the chat** (`js/vendor/markdown-it.js`): is a newer version on npm? Then replace the file with `dist/browser/markdown-it.esm.min.mjs` of that version (check the tarball against `dist.integrity`), update `MARKDOWN_IT_VERSION` in `js/markdown.js` and `NOTICE.md` (also the bundled packages and their licenses), run `test/js/markdown.test.mjs`.
- **Newer files of Unsloth's Qwen4 builds** (probe field `shard1_pins`, 0.2.46): `qwen4_family.gguf_shard1_pins()`, `GGUF_SHARD1_ALT`, and `revision`/`repo` in `GGUF_QUANTS`: does `UD-Q8_K_XL` download the newer file by now (then it loses its own `revision`, and the update shows by itself)? Does Strata mark an earlier file itself by now (then drop ours)? Does setup still write `sha256 <hex>` into `<file>.done` only after its check?
- **Progress of an update** (Models page bar, `launcher.setup_progress()`): Strata's setup still prints `<label>: x / y GB (p%)` (`setup.py` `progress_figures`), and `strata models update` sends the SHA-256 check under the download's step name after a `checking …` line?
- **`/metrics`** (`strata/metrics.py`, section 7, "Live figures"): `Service.metrics()` in `terminal/serve/server.py` still has the keys of `ENGINE_KEYS`, `LIVE_KEYS`, `LAST_KEYS`, `TOTAL_KEYS`, the same `live.state` values (`reading`, `generating`, `idle`, `unloaded`) and the same key check? A missing key only empties a figure on the card.
- **Strata's update text** (`model_files.STRATA_UPDATE_TEXT`): still the same words in `strata_cli/launch/screens.py` (`if r.update:`)? The same for `STRATA_TIER_UPDATE_TEXT` (the Qwen4 v3 text).
- **Offered and renamed files** (Inkling-2-Mini, 0.2.23): the `offered`/`update_available` keys of `model_table()` sizes (`tools/strata_mcp.py`), and in `inkling_family.py` `files_of(..., drafter=True)`, `VISION_FILE_V1`, `LEGACY_BUILD_FILES`, `MTP_FILE`, `DSPARK_GGUF_FILE` (the probe's `files`, `old_files`, `retired_files`). A name that disappears only empties its list; the probe does not fail.
- **Groups and plain names** of versions: rebuilt from `app/host/src/lib/native-catalog.ts` (`apps/` up to 0.2.13) (`js/catalog.js`: `VERSION_LABELS`, `EDITIONS`, `groupOf`).
- **Folder of a Strata model:** `models/<tag><Version>`, packs in `packs/<lowercase>` (`Catalog.model_folder`, `strata_control/models_move.py`).
- **Experts on a helper card** (`engine_report.py` `helper_experts_gib` with the number, or for Hy4.1 the share of the layers; `api._helper_experts()`, dashboard tile Experts, since 2026-12-29): `/metrics` `expert_slots`/`expert_cache_mib` count the main card only for Hy4.1-Flash and Qwen3.6; for NemoChonk with `--peer-pool` (0.2.48) the number is the main card's and the MiB are both cards' (`helper_in_cache_mib`: the dashboard subtracts the helper's; line "PEER-POOL … GPU1 x GiB (n experts)"). Still the lines "HY4_FLASH_PEER_TIER … moe=" and "strata-q36: CUDA1: … on the second card"? And does Strata count both cards by now (then drop ours)?
- **Engine log lines** (`strata/engine_report.py`): "slot sessions", "expert cache N slots, X GiB of VRAM", "resident RAM mode: X GiB", "loaded X GiB at", "conversation cache sized from the free RAM", "draft layer loaded", "MiB of VRAM free with everything loaded". Since `v0.2.22` (#7044) Control passes `--conversation-cache-mib N` itself when it can give more than 8 GiB, and the engine then writes no "sized from the free RAM" line; the report reads N from the arguments of the `[strata] … engine started:` line (`serve/server.py`, `StrataEngine`), which also catches a value set by hand. The same line gives, for Hy4-Flash and Inkling-2-Mini, the limits Strata's setup wrote: `--vram-experts-gb`, `--ram-experts-gb` and `--ssd-experts` (`engine_report.NATIVE_FLAGS`; setup.py `install_hy4_flash`, `inkling_expert_flags`; Inkling reads them as GiB, #6792; Hy4's unit not checked). The model page shows them as "Set at the last start" next to Strata's plan.
- **Launch output** (`js/model-state.js`: `PROGRESS`): "Downloading the model files: x of y GB", "Getting the model files", "Downloading the picture reader" (2026-12-10), "Downloading the draft layer".
- **The download queue** (section 7): `setup.py --yes --no-start` still installs without a start, and `runner.py` `setup_args()`/`vision_word()` still hand on what `model_config.setup_flags()` does (a new family or option: add it there)? Does setup still go on beside a loaded model (`credit_running_strata_vram()`), and is there still no lock against a second run?
- **Piece list of a download** (`model_files.part_bytes()`, section 7, "Count of all files of a build"): `setup.py` `_save_pieces()`/`_load_pieces()` still write `<file>.part.chunks` as `{"v": 1, "total", "chunk", "done": [[first, end), ...]}` with piece indices? And does Strata's progress line still leave Inkling's drafter out (`strata_mcp.py` `files_progress()` sums `model` and `vision` only)? If Strata counts it, the second line never shows and can go.
- **RAM estimate** (`js/estimate.js`: `EST`): constants from a `coder IQ1_M` run on the 7900 XTX, engine 0.1.55; rules from `docs/AMD_HIP_PERFORMANCE.md` (4 GiB headroom) and `native-fit.ts` (KV cache). Conversation cache (`conversationCapGib`): up to 8 GiB when the engine sizes it; since `v0.2.22` Control's rule in `strata_control/conversation_cache_size.py` (min of 40 % of the free RAM after the model, ¼ of the RAM or the container limit, 128 GiB; only above 8 GiB; Flash-Next engine only, `serve/server.py` `engine_args`, not Hy4-Flash or Inkling-2-Mini). The UI shows ¼ of `limits.ram_bytes`, at least 8 GiB, as the cap; with `--memory 25g` that stays 8 GiB.
- **Qwen3.6 on two cards** (right since 0.2.45): does a `--gpu-roles` launch still give `[main, peer]`? `strata_control/gpu_roles.py` `order`, `strata_cli/launch/runner.py` `apply_q36_peer`. Up to 0.2.44 the main card ended up as the peer.
- **KV formats of their own** (`model_config.OWN_KV_FORMATS`, `kvChoices` in `js/catalog.js`): `launch/settings.py` `KV_MODES` (what `strata launch --kv` accepts), `inkling_kv_modes`/`safe_inkling_kv`, and in `launch/runner.py` the `qwen35moe` branch that passes `fp32`/`fp16`/`fp8`/`fp4` (of which `launch --kv` takes `fp16` and `fp8`). Qwen4-35B-A3B: `qwen4_family.KV_CHOICES`, `KV_READY`, `KV_BACKENDS` (fp8 CUDA only).
- **Files under a config's name** (`AppState._strata_logs()`, `_strata_files()`: at a rename the logs move and the rest is removed, at a delete all of them are): `launch-presets/<name>.json`, `launch/<name>.json`, `.choices.json`, `.engine.log`, `profiles/launch-<name>.json`, `.launch-<name>.lock`, `.history/launch-<name>`, `runtime/launch-<name>.server.log`, `.host.log` (Strata rotates these two at 10 MB to `.1`; the engine log only grows, so `_rotate_engine_log()` makes it `.1` before a load when it is over 1 MB): still these, still nothing else?
- **Runtime folders:** `runtime` and `procs` must belong to the running user, mode 0700 (`strata_control/runtime.py`).
- **`--plan --output json`:** shape `{"ok", "plan": {...}}` or `{"ok": false, "error": {...}}`.
- **Own GGUF folders** (section 7, "Own GGUF folders"): `strata launch --plan --model-path <folder>` without `--model` must still pick family and version and return them in `plan.model.family`/`plan.model.model`; a refusal in `error.message`.
- **`runtime status` JSON** (section 5, point 5) and the `strata launch` flags the UI passes (`model_config.py`, `launcher.py`).

## 16. On-demand loading (ON_DEMAND=1)

Opt-in: with `ON_DEMAND` unset nothing below runs, and the placeholder
and the proxy behave as before.

**Design, after Ollama's scheduler (`server/sched.go`, `server/routes.go`).** One model loaded at a time, as before.
A request for a configured model that is not loaded waits in a queue (`MAX_QUEUE`) while the model loads; a request
for the loaded model goes straight through. Each request holds a lease on the loaded model until its answer is
complete. The model unloads after `KEEP_ALIVE` without leases (the last request's value counts, as in Ollama; a
request may also send `keep_alive` itself, which is then not passed on to Strata). A swap waits for the leases to end
and requests for the loaded model queue behind a waiting swap, so one model cannot starve another. One worker
thread starts, waits for and stops models; the launcher is never called under the scheduler's lock, and the launcher
never calls back.

**Settings** (`host/startup.py`, read only when `ON_DEMAND` is on): `ON_DEMAND` (1/0), `IDLE_UNLOAD` (1 default, 0
turns the idle unload off; `request_unload` still works), `KEEP_ALIVE` (`5m`, `300`, `-1` = forever), `LOAD_TIMEOUT`
(`5m`, `0` = no limit), `MAX_QUEUE` (`512`).

**Routes** (`web/server.py`, `web/models_api.py`), on the web UI port, key checked (`Authorization: Bearer` or
`x-api-key`, `hmac.compare_digest`) before anything is loaded: `GET /v1/models` and `/models` (llama.cpp status per
model: `loaded`, `loading`, `unloaded`, `failed`), `GET /v1/models/<id>`, `POST /models/load`, `POST /models/unload`
(both with `?wait=1`), `POST /models` and `DELETE /models` (501). The inference paths (`/v1/chat/completions`,
`/v1/completions`, `/v1/messages`, `/v1/responses`, `/v1/embeddings`) are scheduled; other `/v1` paths pass on as
before. The model's name is replaced by Strata's own served id before the request goes on, because Strata's name
rules would refuse some config names that look like its catalog ids.

**Model status.** The list is built from the scheduler's own view, plus Strata's entry for the loaded model (cached a
minute). A failed load marks the model `failed` until a later load succeeds. After a failed load the supervisor
unloads the model before it tries again. A model that Strata stops answering for is restarted on the next request.

**Decisions and their reasons.**
- A model the web UI loads expires like any other (the UI's Load button is not special).
- A client on Strata's own port keeps the model in use: the monitor reads `/v1/status` before an unload.
- Downloads are never started by a request; the files must be on disk (`config_installed`).
- A load nobody waits for is finished, not cancelled, as in Ollama.
- The API does not start models that the start checks refuse (`load_blocked`).

**Not built:** the Ollama-native API (`/api/chat`, `/api/ps`, `/api/tags`) for the "Unloads in N minutes" tooltip in
OpenWebUI. The llama.cpp connection type shows the dot and Eject only.

**Tests:** `test_scheduler.py` (queue, leases, timers, swaps, failures, timeouts, direct-port activity) with a fake
launcher and clock; `test_on_demand_web.py` end to end with the real launcher, `fake_strata.py` (`FAKE_SERVE=1`
starts `fake_strata_server.py` on the model's port, as Strata's server runs detached); `test_models_api.py`;
`test/js/on-demand.test.mjs` for the dashboard line. Not tested here: a real GPU load, Docker builds (no Docker on the
development VM) and OpenWebUI itself.
