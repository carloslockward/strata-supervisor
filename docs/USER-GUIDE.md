# User guide

How to get from a fresh container to a model that answers, and how to work with it day to day. Container
options and building are in the [README](../README.md).

## 1. The idea in short

- The container starts **without a model**. It runs only the web UI (port 8081) and a small placeholder on
  Strata's own port (8080 inside the container) that answers `503 No model loaded in Strata.` The API of a
  loaded model is reachable on the web UI port under `/v1`, or on a port of its own if you add one
  (section 8, "One port or two").
- You keep **several model configs** side by side, one file each. Only **one model is loaded at a time**, and
  only when you press Load. Nothing loads or swaps by itself.
- A model's files are **downloaded on its first load**. After that they stay in `/data` and later loads take
  seconds to a minute.
- The web UI opens on the **Dashboard**. At the top, **Loaded model config** shows live what the loaded model does:
  phase (reading the prompt, thinking, answering), speed in tokens per second (while reading the prompt its read
  speed), queue, and how much of the context the current or last request uses. Below, **Drafter** (how many of the
  drafted tokens the model kept, and what Strata measured at the first start) and
  **Experts** (how many experts sit in VRAM and whether the GPU or the CPU computed the last request's; some models
  report nothing in these two tiles, then they say so). Click the small "?" after a tile's name for a short
  explanation of what it shows; the x or a click elsewhere closes it. Under it,
  **Load** shows how busy each graphics card and the CPU are, with their temperature and the card's power draw when
  the server reports them (the CPU figure is the whole server, all cores, not only
  this container), and **Memory** the VRAM, RAM and swap in use, card for card in the same columns. **Disks**, when you choose
  a disk under Settings, shows how fast it reads (R) and writes (W) and how busy it is. Below, every config with its model and whether the model is downloaded yet.
  The list starts with "My groups": your own groups, and the configs that are in none under "Ungrouped".
  "+ New group" (the last line of that list) makes a group; drag a config into a group, or use "Move to…" in its row.
  "By model" (top right) groups the configs by their model instead. The pencil renames a group, the bin deletes it
  (its configs stay, under "Ungrouped"); a group stays when it becomes empty. A click on a heading folds it; "Ungrouped" starts folded and stays open once you open it. The
  groups, the chosen view and what is folded are kept in `/config/supervisor-settings/`, the same for every browser.
  The search field next to "Model configs" shows only the configs whose name or model contains what you type, also those in a
  folded group; several words can stand in any order, Esc empties it. The Model configs page has the same field.
  It also shows the same groups: what you change on one of the two pages (groups, view, folding) is changed on the other.
  When Strata has a newer file for a config's model, its row says "update available"; a click opens the Models
  page at that file, where the green arrow starts the update. While it runs, the card at the top shows "Update model" with the model,
  the configs it affects and its progress; a download shows there the same way ("Download model"). The rows of those configs
  show the progress too. A green download arrow in a row downloads that config's model without loading it (section 4).
  A click on a config opens it.
  What the dashboard shows is chosen under **Settings**, section Dashboard: Load, Memory, Disks and each tile of the
  loaded model have a switch; "Show all" switches all of them on or off.

## 2. Install on Unraid

### Pick your image

There is one image per graphics card family, built on the matching Strata image. When you install from
Community Applications, Unraid asks which one you want; **Default** is the first row.

| Your card | Pick | Tag | Needs |
| --- | --- | --- | --- |
| NVIDIA RTX 20, 30, 40, 50 (also RTX A / Quadro), driver 580 or newer | Default | `latest` | Nvidia-Driver plugin |
| Older NVIDIA: GTX 10 (Pascal), Tesla P40 / P100, V100, or any NVIDIA card with driver 575 to 579 | `latest-cuda12` | `latest-cuda12` | Nvidia-Driver plugin |
| AMD RX 9000, Radeon AI PRO R9700 (RDNA 4) | `latest-rocm-gfx120x` | `latest-rocm-gfx120x` | nothing extra |
| AMD RX 7900, 7800, 7700, 7600 (RDNA 3) | `latest-rocm-gfx110x` | `latest-rocm-gfx110x` | nothing extra |
| AMD Ryzen AI Max, Strix Halo (Radeon 8060S) | `latest-rocm-gfx1151` | `latest-rocm-gfx1151` | nothing extra |

Not sure which NVIDIA image? Run `nvidia-smi` on the Unraid console: driver 580 or newer and an RTX card means
Default, anything else `latest-cuda12`. Intel Arc is not supported.

Tested on real cards: Default (RTX 3090 + RTX 5060 Ti) and `latest-rocm-gfx110x` (RX 7900 XTX). The others
are built the same way but nobody has run them on a card yet; please report how they work.

The choice also sets **Extra Parameters** (see step 5). To change the image later, edit the container and
change the tag at the end of **Repository**, and set Extra Parameters to match.

### Install

1. NVIDIA only: install the **Nvidia-Driver** plugin and reboot if it asks you to. AMD cards need nothing
   extra; the driver is part of Unraid.
2. Install **strata-supervisor** from Community Applications and pick your image (or add the template
   `unraid/strata-supervisor.xml` by hand; then set the tag in **Repository** yourself).
3. Check the paths before you press Apply:
   - **Strata data** (`/data`): the models live here, 60 to 190 GB each, plus prepared data. Put it on a fast
     disk (an SSD pool) with plenty of room.
   - **Model configs** (`/config`): small TOML files, one per model config.
   - **Own GGUF files** (`/models`): optional, see section 5.
4. Set **Allowed host names** to the server's IP and name, e.g. `192.168.1.10,tower`. The web UI has no login.
   Without this setting a malicious web page you open could reach the UI through a trick called DNS rebinding,
   read the API key and load or unload models. With it, the UI answers only to these names; open it with one of
   them.
5. Leave **Extra Parameters** as the image choice set them:
   - NVIDIA: `--gpus all --ulimit memlock=-1:-1 --shm-size 2g`
   - AMD: `--device /dev/kfd --device /dev/dri --group-add video --ulimit memlock=-1:-1 --shm-size 2g`
6. The template maps one port, **Web UI port** (8081): the web UI and the API both use it. If another
   container already uses 8081, change its host port. A separate API port is optional, see section 8, "One
   port or two". Installs from before v1.0.7 keep their **API port** entry; it still works.

Other Docker hosts: see the `docker run` example in the README.

## 3. First start

1. Open `http://<server>:8081`.
2. Look at **Hardware**:
   - **Start checks** should say "all passed". A red message blocks loading until it is fixed and the container
     is restarted. Usual causes: the wrong image for the card, `--gpus all` (NVIDIA) or the `--device` and
     `--group-add video` flags (AMD) missing in Extra Parameters, the Nvidia-Driver plugin missing, or the driver too old.
   - **System** and **CPU** show the machine as the container sees it (on Unraid the kernel is the host's, the
     "Container OS" is the image's Ubuntu). A value the container cannot read says "unknown"; nothing else is affected.
   - **Graphics cards** lists your cards with the numbers Strata uses (NVIDIA: the `nvidia-smi` numbers), each with
     its architecture, memory, driver, power limit and PCI address, its temperature, and bars for its load, VRAM in use and power draw. The CPU's temperature needs the
     host's sensor driver (on Unraid often the "Dynamix System Temperature" plugin); its power draw is not shown,
     because Docker hides it from every container. A click
     on a card's title folds it down to the two bars (the same in every browser).
   - **Disks** is there once you choose a disk under **Settings** (the gear in the sidebar). Choose the one your models are
     on; on Unraid the web UI cannot find it by itself when the folder is a user share. "Show on Dashboard" puts it on the
     dashboard too. The load is the share of time the disk was working; a fast NVMe disk can still do more at 100 %.
     The bars for read and write are full at the highest speed seen since the container started. The
     figures are the whole server's, not only Strata's. Changes are saved at once, in
     `/config/supervisor-settings/disks.toml`.
   - **Engine backend** shows `cuda` (NVIDIA) or `hip` (AMD).
3. Note the **API key**: the "API key" button in the top bar shows it. Without `API_KEY` in the container
   settings, one is made on the first start and kept in `/data/state/api-key`. It stays the same for every
   model and every restart.
4. At the bottom of the sidebar are the versions. A click on the **Supervisor version** shows the changelog of
   this web UI, **Supervisor** links to this project's GitHub page. **Strata** links to Strata's GitHub page, the
   **Strata version** to that release's notes there.
   After an update the web UI shows once what is new (in whichever browser opens it first); it remembers the
   version it showed in `/config/supervisor-settings/last-seen-version`.

## 4. A model from Strata's list (download)

The normal way: Strata downloads the files itself.

1. **Model configs → New config** (or the `+` next to "Model configs" in the sidebar).
2. In **Model**, tab **Prepared Strata model**, pick a model from the list. It shows the download size,
   `ON DISK` for models already downloaded, and a fit marker for your cards and RAM:
   green "fits", yellow "SSD reads" (only with a RAM budget or "From the model files"), red "too big".
   The choice fills in Family, Version and a name proposal.
3. **Name:** a short lowercase name, e.g. `iq3s-128k`. It names the config file and Strata's preset. You can
   keep several configs for the same model, e.g. `q2-32k` and `q2-128k`. You can change the name later: type a new one
   in the config's **Settings** and press **Save**. The config keeps its place in your dashboard groups, its log
   and its memory figures. While the model is loaded the name is fixed.
4. Set the other sections (see section 6) and press **Save**. **Plan** asks Strata what the current form
   would do, without saving.
5. On the config's **Overview** press **Check download**. Strata answers without changing anything: how much is
   still to download (model, draft layer, picture reader) and warnings such as "tight fit" or "more than the
   model was trained on". Make sure the disk has that much room.
6. Press **Load**. The state reads **loading (downloading)** while files come in, then **loading** while Strata
   checks, prepares and loads. The first time takes long; later loads are quick. Strata's progress bar counts the
   model files. When it is full but more files still come (Inkling-2-Mini's drafter, for example), a second line
   below it, "all files of this build", counts everything.
7. When the state is **ready**, the model answers on the API port.

**Interrupting a download is fine.** Press **Cancel** while it loads. The next load continues where it stopped.

### Download without loading: the Downloads page

You can also fetch a model now and load it later, while another model is loaded and keeps answering:

- The **download arrow** of a config (Dashboard, Model configs, the config's own page) is there while something of its
  model is missing. It puts the model into the download queue.
- The **Downloads** page in the sidebar shows what downloads now, the queue behind it, and how the last ones ended. Its icon
  has a yellow arrow and a number while something downloads or waits. One model downloads at a time: Strata already uses many
  connections for one.
- **Order:** drag a waiting entry, or use its arrows.
- **Pause** on the running entry stops it and starts the next one. The paused one goes to place 1 and waits until you
  press its green arrow; it goes on where it stopped. **Pause queue** and **Continue queue** do the same for everything.
- **Cancel** asks whether what is downloaded so far stays, so that the next try goes on there, or is deleted. Files other
  models use are never deleted, nor a model that was complete before.
- **Not enough space:** the page asks before it queues such a model. It does not start, it waits paused with "no space".
  Free some space, then press its green arrow. 5 GB are always kept free.
- Updates of model files (the green arrow on the Models page) go through the same queue. An update waits while a model of the
  same family is loaded ("waiting: unload … first") and holds up nothing behind it.
- **Settings**, section Downloads: switch off "Download while a model is loaded", and the queue waits until the model is
  unloaded. "Download only at certain times" lets it run only between two times, also over midnight. What is running at the end
  stops and goes on by itself the next time (pieces that were not finished are downloaded again). A model you load is always
  downloaded at once. The times are in the container's time zone: Unraid passes on the server's; with plain Docker add
  `-e TZ=Europe/Vienna` (your zone) or `-v /etc/localtime:/etc/localtime:ro`. The section shows the container's clock.
- While something downloads, no other model can be loaded. Pause it, load, then continue it: both go on together.
- The queue is empty after a restart of the container; what was downloaded so far stays on the disk.
- For Qwen4-35B-A3B with the DFlash2 drafter, that drafter is still fetched at the first load.

A download reads and writes a lot. A model that reads its experts from the same SSD may answer more slowly meanwhile.

Downloaded files go to `/data/Strata-data/models/` (models), `/data/Strata-data/mtp/` (draft layers) and
`/data/Strata-data/packs/` (prepared data).

## 5. GGUF files you already have

Strata runs only its own model families (see Strata's `docs/MODELS.md`); an arbitrary GGUF does not work.
If you already have the files of such a model, Strata can use them instead of downloading.

1. Put each model into its own folder on the host, with the shards directly in it:
   ```
   /mnt/user/gguf/IQ3_S/
     Qwen...-IQ3_S-00001-of-00002.gguf
     Qwen...-IQ3_S-00002-of-00002.gguf
   ```
2. Set **Own GGUF files** in the container settings to the parent folder, here `/mnt/user/gguf`. It is mounted
   at `/models`.
3. **New config** → tab **GGUF file** → pick the folder. The UI asks Strata which model the files are and fills
   in Family and Version. If Strata does not recognise them, its reason is shown under the folder and you choose
   Family and Version yourself. Folders that cannot be used are greyed out with the reason.
4. **Check download** should say that the model itself is not downloaded. Strata still writes prepared data
   (tens of GB) and, if missing, the draft layer (about 5 GB) into `/data`.
5. Load as usual.

Model folders that Strata downloaded elsewhere (desktop app, another server) can also be copied into
`/data/Strata-data/models/` with their original names; Strata finds them there. This way is not tested with
this web UI yet.

## 6. The settings explained

| Field | What it does |
| --- | --- |
| Context | How much text the model keeps at once: `32k`, `64k`, `128k`, ... The hint below shows the maximum the model was trained on. More context needs more VRAM on **every** card. Above the trained length the field turns yellow: Strata allows it but answers may get less reliable. |
| KV format | How the conversation memory is stored. `int8` is the default. `k8v4` needs 23 % less, `q4_0` about half (slightly worse on long documents), `fp16` twice as much. For long contexts try `k8v4` first. |
| Pictures (vision) | `off` saves memory. `on` lets the model read pictures. `gpu` or `cpu` decides where the picture reader runs. |
| Draft layer (MTP) | Makes answers faster. `off` saves about 1 GB VRAM. |
| Drafter | Only for the Coder (and Qwen4-35B-A3B, below). **Strata's choice** takes DFlash2, a separate small drafting model, on RTX 4090 and RTX 50 cards (Strata measured it faster there) and the draft layer everywhere else; **the draft layer (MTP)** or **DFlash2** (its drafter is downloaded once) by name. With the draft layer off there is no drafter to choose. |
| Parallel requests | How many requests are answered at the same time. `0` lets Strata fit it to the cards. |
| Cards | **Strata's choice** (Strata picks the cards when the model loads), or a role per card: **main**, **helper** or **off**, with exactly one card main. "Only 0" uses only card 0, "Split over all cards" uses all. Picking a role on a card leaves Strata's choice; the estimates assume the card with the most VRAM as main. Splitting adds the second card's VRAM, so more experts fit on the cards. A slow second card can also slow things down, so compare. |
| VRAM reserve | VRAM left free for other programs. "First card" is the first card **in Strata's order** (helpers first, main last); the labels name the card. Empty means Strata's default. |
| RAM mode | How Strata keeps the experts in RAM, see below. |
| Advanced | Extra engine settings, one `KEY=VALUE` per line, passed as `--set`. Settings the form sets itself (port, cards, RAM mode, VRAM reserve, ...) are refused here. |
| Notes | Free text for you. |

### RAM modes

| Mode | RAM need | When to use |
| --- | --- | --- |
| Normal | the most: all experts, also those on the cards | the model's experts plus about 10 GB fit into RAM easily |
| Only what no card holds | much less: only experts that are not on a card | the usual choice when RAM is tight; no reads from the SSD |
| RAM budget | at most N GiB, the rest is read from the SSD when needed | when even the previous mode does not fit; can be slower |
| From the model files | no fixed amount; the system frees it when other programs need RAM | the least fixed RAM; can be slower |

The budget can be at most the RAM plus swap the container may use; the form shows both. The GB estimates next
to the modes are rough.

If you limit the container's RAM (Extra Parameters `--memory 25g --memory-swap -1`, for example), the UI takes
the limit into account.

### Qwen3.6-35B-A3B

Strata runs Qwen3.6-35B-A3B (versions `UD-Q4_K_XL`, `UD-Q6_K_XL`, `Q8_0`) on an engine of its own. Some settings
work differently for it, and the form adapts when you pick it:

- **Cards:** the main card runs the model. On NVIDIA a second card as **helper** can hold more of the experts (since
  Strata 0.2.45; before, Strata swapped the two cards). That can be faster when only a small part of them fits on the main
  card. RAM still holds a copy of all of them. Try both: with `UD-Q4_K_XL` an RTX 3090 alone wrote 162 tokens per second, with
  an RTX 5060 Ti as helper 124. A new config starts on the main card only. On AMD it is one card.
- **KV format** of its own: `fp32` (Strata's default), `fp16` (half the context cache) or `fp8` (a quarter).
- **No RAM modes, no VRAM reserve.** The engine keeps every expert it can on the main card. When
  not all fit, it keeps a copy of every expert in RAM (page-locked, so swap does not help). The fit marker
  says "too big" when that copy does not fit the container's RAM.
- **To leave VRAM free** for other programs, put `expert-vram=12` (GiB for the experts on the card) under
  **Advanced**.
- Context, pictures, draft layer and parallel requests work as usual. Each request slot keeps its own context
  cache on the card (about 1.4 GiB per 32K), so more parallel requests leave less room for the experts.

### Tencent Hy4-Flash and Inkling-2-Mini

Strata runs these two models on engine programs of their own, with their own model files (`.strata`; Inkling-2-Mini
also comes as GGUF builds since Strata 0.2.20).
The form adapts when you pick one:

- **KV format:** Hy4-Flash has none. Inkling-2-Mini: Strata's default (`fp8` on NVIDIA, `fp16` elsewhere), `fp16` or
  `fp8`; on NVIDIA also `k8v8` and `k8v4`.
- **No RAM modes, no VRAM reserve.** The engine places the experts itself: on the card, in RAM, and
  what does not fit is read from the SSD while the model answers (much slower). The model page shows where Strata
  places them on your computer, and the fit marker says "SSD reads" when a lot comes from the SSD.
- **Pictures** are on or off. **Drafter**: Strata's choice by default, or off. Hy4-Flash's is built into the model
  file and always used. Inkling-2-Mini's is DFlash 2, an extra file Strata downloads with the model
  (`dflash2.safetensors`, about 0.55 GB); without that file the model runs without a drafter.
  For Inkling-2-Mini Strata measures at the first start whether the drafter makes answers faster on your card and
  keeps it only then; that first start takes a few minutes longer. When the model is split over several NVIDIA cards,
  Inkling-2-Mini runs without the drafter.
- **Cards:** both models (Hy4-Flash: Hy4.0) can use several cards (Strata 0.2.20): Hy4-Flash up to 4, Inkling-2-Mini up to 4 NVIDIA
  cards or 2 AMD cards. Strata leaves out the cards beyond that, and the main card could be one of them, so the form
  warns when more cards are on.
- **Hy4-Flash** (`SQ-64`, `SQ-96`, `SQ-128`, Hy4.0): since Strata 0.2.43 these builds can no longer be downloaded; what
  this section says about Hy4-Flash is for files you already have. The model is very large, and every build
  also needs the 68 GB Engram file, which the engine reads from the SSD all the time (it needs a fast SSD). It runs
  answers one request at a time. SQ-64 is meant for 64 GB of RAM; with less, most of it comes from
  the SSD.
- **Inkling-2-Mini** (`SQ-10`, `SQ-15`, `SQ-20`, 10 to 19 GB) fits on one 24 GB card. Two GGUF builds are the same
  model in GGUF form: `GSQ-RCO-IQ3_S` (11.4 GB) and Unsloth's `UD-Q4_K_XL` (17.6 GB). Up to 64 parallel requests.
  Since Strata 0.2.23 the other Unsloth builds (`UD-IQ1_S` to `UD-Q8_K_XL`) are no longer offered and cannot be
  downloaded again. A yellow "no longer offered" means a downloaded build still loads; a red "cannot be loaded" means
  Strata refuses to load it although its files are on disk (Strata 0.2.24 to 0.2.42 did that for these builds): pick
  another version for that config. A build that still uses a file from before 0.2.23 (the old `SQ-20` or the old picture reader) shows "update
  available": Strata has a newer file, the old one keeps working. Click it: on the Models page the old file has a
  green download arrow. It runs Strata's setup for that model again, which downloads the newer file (and the
  DFlash 2 drafter if it is missing); the old file stays until you delete it. A bar under the file shows the
  download. Messages from Strata start with
  "Strata info:" or "Strata error:", messages of this web UI with "Strata Supervisor info:" or "Strata Supervisor error:".
- All builds of one model are in one folder (`/data/Strata-data/models/hy4-flash` or `.../inkling-2-mini`). The
  Models page lists its files one by one, so you can delete one build. Some files are shared by all builds:
  Hy4-Flash's Engram file, the picture reader (`…-Vision.strata`, for Inkling-2-Mini `…-Vision-v2.strata`) and
  Inkling-2-Mini's drafter (`dflash2.safetensors`). Delete them only when you remove the last build that uses them.
  Files from older Strata versions: Inkling-2-Mini's old picture reader (`Inkling-2-Mini-Vision.strata`) is still
  used while the new one is not there. The old drafters (`mtp.safetensors`, `dspark-Inkling-2-Mini-Q8_0.gguf`) are
  marked "old drafter, not used since Strata 0.2.23" and can be deleted.
- The Hy4-Flash points above are about the older Hy4.0. For the new model see the next section.

### Tencent Hy4.1-Flash

Strata 0.2.43 replaces Hy4.0 with Hy4.1-Flash: `IQ2_CH` "Compact", `IQ2_AH` "Balanced" and `Q4_K_M` "Full quality".
Strata 0.2.45 adds ISTA-DASLab's `GSQ-RCO-IQ2_XXS`, `-IQ2_S`, `-Q2_K_XL` and `-Q3_K_S`, and Xylolabs' `IQ2_M`, `IQ3_XXS`,
`IQ3_S` and `IQ4_XS`.
`IQ2_CH` is tested on an AMD RX 7900 XTX with 45 GB of RAM for the container: about 6 to 7 tokens per second, 36 GB of RAM
in use (Strata 0.2.45). The first start took 7.5 minutes (Strata 0.2.44), because Strata checks a 63 GB file once; later ones
about 4 minutes. With Strata 0.2.45 it also ran on NVIDIA with 30 GB of RAM for the container: 2 to 6 tokens per second on an RTX 3090
alone, 23 to 31 with an RTX 5060 Ti as helper. The other builds are not tested.

- **Size:** `IQ2_CH` is a download of about 128 GB, `Q4_K_M` about 170 GB. Strata also wants about 40 GB of free space to
  prepare the model. It names 64, 80 and 128 GB of RAM for these three builds; with less, more is read from the SSD, which is slow.
  The GSQ-RCO builds are 44, 54, 59 and 69 GB (48, 64, 64 and 80 GB of RAM). They share one Engram table of 127 GB, so the first
  of them is a download of about 173 GB or more, each further one only its own file. Since Strata 0.2.47 you can choose a
  smaller table instead (section 2, **Engram table**): `IQ4_NL` with 36 GB, 91 GB less, a little less exact. With both on
  the disk each config uses the one it names.
- **Loading** works like any other model. The first load downloads the files with Strata's setup and then starts the
  model. You can cancel it; the next load goes on where it stopped. **Check download** and **Plan** say how much is still
  missing, and show Strata's plan once the files are there.
- **Cards:** the main card, and since Strata 0.2.45 a second one as **helper** when both are NVIDIA or both AMD; it holds
  more of the experts, which helps a lot when they do not fit into VRAM and RAM. Two at most. A new config starts on the main card
  only. Two AMD cards are not tested; up to Strata 0.2.46 two unlike ones could compute on the slower one.
- **Thinking effort** (section 2): off or high, for the first three builds also low and max; high by default. A request to
  the API can still ask for another level.
- **KV format:** leave it on Strata's choice: `int8`, or `fp16` where Strata's engine has no `int8`. AMD RX 7000 has it
  since Strata 0.2.45. **Context:** 4K to 1M.
- **Slower than usual?** Restart the container, then load this model first. Files of models loaded before can stay in the
  container's memory cache; Strata's engine then takes less RAM and reads more from the SSD. In our test (AMD, 45 GB for the
  container) that meant 2 instead of 6 to 7 tokens per second.
- **Parallel requests:** 0 means one at a time, the fastest for one user. Up to 16.
- **Drafting:** on by default with DFly2.1, a small extra file (0.9 GB) that comes with the download. You can choose the
  model's own draft layer instead, or switch drafting off.
- **Pictures:** Strata puts the picture reader on a card of 22 GB and more, else on the CPU. You can choose the place yourself.
- **Advanced:** whether RAM holds a copy of every expert or only those the card does not hold, how much VRAM the experts
  get, how much of the context cache stays on the card (see "Settings of several models" below), and how many tokens the
  drafter guesses.
- **Parked conversations:** since Strata 0.2.45 the engine keeps earlier conversations on the SSD, up to 32 GB in
  `/data/Strata-data/sessions/hy4-flash`. The Models page and the dashboard show their size and can delete them.
  To switch that off, put `session-cache-dir=off` under **Advanced**. (Qwen4-35B-A3B did the same with Strata 0.2.47 only, see there.)
- **Dashboard:** while it runs, a line from Strata sums up where the experts are, the context cache and the drafter, and
  warns when another program takes VRAM.
- **Your own files:** put both parts of one build into a folder under `/models`, the picture reader (`mmproj-…`) and the
  drafter (`…DFly2.1…`) beside them, and choose the folder under **GGUF file**. A GSQ-RCO build is one file and needs its
  Engram table (`Hy4.1-flash-Engram-BF16.gguf`, `Hy4.1-flash-Engram-IQ4_NL.gguf` or `ngram.gguf`) in the same folder.
- **Deleting:** the builds share their second part (63 GB, Xylolabs' builds one of 36 GB). It is stored once, and deleting one build keeps it for the others. The Engram table
  of the GSQ-RCO builds is a file of its own on the Models page: delete it only with the last of them.

### Settings of several models

New in Strata 0.2.45, under **Advanced**. Empty means Strata's choice.

- **Tokens per picture** (Qwen3.8-Flash-Next, Qwen3.6, Ornith, Qwen4-35B-A3B): the most tokens one picture becomes. More, for
  example 1024, helps with small print and takes longer, on the CPU most of all.
- **Context cache on the card** (Qwen4-35B-A3B, NemoChonk, Hy4.1-Flash): keeps only so many tokens of the context cache on the
  card and the rest in RAM. For long contexts on a small card; it can be slower.
- **Growing context cache** (Qwen4-35B-A3B, NemoChonk): the cache takes VRAM only as the context fills.

### inclusionAI Ling-3.2-Air and Qwen4-35B-A3B

Two more models on engine programs of their own (Strata 0.2.25 and 0.2.26). They run on **one card**, the main one,
when you give the cards roles. With "Strata's choice" Strata decides: with an RTX 3090 and an RTX 5060 Ti it split Qwen4 over both
and left the drafter off (`Compact`: 73 to 79 tokens per second, on the RTX 3090 alone 117 to 142). What does not fit on the card stays in RAM (and for Ling also on the SSD). Like Hy4-Flash and Inkling-2-Mini they have no
RAM modes and no VRAM reserve, and all builds of one model are in one folder
(`/data/Strata-data/models/ling-3.2-air` or `.../qwen4-35b-a3b`).

- **MTP file:** a small extra file that drafts several words per step; the answer stays the same. Strata's choice
  (auto) lets the engine load it only where it pays; on or off forces it.
- **Their own settings.** Empty always means Strata's choice. Shown in section 2 ("Run"):
  - Ling-3.2-Air **Thinking** (on or off; off by default).
  - Qwen4-35B-A3B **Thinking effort** (off, low, high, xhigh; high by default).
  A request to the API can still ask for another level.
  - Qwen4-35B-A3B **Drafter**: Strata's choice (the MTP file) or **DFlash2**, a separate small drafting model
    (0.8 GB, downloaded once): faster for code, JSON and tool calls, chat can be a little slower. Strata decides where
    it runs (since Strata 0.2.33 NVIDIA, AMD RX 6000 and newer, Intel); elsewhere the choice is greyed out with
    Strata's reason, and where Strata measured it slower the note says so.
  Under **Advanced**:
  - Ling-3.2-Air: **memory tier** (A all in VRAM, B VRAM + RAM, C also the SSD), **VRAM budget** and **RAM budget**
    in GiB, **Turbo SSD** (tier C only: faster, may change the answers), **expert skip** (faster, about one word in
    60 differs), **CPU threads for experts**.
  - Qwen4-35B-A3B: **Tensor parallelism** (see "Two NVIDIA cards together" below), the **PLE table** and **Loop** (the model goes over its reasoning twice: slower, off by default; one request at a time).
    The PLE table depends on the build: Strata's own builds take `q4` (11.5 GB) or `q8` (21.8 GB, more exact; Strata
    takes `q8` when your RAM holds it). ISTA-DASLab's K-quant builds and `GSQ-RCO-IQ3_S` take their own table (`Q8_0`,
    21.8 GB) or the **full-precision** one (BF16, 41 GB, about 19 GB more to download; slightly closer to the original
    model on the larger builds). Strata keeps the last choice for later starts, and reads the BF16 table from the disk
    when your RAM does not hold it (replies then start a little slower). The other GGUF builds have no choice, and the
    field is hidden for them.
- **Two NVIDIA cards together** (Tensor parallelism, under **Advanced**; Strata 0.2.49; Qwen4-35B-A3B, NemoChonk-Nano-95B-A7B and
  Muse-Glimmer 1.5 30B): both cards work on every layer at the same time, instead of one after the other. It is made for two equal
  cards, needs exactly two and answers one request at a time; the form warns when that does not fit. With Strata's choice Qwen4 does
  it by itself on two equal cards when Strata chooses the cards, Muse-Glimmer on two equal RTX 50 cards, and NemoChonk does not. For
  Qwen4 **on** also lets you switch on a second card in section 3, and it does not go together with Loop. NemoChonk does it only with
  pictures off; else, and with unequal cards, the second card holds part of the experts as before. We have no two equal cards: with an
  RTX 3090 and an RTX 5060 Ti **on** worked for Qwen4 and Muse-Glimmer, without being clearly faster; equal cards are not tested.
- **Ling-3.2-Air** (`SQ-96`, about 89 GB download) answers one request at a time. With less RAM than the model, part of
  it is read from the SSD (tier C), which is slow: on a 24 GB card with 45 GB for the container and a USB SSD it gave
  well under 1 token per second. Strata downloads the big file in two parts and joins them on the disk; while it
  joins, nothing comes over the network, and it needs room for both for a while.
  **Pictures:** with **on** Strata reads them on the card when the card reports 24 GB of VRAM or more, else on the CPU;
  **on, reader on the card** and **on, reader on the CPU** choose yourself. On the card the reader takes
  VRAM only while it reads a picture (up to Strata 0.2.46 about 1.6 GB were kept free for it); on the CPU it takes about 1 GB of RAM, and big pictures are scaled down to about 1 megapixel.
  Strata keeps two things for a downloaded model: the last place you chose, also when you go back to **on**, and the
  scaling, also after a change from the CPU to the card.
- **Qwen4-35B-A3B** (pictures on or off): Strata's builds `Compact` (12 to 16 GB cards), `Balanced` (24 GB) and `Ultra` (32 GB and more),
  Unsloth's GGUF builds `UD-IQ3_XXS`, `UD-IQ4_XS`, `UD-Q4_K_M`, `UD-Q4_K_XL`, `UD-Q5_K_XL`, `UD-Q6_K_XL` and `UD-Q8_K_XL`,
  since Strata 0.2.49 also `UD-IQ2_XS`, `UD-IQ2_S`, `UD-IQ2_M`, `UD-Q2_K_XL`, `UD-IQ3_S`, `UD-Q3_K_XL`, `UD-IQ4_NL`, `UD-Q4_K_S`, `UD-Q5_K_S`,
  `UD-Q5_K_M`, `UD-Q6_K` and `Q8_0` (model files from 13.0 to 38.2 GB),
  ISTA-DASLab's GGUF builds `GSQ-RCO-IQ2_S` (13.4 GB), `GSQ-RCO-Q2_K_XL`, `GSQ-RCO-IQ3_XXS` (15.5 GB) and `GSQ-RCO-IQ3_S`
  (16.6 GB; NVIDIA and AMD only, with the draft layer inside the model file), their K-quant builds `GSQ-RCO-Q3_K_XXS`
  (14.5 GB, for 16 GB cards), `GSQ-RCO-Q3_K` (16.6 GB), `GSQ-RCO-Q3_K_XL` (18.8 GB, 24 GB cards) and `GSQ-RCO-Q4_K_S`
  (20.9 GB, the best of them; each with its own draft layer), SC117's `GSQ-RCO-IQ2_S-abliterated` and
  `GSQ-RCO-IQ3_XXS-abliterated` (fewer refusals) and UkisAI's Swift fine-tune `UkisAI-GSQ-RCO-IQ2_S`, `-Q2_K_XL`,
  `-IQ3_XXS` and `-IQ3_S` (its model file is named `Swift-Qwen4-35B-A3B-…`), all
  up to 1M context. KV format: `int8` (Strata's default), `fp16`, `k8v4`, `q4_0`, and on NVIDIA `fp8`. All builds read
  pictures. Strata's own builds answer up to 8 requests at once on its main engine (with "Parallel requests" at 0
  Strata fits the number to the card on NVIDIA and takes 1 on AMD; with Loop on one at a time); the GGUF builds answer
  one at a time.
  Both need Strata's newer Qwen4 engine (0.1.75), which this image brings; with an older one the form says so. The GGUF
  builds share their second file (the PLE table) where Unsloth made it the same: `UD-IQ3_XXS`, `UD-IQ4_XS` and
  `UD-Q4_K_XL` use one, `UD-Q6_K_XL`, `UD-Q8_K_XL` and the three `GSQ-RCO` builds another, `UD-Q5_K_XL` its own; the Models page lists a shared
  one as a file of its own below the builds. For a GGUF build Strata makes some
  files of its own after the download (`trunk40-<version>.gguf`, about as big as the model file, `trunk40.gguf` for
  `UD-Q4_K_XL`; the folder `mtp-rt`, `mtp-rt-blk40` for the `GSQ-RCO` builds; and `expert-profile-….bin`); the Models page shows them as used by your config. The first load of a GGUF build
  takes several minutes.
- **Qwen4-35B-A3B v3** (Strata 0.2.30): `Compact` and `Balanced` have a newer file, v3 (Compact 15.3 GB, Balanced
  24.9 GB). A v2 file you downloaded earlier keeps working; its config then shows "update available", also on the
  Dashboard, where a click on it opens the Models page at that file. On the Models page
  the v2 file has the green download arrow: it runs Strata's own update (`strata models update`), which updates the
  Qwen4 engine first when needed, downloads v3 next to v2, checks it, puts it in place and deletes v2 last. If anything
  fails, v2 keeps working. A bar under the file shows the download and then the check. On AMD cards where v3 no longer
  fits the card, Strata adds "v3 may run slower on this PC."; then it is your choice.
- **Newer files of Unsloth's Qwen4 builds** (since Strata 0.2.46): Unsloth published most of its `UD-` builds again
  ("Dynamic v3.5"). A file you downloaded earlier keeps working, and Strata loads it as before. Its config shows
  "update available", and on the Models page the file has the green download arrow. The update downloads the whole model
  file (17.3 GB for `UD-IQ3_XXS`), checks it, deletes the old file last and prepares the new one for the engine. If the
  download fails or the container stops meanwhile, the old file comes back. The next try goes on where the download
  stopped, if Strata picks the same download source again (it takes the faster of two each time). It needs free space for the new file and for the file Strata makes from it, about twice the model file; with
  too little it waits paused on the Downloads page. `UD-Q8_K_XL` has its update since Strata 0.2.48 (41.7 GB).
- **Parked conversations of Qwen4-35B-A3B:** while the model runs, the engine can move earlier conversations to the SSD, into
  `/data/Strata-data/conversation-spill`. Strata 0.2.47 also kept them after a restart; since Strata 0.2.48 it no longer does. What 0.2.47 left there (up to
  32 GB) is not used any more: the Models page and the dashboard show its size and can delete it. To switch the moving to the SSD off, put `conversation-spill-mib=0` under **Advanced**.
- **Qwen4-35B-A3B on Strata's main engine** (Strata 0.2.34): Strata runs `Compact`, `Balanced` and `Ultra` on its
  main engine on every card (NVIDIA since Strata 0.2.32, AMD since 0.2.34), also with several requests at once. For
  that Strata converts the build once from the files on the disk into the folder `main/<build>` beside them (about
  1 to 2 minutes and 10 GB for `Compact`, nothing is downloaded). A new download and the v3 update do it by themselves;
  a build that was set up for Strata's older engine is converted at its next load (the Logs page shows Strata's lines
  for it). The Models page lists `main/<build>` with its build; deleting it makes Strata convert again at the next
  load.

### Mistral 5 NemoChonk-Nano-95B-A7B

A model on an engine program of its own (Strata 0.2.35). Strata offers it only where an engine for your card ships:
in this image NVIDIA cards (`cuda13`, `cuda12`) and AMD RX 7000 and RX 6000 (`rocm-gfx110x`), since Strata 0.2.42 also
RX 9000 / R9700 (`rocm-gfx120x`) and Strix Halo (`rocm-gfx1151`). Like the other models with an engine of their own it has no RAM modes and no VRAM
reserve, and all its builds are in one folder (`/data/Strata-data/models/nemochonk`).

- **Builds:** `Ultra` (about 51 GB, closest to the full model) and `Compact` (about 38 GB), and since
  Strata 0.2.41 Kujirachan's `CHiPS-Ultra` and `CHiPS-Compact` in the same sizes (fewer refusals). Since Strata 0.2.42 also
  ISTA-DASLab's GGUF builds, which Strata recommends: `GSQ-RCO-IQ3_S` (40.0 GB, the best of them), `-IQ3_XXS` (37.0 GB),
  `-IQ2_S` (34.1 GB), `-IQ2_XS` (31.1 GB) and `-IQ2_XXS` (28.1 GB, the smallest). The drafter and the picture reader are
  the same files for all builds. The picture reader
  (1.7 GB) is downloaded with pictures on. With **on** Strata runs it on the card, since Strata 0.2.47 on cards of
  every size; **on, reader on the card** and **on, reader on the CPU** choose yourself. On the card pictures are faster, and it takes
  VRAM only while it reads one; on the CPU it takes about 2 GB of RAM. A
  folder `tokenizer` (about 55 MB) belongs to all builds. Context up to 1M (`128k` is Strata's default).
- **Parallel requests:** 0 means one at a time. Since Strata 0.2.48 up to 4 at once, on **one** NVIDIA card. The drafter is then off,
  a picture waits until the other requests are done, and every request needs room for its own context. With more than one card on, the form shows
  a yellow warning until you go back to 0 or 1 or leave only one card on. Two cards, a growing context cache
  that is switched off, and a fixed **Context cache on the card** do not go together with it.
- **Drafter (DMTP5):** a 1.1 GB file that drafts several words per step; the answer stays the same. Since Strata
  0.2.36 it is on by default on the cards that draft with it (for example RTX 3090 and 4090, RTX 5060 Ti 16 GB and
  bigger, RX 7900 XT / XTX); the form shows Strata's choice for your card. It is downloaded with the model when it is
  on. A model downloaded without it (with Strata 0.2.35, or for several requests at once) starts without it until you choose **on**; on a card that does not draft
  with it, Strata ignores **on**.
- **Thinking effort** (section 2): off, low, high or max; high by default. A request to the API can still ask for
  another level.
- **Memory:** the engine fills the card with the most-used experts and keeps the rest in RAM; it reads from the SSD
  only when the card and RAM together are too small. When there is room it keeps a copy of every expert in RAM, so it takes
  much more than it needs at least (`GSQ-RCO-IQ2_XXS` on a 24 GB card: at least 7 GB, up to 26 GB); the fit text shows
  both. There is no memory tier to choose: Strata's builds plan it themselves.
- **KV format** (since Strata 0.2.47): with Strata's choice the engine takes `bf16`, and a smaller format when memory is tight; `bf16`
  chosen by you always stays `bf16`. `q8_0` and `fp8` take about 60 % of its space, `q4_0` about 40 %.
  `fp8` needs an RTX 50 card; on others the engine takes `q8_0` instead.
  That leaves more VRAM for the experts at long contexts.
- **GPU memory for other apps** (section 4, the first VRAM field): MiB kept free on each card the model uses. Empty
  lets the engine fill the card almost completely. If the card also drives a display or other programs use it, set
  1 to 2 GB here: without it the picture reader may find no room and the start stops with "out of memory".
- **Cards:** the strongest card as main. A second NVIDIA card as **helper** holds part of the experts. When both together hold
  all of them, the model needs much less RAM: `GSQ-RCO-IQ2_XXS` on an RTX 3090 and an RTX 5060 Ti about 3 GB instead of 26.
  Two at most. With two AMD cards Strata uses the second one since 0.2.47; not tested by us. Users of Strata reported nonsense words
  there up to 0.2.48; Strata says 0.2.49 fixes it. If you still see that, set the second card to off.
- **RAM limit for experts** (under **Advanced**, since Strata 0.2.49): the most RAM in GiB the experts may take. It only lowers what
  Strata would take; what then fits neither on the cards nor in RAM is read from the SSD.

### Meta Muse-Glimmer 1.5 30B

A model on an engine program of its own (Strata 0.2.38). Unlike the others it is not made of experts: all of it belongs
on the card, and what does not fit there is computed by the CPU from RAM, which is slower. So it needs little RAM when
it fits, and there are no RAM modes. All its builds are in one folder
(`/data/Strata-data/models/glimmer`).

- **Builds:** ISTA-DASLab's `GSQ-RCO-IQ2_XS` (11.0 GB), `-IQ2_S` (11.8 GB), `-IQ3_XXS` (12.6 GB) and `-IQ3_S` (13.4 GB);
  Unsloth's `NVFP4` (16.4 GB), `UD-Q4_K_XL` and `UD-IQ4_XS` (15.7 GB), `UD-Q5_K_XL` (21.8 GB), `UD-Q6_K_XL` (26.2 GB),
  `Q8_0` (29.6 GB) and `BF16` (55.7 GB); Meta's `INT4-Q4_K` (15.7 GB); since Strata 0.2.41 Kujirachan's
  CHiPS versions of the ISTA-DASLab and Unsloth builds in the same sizes (`GSQ-RCO-CHiPS-…`, `CHiPS-…`; fewer refusals).
  Strata recommends `GSQ-RCO-IQ2_XS` for 12 GB
  cards, `GSQ-RCO-IQ3_XXS` for 16 GB, `GSQ-RCO-IQ3_S` for 24 GB and `UD-Q6_K_XL` from 30 GB. The drafter (1.6 GB) and
  the picture reader (2.1 GB) come on top. The badge "partly on CPU" in the list means the build does not fit on the
  biggest card alone.
- **Context** up to 1M (`128k` is Strata's default). **KV format:** Strata's choice follows the card and the context;
  `fp16`, `q8_0`, `q5_0`, `q4_1`, `nvfp4` and `q4_0` set it by hand.
- **Drafter (DFlash-2):** a small model that drafts several words per step; the answer stays the same. Strata turns it
  on from about 15 GB of VRAM, on 12 GB cards only with `GSQ-RCO-IQ2_XS`. For a downloaded model Strata keeps the last
  choice: after **off**, choose **on** to get it back.
- **Pictures:** with **on** Strata reads them on the card, since Strata 0.2.49 on cards of every size; **on, reader on the card**
  and **on, reader on the CPU** choose yourself. On the card the reader stays in VRAM after the first picture when there is room (about 4 GB), else it takes VRAM only while it reads one;
  on the CPU it takes about 2 GB of RAM. On AMD cards this works since Strata 0.2.39; before, pictures were always read on the CPU.
- **Thinking effort** (section 2): low, medium, high or xhigh; xhigh by default. It cannot be switched off. A request to
  the API can still ask for another level.
- **GPU memory for other apps** (section 4, NVIDIA only, since Strata 0.2.49): MiB kept free on each card the model uses.
- **Parallel requests:** up to 64, one at a time by default; on NVIDIA since Strata 0.2.49 also with several cards, on AMD with one. Each one needs room for its own context.
- **Cards:** a new config starts on the main card only. A second card as helper splits the model over both by their
  memory, for the bigger builds; a build that fits on one card is faster there (`GSQ-RCO-IQ3_S`: 143 tokens per second on an
  RTX 3090, 104 with an RTX 5060 Ti as helper). The main card holds the last part and the drafter. Up to 8 NVIDIA cards
  since Strata 0.2.49 (tested with two), two AMD cards. Strata's figures in the list and on the model page are for one card.

### DeepSeek-V4.1-Flash-1214

A very big model on an engine program of its own (Strata 0.2.39). Its experts go on the card first, then into RAM, and
what fits in neither is read from the SSD while the model answers. Strata asks for a card with at least 12 GB and for
64 GB of RAM; with less RAM more is read from the SSD, which is much slower. All its builds are in one folder
(`/data/Strata-data/models/deepseek41`).

- **Builds:** ISTA-DASLab's `GSQ-RCO-IQ1_S` (103.8 GB), `-IQ1_M` (121.0 GB) and `-IQ2_XXS` (138.8 GB). On top come files
  every build shares: the Engram table (110.6 GB), the drafter (8.5 GB) and the picture reader (0.5 GB, with pictures
  on). The first download is therefore 224 to 258 GB.
- **Engram table:** read from the SSD all the time, so use a fast SSD.
- **Context** up to 1M; on one card with 16 GB or less 32K to 256K.
- **Drafter (DSpark-3):** drafts several words per step; the answer stays the same. It is on by default. With **off** its
  file is downloaded all the same.
- **Pictures:** with **on** Strata reads them on the card from 24 GB of VRAM, else on the CPU.
- **Cards:** the model is split over every card that is on. Several cards are not tested yet.
- **Not offered:** thinking effort, KV format and parallel requests. Strata does not pass the effort on to this
  model's engine and plans its memory for one request at a time, and the engine has no choice of KV format. It thinks with Strata's default (high); a
  request to the API can ask for another level.

## 7. Loading, unloading, switching

- **Load** (▶): starts the model. Only possible while no other model is loaded and nothing downloads (section 4).
- **Unload** (■): stops the model and frees VRAM and RAM, usually within seconds. While loading, the same
  button is **Cancel**.
- **Switching** from A to B: unload A, wait until it shows idle, then load B. The container is not restarted.
- States: **idle**, **loading** / **loading (downloading)**, **ready** (answers on the API port),
  **unloading**. **failed** or **stale** means Strata reports a problem; the config page and the logs say why.
  Unload it to clear it before loading another model.
- Changing the settings of the loaded model is allowed. The change applies at its next load.
- A container stop or restart unloads the model. After a start, nothing is loaded.

## 8. Using the model from other programs

- For a quick test without another program: open the loaded config and its **Chat** tab. Type a message and press
  Enter (Shift+Enter for a new line). The answer streams in, formatted (headings, lists, code, tables); **Source**
  below an answer shows it as the model wrote it, for copying, and **Formatted** switches back. A model's thinking
  shows as a folded "Thinking" part, and below each answer are the token counts and the speed. You can write the
  next message while an answer runs: it waits as "queued" (the bin removes it) and goes out when the answer is done.
  **Stop** ends an answer and holds the queue; **Send** sends it on. **New chat** starts over.
  The ring beside **New chat** shows how full the context is (green up to 50 %, yellow up to 75 %, then red); hold the
  mouse over it for the tokens. It can drop with the next message: a model's thinking counts only for its own answer.
  The chat is not saved: it stays while the page is open and is gone after a reload. It works only for the loaded
  config; for any other one the tab says so.
- Until the first word of the answer, the chat shows how long it has been waiting. Reading a picture can take minutes when
  the CPU does it, longer for a big one; a smaller picture can help.
- Pictures: when the config has **Pictures (vision)** on, the Chat tab has a **Picture** button; you can also paste a
  picture into the message field or drop it on the chat. The picture goes along with the next message and is not
  stored anywhere. Click a picture to see it bigger; Esc or a click beside it closes it.
- OpenAI-compatible apps: base URL `http://<server>:8081/v1`, API key from the "API key" button. The model
  name comes from `GET /v1/models`.
- Anthropic-compatible apps (for example Claude Code): base URL `http://<server>:8081`, same key.
- With a separate API port (below), use that port instead of 8081, for example `http://<server>:8080/v1`.
- While no model is loaded, every request gets `503` with "No model loaded in Strata.", and `GET /v1/models`
  lists no models. While a model starts, requests may get a `503` for a moment.
- Only paths under `/v1` reach Strata on the web UI port. Strata's own web page and its other routes (for
  example `/status`) are only on a separate API port.

### One port or two

**One port** (the default for new installs): only the web UI port is mapped. API requests go to the web UI,
which passes everything under `/v1` on to Strata inside the container, unchanged and piece by piece, so
streamed answers arrive at once.

```
Browser ──► :8081 ──► web UI
App     ──► :8081/v1 ──► web UI ──► Strata (port 8080, inside the container)
```

**Two ports:** you also map Strata's own port. Apps that use it talk to Strata directly; the web UI is not in
between.

```
Browser ──► :8081 ──► web UI
App     ──► :8080/v1 ──► Strata
```

To add the second port on Unraid: edit the container, **Add another Path, Port, Variable, Label or Device**,
Config Type **Port**, Container Port **8080**, Host Port of your choice, Connection Type **TCP**. Installs from
before v1.0.7 already have it as **API port**. To go back to one port, remove that entry and change your apps
to the web UI port.

Good to know:

- With two ports, the API stays reachable on the web UI port as well (`:8081/v1`). Either way the API key
  protects it.
- Strata checks requests under `/v1` itself (the API key, its own host-name check), the same way for both
  ports. **Allowed host names** applies to the web UI's own pages and actions, not to `/v1`.

### Loading on demand (OpenWebUI and other apps)

Set `ON_DEMAND=1` in the container (Unraid: the variable **On demand loading**, under the advanced settings). Then an
app that asks for a model that is not loaded gets it loaded first, the way Ollama does it:

- The request waits while the model loads, then it is answered. The load counts against the request's time limit
  (`LOAD_TIMEOUT`, 5 minutes by default). A second request for the same model waits for the same load.
- Only one model is loaded at a time. A request for another model waits until the requests running on the loaded
  model have ended, unloads it, and loads its own.
- A model that no request has used for `KEEP_ALIVE` (5 minutes by default) unloads again. `-1` keeps models until you
  unload them by hand; `IDLE_UNLOAD=0` turns the idle unload off completely. A model you load in the web UI follows
  the same rule.
- A model whose files are not on disk is not downloaded by a request: the request gets an error that says so. Load it
  once from the web UI; then the API can load it.
- The API key is still needed. Without it, nothing is loaded.

What an app sees: `GET /v1/models` lists every configured model with a `status`: `loaded`, `loading` or `unloaded`
(`failed: true` after a failed load). Errors are JSON with a `code`: `model_not_found` (404), `model_not_downloaded`
(404), `model_load_failed` (502, with Strata's message), `model_load_timeout` (504), `server_busy` (503, the queue
is full), `load_blocked` (503, the start checks failed). A request may name a model with Strata's own id as well
(the id is in the list as `served_as`). A name that matches no configured model goes to the loaded model, as it
does when Strata is used directly.

Also on the web UI port, for apps that use the llama.cpp router routes: `GET /models` (the same list),
`POST /models/load` and `POST /models/unload` with `{"model": "<name>"}` (add `?wait=1` to wait until it is done).

**OpenWebUI** (0.14.x): Admin Settings → Connections → OpenAI → **+**

1. URL: `http://<server>:8081/v1` (the web UI port, see [One port or two](#one-port-or-two))
2. API key: the key from the web UI's key button, or your `API_KEY`
3. Provider type: **llama.cpp**

The model picker then shows every configured model. The loaded one has a green dot; admins can **Eject** it.
Selecting an unloaded model loads it when you send the first message.

Limits: the web UI's Loaded model card shows the idle countdown. OpenWebUI shows the dot and Eject, but no countdown
(it shows one for Ollama connections only). A
client that talks to Strata's own port (the second port) does not load models; it gets the usual 503 while nothing is
loaded, and it keeps a model in use while it sends requests there.

## 9. Logs

- **A config's Logs tab:** the output of its last load in this container run, and its engine log. The engine
  log is kept on disk, so it is shown even when the model is not loaded ("from the last run"). When it is bigger than
  1 MB, the next load starts a new one and keeps the old one beside it as `<name>.engine.log.1` in
  `/data/state/strata/launch` (one old log per config; the page shows the current one).
- **Logs page:** Strata's last output ("Launch": a load, or Strata's setup when a newer model file is downloaded)
  and the engine log of the loaded model side by side, plus the "Container log": the web UI's own log, the same as
  `docker logs` or the container's log in Unraid, with every message tagged "Strata error/info:" or
  "Strata Supervisor error/info:".
- The API key is hidden in all logs.

## 10. Editing configs by hand

In the web UI: switch on **TOML View** at the top of a config's **Settings** tab. It shows the config's file as text, with a
Save button; a mistake is refused with the reason and nothing is written. You can write comments, but the form writes the
file anew when it saves, and they are gone then. The **Settings** page has the same switch for its own files
(`/config/supervisor-settings/`: one per section, and the config groups), each with its own Save button. A file with a
mistake opens there as text, so you can put it right.

Every config is a file `/config/models/<name>.toml` (on Unraid by default
`/mnt/user/appdata/strata-supervisor/models/`). Edit it on the host and reload the page. A file with a mistake
is listed with the error and cannot be loaded until it is fixed. A new file with a valid lowercase name appears
as a new config.

```toml
model = "IQ3_S"
family = "qwen"
model_path = "/models/IQ3_S"     # empty for a prepared Strata model
context = "128k"
kv = "k8v4"
vision = "off"
gpu_roles = "0=main,1=helper"
ram_mode = "resident-experts"    # normal | resident-experts | budget | mmap-experts
ram_budget_gib = 0
vram_reserve_mib = 1000          # optional
extra_set = []
notes = ""
```

## 11. Removing configs and models

- The trash can next to a config in the sidebar, or **Delete** in its Settings, removes the config and
  everything that belongs to it: its logs and the small files Strata keeps under its name (preset, profile, start files).
  The page asks first. The model files stay in `/data`.
- The search field on the **Models** page looks through both lists: by model, file name or the config that uses it.
- The **Models** page lists Strata's downloads and your own GGUF folders with their size and the configs that
  use them. The trash can deletes a model folder after a confirmation (a Strata model together with its
  prepared data; the shared draft layer stays). Nothing can be deleted while a model is loaded or something downloads.
  A model in the download queue shows its bar or its place there, also before its first file is on the disk.
- Hy4-Flash, Inkling-2-Mini, Ling-3.2-Air, Qwen4-35B-A3B, NemoChonk-Nano-95B-A7B, Muse-Glimmer 1.5 30B and DeepSeek-V4.1-Flash-1214 keep all
  their builds in one folder. There the page shows a heading per family, one row per build below it and then the files the builds share
  (picture reader, drafter, NemoChonk's `tokenizer` folder, and so on). A click on a heading folds its family ("Collapse all" / "Expand all" fold every one); other
  downloads follow under "Other models". The trash can on a build deletes only that build's files; shared files are
  deleted one by one. A download that has not
  finished says "download not finished"; deleting it removes all its pieces, and the next load
  starts that file again from the beginning.

## 12. Stopping the container

`docker stop`, the Unraid UI and a shutdown give the container 10 seconds by default (Unraid's "Docker Stop
Timeout"). The UI stops the model within 8 seconds; in tests it took about 4 seconds with a loaded model.

## 13. When something goes wrong

| What you see | What to do |
| --- | --- |
| Red start-check message on every page | Read it: it names the missing flag or driver. Fix the container settings and restart. |
| "nvidia-smi is not in the container" | Add `--gpus all` (Extra Parameters) and install the Nvidia-Driver plugin. |
| "This is an AMD card, but /dev/kfd is not in the container" | Add `--device /dev/kfd --device /dev/dri --group-add video` to Extra Parameters. |
| "The engine in this image cannot run on this computer" | The image does not match the card or driver; see "Pick your image" in section 2. |
| "Port 8080 is busy" | Something else in the container's network uses Strata's port (only possible with host networking). Set `PORT` to a free port. |
| The container runs, but has no ports and the web UI is not reachable | Docker could not map a host port because another container uses it. Change the host port, or with two ports consider going back to one (section 8). |
| Load stays at "Checking that the model files are complete" | Normal for a few minutes after a download. |
| Unload did not finish | The banner names the state. Press Unload again. If it stays, restart the container. |
| A model answers slowly | Compare "Only 0" with the split, and a RAM mode without SSD reads. The Overview shows how many experts are on the cards. |
| The page says "web UI not reachable" | The browser lost the connection to the UI. If the container runs, open the browser console for the error and report it. |

## 14. Tested models

Loaded through the web UI and asked for a text answer, most of them also for a picture. With 32K context where nothing else is said. The speeds are tokens
per second in short answers, one to three each: a rough guide, not a benchmark. "–" means not tested.

- **NVIDIA:** Unraid server, image `cuda13`, RTX 3090 (24 GB) and RTX 5060 Ti (16 GB), 30 GB of RAM for the container, Strata
  0.2.45 where no other version is given. Inkling and `UD-IQ3_XXS` with 0.2.49: both cards were on, Strata used the RTX 3090 alone.
- **AMD:** Linux PC, image `rocm-gfx110x`, RX 7900 XTX (24 GB), 45 GB of RAM for the container, files on a
  USB SSD, Strata 0.2.45 where no other version is given in brackets.

| Model | Build | RTX 3090 alone | RTX 3090 + RTX 5060 Ti | RX 7900 XTX | Pictures |
| --- | --- | --- | --- | --- | --- |
| Inkling-2-Mini | `SQ-10` | 112 to 114 (0.2.49) | 68 | 97 to 146 | yes |
| Inkling-2-Mini | `UD-IQ1_S` (no longer offered) | 100 to 102 (0.2.49) | 72 | 70 to 77 | yes |
| Qwen4-35B-A3B | `Compact` | 117 to 142 | 110 to 115 (0.2.48) | 124 to 170 (0.2.49) | yes |
| Qwen4-35B-A3B | `UD-IQ3_XXS` | 170 to 281 (0.2.49) | 88 | 133 to 219 (0.2.49) | yes |
| Muse-Glimmer 1.5 30B | `GSQ-RCO-IQ3_S` | 136 to 143 | 104 to 109 | 78 to 144 | yes |
| NemoChonk-Nano-95B-A7B | `GSQ-RCO-IQ2_XXS` | 136 to 156 | 140 to 180 (0.2.48) | – | yes |
| NemoChonk-Nano-95B-A7B | `Compact` | – | 108 to 133 (0.2.48) | 83 to 113 (0.2.49) | yes |
| Hy4.1-Flash | `IQ2_CH` | 2 to 6 | 23 to 31 | 6 to 7 | yes |
| DeepSeek-V4.1-Flash-1214 | `GSQ-RCO-IQ1_S` | – | 1 to 1.5 | 0.5 to 1.7 (0.2.41) | yes |
| Ling-3.2-Air | `SQ-96` | – | – | 1.7 to 1.8, with "RAM budget" 38 GiB | yes |
| Qwen3.6-35B-A3B | `UD-Q4_K_XL` | 158 to 162 | 119 to 124 | works (0.2.17) | yes |
| Qwen3.8-Flash-Next | `Q2_0` | – | works (0.2.9, 64K) | – | – |
| Qwen3.8-Flash-Next Coder | `IQ1_M` | – | – | works (0.2.16) | – |

Everything else in the list comes from Strata's own catalog and is not tested here: the other builds, the other image flavors, two AMD
cards. Reports are welcome.
