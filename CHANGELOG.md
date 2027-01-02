# Changelog

All notable changes to this project. Versions follow [Semantic Versioning](https://semver.org/);
each release also names the Strata base image it was built on.

## [v1.3.0] - 2027-01-02

Built on Strata `0.2.49`.

- [BUG] Fixed an issue where the container ignored TZ for log times and download window times.
- [BUG] Fixed an issue where the model list could show only some model families or stale card and RAM information.
- [BUG] Fixed an issue where Inkling-2-Mini could run without its picture reader even when pictures were on.
- [BUG] Fixed an issue where deleting model files could remove option files still needed by another build.
- [BUG] Fixed an issue where Muse-Glimmer showed a wrong --gpus warning without saying it was set by the web UI.
- [NEW] A Settings page lets you choose dashboard lines and tiles, a disk to monitor, and download queue rules.
- [NEW] The Settings page and each config's Settings tab can show and edit the underlying TOML files.
- [NEW] The TOML View warns before leaving with unsaved changes.
- [NEW] The Theme control now offers System, Light, and Dark.
- [NEW] The config list view and folded groups are saved on the server, so they are the same in every browser.
- [NEW] You can choose a disk to monitor, and its load and read/write speed appear on the Dashboard and Hardware page.
- [NEW] Downloads can be limited to a time window and can wait while a model is loaded.
- [NEW] Dashboard lines and loaded-model tiles can be switched off.
- [NEW] Qwen4, NemoChonk, and Muse-Glimmer can use tensor parallelism on two NVIDIA cards, with one request at a time.
- [NEW] NemoChonk has a RAM limit for its experts.
- [NEW] Muse-Glimmer can use up to 8 NVIDIA cards and several requests at once; AMD still uses two cards and one request at a time.
- [NEW] Muse-Glimmer on NVIDIA can keep VRAM free for other apps.
- [NEW] Muse-Glimmer picture reader can now run on the card on any card, and the hint says it uses VRAM only while reading a picture when VRAM is tight.
- [NEW] The warning that NemoChonk on two AMD cards can produce nonsense text is no longer shown.
- [NEW] The model config groups file moved to supervisor-settings/model-config-groups.toml, and old files are moved automatically.

## [v1.2.2.1] - 2027-01-02

Built on Strata `0.2.48`. Fork build of upstream v1.2.2 with on-demand loading.

- [BUG] Fixed an issue where some NemoChonk two-card memory figures did not show the helper card's experts and counted its cache in the main card's cache.
- [NEW] NemoChonk-Nano-95B-A7B can now run up to 4 requests at once on one NVIDIA card when the growing context cache is on, with the drafter off.
- [NEW] The Run page warns when NemoChonk is set to several requests at once while more than one card is on.
- [NEW] NemoChonk settings now require the growing context cache on and no context cache on the card for several requests at once.
- [NEW] NemoChonk's context cache format now defaults to auto, choosing a smaller format when memory is tight.
- [NEW] The Cards page warns that NemoChonk on two AMD cards can produce nonsense text, and suggests turning the second card off.
- [NEW] The parked conversations page says Qwen4-35B-A3B parked conversations can be deleted because they are no longer used after a restart.
- [NEW] On-demand loading (off by default): with ON_DEMAND=1, a request for a model that is not loaded loads it first, and a model unused for KEEP_ALIVE unloads again.
- [NEW] New settings for on-demand loading: Keep loaded for (KEEP_ALIVE), Unload when unused (IDLE_UNLOAD), Load timeout (LOAD_TIMEOUT), and Max queued requests (MAX_QUEUE).
- [NEW] The web UI port serves a llama.cpp-style model list and load/unload routes, so OpenWebUI's llama.cpp connection shows the loaded model with a green dot and Eject.
- [NEW] The dashboard shows the idle countdown, requests in use, and requests waiting for a load under the loaded model.
- [BUG] A status timeout while a model stops is no longer shown as a Strata error, and a finished unload is logged.

## [v1.2.2] - 2026-12-31

Built on Strata `0.2.48`.

- [BUG] Fixed an issue where some NemoChonk two-card memory figures did not show the helper card's experts and counted its cache in the main card's cache.
- [NEW] NemoChonk-Nano-95B-A7B can now run up to 4 requests at once on one NVIDIA card when the growing context cache is on, with the drafter off.
- [NEW] The Run page warns when NemoChonk is set to several requests at once while more than one card is on.
- [NEW] NemoChonk settings now require the growing context cache on and no context cache on the card for several requests at once.
- [NEW] NemoChonk's context cache format now defaults to auto, choosing a smaller format when memory is tight.
- [NEW] The Cards page warns that NemoChonk on two AMD cards can produce nonsense text, and suggests turning the second card off.
- [NEW] The parked conversations page says Qwen4-35B-A3B parked conversations can be deleted because they are no longer used after a restart.

## [v1.2.1.1] - 2026-12-31

Built on Strata `0.2.47`. Fork build of upstream v1.2.1 with on-demand loading.

- [BUG] Fixed an issue where Hy4.1-Flash GGUF builds on two NVIDIA cards failed to start.
- [BUG] Fixed an issue where NemoChonk-Nano-95B-A7B on two NVIDIA cards used only the main card.
- [BUG] Fixed an issue where Qwen4-35B-A3B on AMD cards with growing context cache and pictures off could load too few experts.
- [BUG] Fixed an issue where some Advanced engine settings, such as RAM budget or expert VRAM, were ignored at launch.
- [BUG] Fixed an issue where Hy4.1-Flash GGUF memory figures did not show the expert VRAM limit.
- [BUG] Fixed an issue where NemoChonk memory figures were missing when the picture reader was on the card or growing context cache was used.
- [BUG] Fixed an issue where the download size in settings did not update when picture, drafter, or table choices changed.
- [NEW] Hy4.1-Flash GSQ-RCO builds now have an Engram table setting, with BF16 or IQ4_NL.
- [NEW] The IQ4_NL Engram table saves about 91 GB of download and SSD space.
- [NEW] NemoChonk-Nano-95B-A7B settings now include context cache format choices.
- [NEW] The dashboard and model memory view show experts held by a second NemoChonk helper card.
- [NEW] Qwen4-35B-A3B parked conversations are shown on the dashboard and Models page, with file count, size, and a delete button.
- [NEW] The dashboard shows a warning when Strata starts a model without an Advanced setting it did not accept.
- [NEW] The picture reader hint says it uses VRAM only while reading a picture.
- [NEW] On-demand loading (off by default): with ON_DEMAND=1, a request for a model that is not loaded loads it first, and a model unused for KEEP_ALIVE unloads again.
- [NEW] New settings for on-demand loading: Keep loaded for (KEEP_ALIVE), Unload when unused (IDLE_UNLOAD), Load timeout (LOAD_TIMEOUT), and Max queued requests (MAX_QUEUE).
- [NEW] The web UI port serves a llama.cpp-style model list and load/unload routes, so OpenWebUI's llama.cpp connection shows the loaded model with a green dot and Eject.
- [NEW] The dashboard shows the idle countdown, requests in use, and requests waiting for a load under the loaded model.
- [BUG] A status timeout while a model stops is no longer shown as a Strata error, and a finished unload is logged.

## [v1.2.1] - 2026-12-30

Built on Strata `0.2.47`.

- [BUG] Fixed an issue where Hy4.1-Flash GGUF builds on two NVIDIA cards failed to start.
- [BUG] Fixed an issue where NemoChonk-Nano-95B-A7B on two NVIDIA cards used only the main card.
- [BUG] Fixed an issue where Qwen4-35B-A3B on AMD cards with growing context cache and pictures off could load too few experts.
- [BUG] Fixed an issue where some Advanced engine settings, such as RAM budget or expert VRAM, were ignored at launch.
- [BUG] Fixed an issue where Hy4.1-Flash GGUF memory figures did not show the expert VRAM limit.
- [BUG] Fixed an issue where NemoChonk memory figures were missing when the picture reader was on the card or growing context cache was used.
- [BUG] Fixed an issue where the download size in settings did not update when picture, drafter, or table choices changed.
- [NEW] Hy4.1-Flash GSQ-RCO builds now have an Engram table setting, with BF16 or IQ4_NL.
- [NEW] The IQ4_NL Engram table saves about 91 GB of download and SSD space.
- [NEW] NemoChonk-Nano-95B-A7B settings now include context cache format choices.
- [NEW] The dashboard and model memory view show experts held by a second NemoChonk helper card.
- [NEW] Qwen4-35B-A3B parked conversations are shown on the dashboard and Models page, with file count, size, and a delete button.
- [NEW] The dashboard shows a warning when Strata starts a model without an Advanced setting it did not accept.
- [NEW] The picture reader hint says it uses VRAM only while reading a picture.

## [v1.2.0.1] - 2026-12-30

Built on Strata `0.2.46`. Fork build of upstream v1.2.0 with on-demand loading.

- [BUG] Fixed an issue where turning off growing context cache for Qwen4 on AMD cards did not take effect.
- [BUG] Fixed an issue where the chat view jumped while answers streamed or pictures loaded.
- [BUG] Fixed an issue where Inkling-2-Mini SQ-20 files were not recognized as belonging to their build.
- [NEW] Added a Downloads page for model downloads and file updates.
- [NEW] Model files can now be downloaded without loading the model.
- [NEW] Downloads and updates can be queued, moved, paused, cancelled, retried, and removed.
- [NEW] Cancelling a download can delete what was downloaded or keep it for the next try.
- [NEW] The download queue warns when the data disk does not have enough free space.
- [NEW] A download or update can wait until the loaded model is unloaded when it would touch the same files.
- [NEW] The sidebar, top bar, dashboard, Models page, and config pages show download and update progress.
- [NEW] The Models page can search by model, file, or config.
- [NEW] The Models page marks builds whose download was left unfinished.
- [NEW] Qwen4 Unsloth builds now show when a newer published file is available.
- [NEW] Updating a Qwen4 Unsloth file keeps the old file working until the new one is checked, and restores it if the update is interrupted.
- [NEW] The Model configs page now uses the same groups, search, folding, and drag-and-drop as the dashboard.
- [NEW] The chat shows how full the context is with a ring beside New chat.
- [NEW] Qwen4 launch errors on AMD cards now explain that growing context cache may be the cause.
- [NEW] On-demand loading (off by default): with ON_DEMAND=1, a request for a model that is not loaded loads it first, and a model unused for KEEP_ALIVE unloads again.
- [NEW] New settings for on-demand loading: Keep loaded for (KEEP_ALIVE), Unload when unused (IDLE_UNLOAD), Load timeout (LOAD_TIMEOUT), and Max queued requests (MAX_QUEUE).
- [NEW] The web UI port serves a llama.cpp-style model list and load/unload routes, so OpenWebUI's llama.cpp connection shows the loaded model with a green dot and Eject.
- [NEW] The dashboard shows the idle countdown, requests in use, and requests waiting for a load under the loaded model.
- [BUG] A status timeout while a model stops is no longer shown as a Strata error, and a finished unload is logged.

## [v1.2.0] - 2026-12-30

Built on Strata `0.2.46`.

- [BUG] Fixed an issue where turning off growing context cache for Qwen4 on AMD cards did not take effect.
- [BUG] Fixed an issue where the chat view jumped while answers streamed or pictures loaded.
- [BUG] Fixed an issue where Inkling-2-Mini SQ-20 files were not recognized as belonging to their build.
- [NEW] Added a Downloads page for model downloads and file updates.
- [NEW] Model files can now be downloaded without loading the model.
- [NEW] Downloads and updates can be queued, moved, paused, cancelled, retried, and removed.
- [NEW] Cancelling a download can delete what was downloaded or keep it for the next try.
- [NEW] The download queue warns when the data disk does not have enough free space.
- [NEW] A download or update can wait until the loaded model is unloaded when it would touch the same files.
- [NEW] The sidebar, top bar, dashboard, Models page, and config pages show download and update progress.
- [NEW] The Models page can search by model, file, or config.
- [NEW] The Models page marks builds whose download was left unfinished.
- [NEW] Qwen4 Unsloth builds now show when a newer published file is available.
- [NEW] Updating a Qwen4 Unsloth file keeps the old file working until the new one is checked, and restores it if the update is interrupted.
- [NEW] The Model configs page now uses the same groups, search, folding, and drag-and-drop as the dashboard.
- [NEW] The chat shows how full the context is with a ring beside New chat.
- [NEW] Qwen4 launch errors on AMD cards now explain that growing context cache may be the cause.

## [v1.1.11] - 2026-12-29

Built on Strata `0.2.45`.

- [BUG] Fixed an issue where Hy4.1-Flash launch output said thinking effort was only for Qwen4.
- [BUG] Fixed an issue where Qwen4 context cache settings did not take effect.
- [BUG] Fixed an issue where Hy4.1-Flash with two cards used the faster card as the helper and left the main card holding only experts.
- [BUG] Fixed an issue where Hy4.1-Flash download size or file list still counted the drafter file when drafting was off.
- [BUG] Fixed an issue where Hy4.1-Flash model folders with an Engram table were mistaken for multiple models.
- [NEW] Hy4.1-Flash GGUF builds from ISTA-DASLab and Xylolabs can now be added, configured, and run.
- [NEW] Hy4.1-Flash version names show GSQ-RCO and Xylolabs builds.
- [NEW] Hy4.1-Flash can now run on two cards, with the second card holding more experts.
- [NEW] Hy4.1-Flash settings now include thinking effort, with levels that match the chosen build.
- [NEW] Hy4.1-Flash settings now include context cache on the card.
- [NEW] Qwen4 and NemoChonk settings now include context cache on the card and growing context cache.
- [NEW] Models with a separate picture reader now have a tokens per picture setting.
- [NEW] Hy4.1-Flash parked conversations are shown on the dashboard and Models page, with file count, size, and a delete button.
- [NEW] The dashboard and model memory view show experts held by a second helper card.
- [NEW] Memory estimates show experts on the second card for Qwen3.6 and Ornith when a helper card is used.
- [NEW] Download progress now shows exact counts for Qwen3.8-Flash-Next, Qwen3.6, and Ornith.
- [NEW] Download progress now appears for model downloads of 10 GB or more, not only very large downloads.
- [NEW] Hy4.1-Flash uses an older picture reader file already on disk instead of downloading a new one.
- [NEW] Log and status messages show the sender, such as Strata info, in italics.

## [v1.1.10.1] - 2026-12-28

Built on Strata `0.2.44`. Fork build of upstream v1.1.10 with on-demand loading.

- [BUG] Fixed an issue where Hy4.1-Flash launch output gave false messages about answering one request at a time and a 128K context limit.
- [BUG] Fixed an issue where Hy4.1-Flash could show the drafter as off while it was running.
- [BUG] Fixed an issue where deleting one Hy4.1-Flash build could remove a model file still needed by another build.
- [BUG] Fixed an issue where Hy4.1-Flash download progress lines pushed other launch output out of the log.
- [BUG] Fixed an issue where Hy4.1-Flash model folders with picture reader and drafter files were mistaken for multiple models.
- [NEW] Hy4.1-Flash GGUF builds can now be added, configured, and run on one card with up to 16 requests at once.
- [NEW] Hy4.1-Flash settings now include experts in RAM, experts on the card, drafted tokens, and DFly2.1 or MTP drafting.
- [NEW] Hy4.1-Flash model loads now download missing files automatically and show how much is still to download.
- [NEW] Hy4.1-Flash dashboard shows a speed health note with expert placement, context cache, drafter, and VRAM warnings.
- [NEW] Hy4.1-Flash memory estimates warn when RAM is too tight and the model will read from the SSD.
- [NEW] Hy4.1-Flash after a load shows the VRAM given to the experts.
- [NEW] Hy4.1-Flash version names show Compact, Balanced, and Full quality builds.
- [NEW] The KV format now starts from the engine's default when switching to a different engine, and keeps your choice while staying on the same engine.
- [NEW] On-demand loading (off by default): with ON_DEMAND=1, a request for a model that is not loaded loads it first, and a model unused for KEEP_ALIVE unloads again.
- [NEW] New settings for on-demand loading: Keep loaded for (KEEP_ALIVE), Unload when unused (IDLE_UNLOAD), Load timeout (LOAD_TIMEOUT), and Max queued requests (MAX_QUEUE).
- [NEW] The web UI port serves a llama.cpp-style model list and load/unload routes, so OpenWebUI's llama.cpp connection shows the loaded model with a green dot and Eject.
- [NEW] The dashboard shows the idle countdown, requests in use, and requests waiting for a load under the loaded model.
- [BUG] A status timeout while a model stops is no longer shown as a Strata error, and a finished unload is logged.

## [v1.1.10] - 2026-12-26

Built on Strata `0.2.44`.

- [BUG] Fixed an issue where Hy4.1-Flash launch output gave false messages about answering one request at a time and a 128K context limit.
- [BUG] Fixed an issue where Hy4.1-Flash could show the drafter as off while it was running.
- [BUG] Fixed an issue where deleting one Hy4.1-Flash build could remove a model file still needed by another build.
- [BUG] Fixed an issue where Hy4.1-Flash download progress lines pushed other launch output out of the log.
- [BUG] Fixed an issue where Hy4.1-Flash model folders with picture reader and drafter files were mistaken for multiple models.
- [NEW] Hy4.1-Flash GGUF builds can now be added, configured, and run on one card with up to 16 requests at once.
- [NEW] Hy4.1-Flash settings now include experts in RAM, experts on the card, drafted tokens, and DFly2.1 or MTP drafting.
- [NEW] Hy4.1-Flash model loads now download missing files automatically and show how much is still to download.
- [NEW] Hy4.1-Flash dashboard shows a speed health note with expert placement, context cache, drafter, and VRAM warnings.
- [NEW] Hy4.1-Flash memory estimates warn when RAM is too tight and the model will read from the SSD.
- [NEW] Hy4.1-Flash after a load shows the VRAM given to the experts.
- [NEW] Hy4.1-Flash version names show Compact, Balanced, and Full quality builds.
- [NEW] The KV format now starts from the engine's default when switching to a different engine, and keeps your choice while staying on the same engine.

## [v1.1.9] - 2026-12-25

Built on Strata `0.2.42`.

- [BUG] Fixed an issue where DeepSeek-V4.1-Flash-1214 launch output gave a false message about pictures not being switched on.
- [BUG] Fixed an issue where the NemoChonk drafter tile said the drafter was off while it was running.
- [BUG] Fixed an issue where NemoChonk could run on the weaker card when two cards were on.
- [BUG] Fixed an issue where NemoChonk memory estimates planned two cards while the engine runs on one.
- [NEW] NemoChonk card help text now says to use one card.
- [NEW] NemoChonk memory estimates show the RAM range the engine may take.
- [NEW] NemoChonk version names show ISTA-DASLab GSQ-RCO builds.
- [NEW] Setting TEST_SYSTEM=true shows a red TEST on the logo.

## [v1.1.8] - 2026-12-24

Built on Strata `0.2.41`.

- [BUG] Fixed an issue where DeepSeek-V4.1-Flash-1214 could run more than one request at a time.
- [BUG] Fixed an issue where the dashboard Queue tile showed no running request while a model that answers one request at a time was reading or generating.
- [NEW] Kujirachan CHiPS builds of Muse-Glimmer and NemoChonk can now be added, configured, and run.
- [NEW] Muse-Glimmer and NemoChonk version names show Kujirachan CHiPS builds.
- [NEW] Queue help text now says the tile shows both running and waiting requests.

## [v1.1.7] - 2026-12-23

Built on Strata `0.2.40`.

- [BUG] Fixed an issue where large model downloads could show progress that stood still or counted unfinished files as almost complete.
- [BUG] Fixed an issue where unfinished model files showed almost their full size instead of the space actually used.
- [BUG] Fixed an issue where deleting a config left its logs and Strata files behind.
- [BUG] Fixed an issue where Muse-Glimmer picture reader on AMD cards always ran on the CPU, even when the card was chosen.
- [BUG] Fixed an issue where some Markdown links or images did not render correctly.
- [NEW] DeepSeek-V4.1-Flash-1214 models can now be added, configured, and run.
- [NEW] DeepSeek-V4.1-Flash-1214 settings show drafter and picture reader choices.
- [NEW] DeepSeek-V4.1-Flash-1214 drafter can be turned off, shows when it is running, and its 8.5 GB file is downloaded with the model either way.
- [NEW] DeepSeek-V4.1-Flash-1214 picture reader can be turned on or off; when on, its 0.5 GB file is downloaded and placed on a card of 24 GB or more, otherwise on the CPU.
- [NEW] DeepSeek-V4.1-Flash-1214 model pages show memory estimates, say when the card is too small, and note that it reads a 111 GB Engram table from the SSD all the time.
- [NEW] DeepSeek-V4.1-Flash-1214 runs one request at a time and splits over all cards that are on.
- [NEW] DeepSeek-V4.1-Flash-1214 version names show GSQ-RCO builds.
- [NEW] Configs can be renamed when the model is not loaded; their logs and dashboard group position stay.
- [NEW] Engine logs rotate when they exceed 1 MB before a model starts.

## [v1.1.6.1] - 2026-12-28

Built on Strata `0.2.38`. Fork build of upstream v1.1.6 with on-demand loading.

- [BUG] Fixed an issue where the loading badge jumped between loading and downloading while a model was downloading.
- [BUG] Fixed an issue where Qwen4-35B-A3B showed parallel requests as fit to the cards instead of Strata's choice.
- [NEW] Muse-Glimmer 1.5 30B models can now be added, configured, and run.
- [NEW] Muse-Glimmer 1.5 30B settings show thinking effort, drafter, picture reader, card use, and KV format.
- [NEW] Muse-Glimmer 1.5 30B thinking effort can be set to low, medium, high, or xhigh; it cannot be switched off.
- [NEW] Muse-Glimmer 1.5 30B starts on one card, and a second card can be chosen for bigger versions; with two cards it answers one request at a time.
- [NEW] Muse-Glimmer 1.5 30B drafter can be turned on or off, shows Strata's choice for the card, and includes its 1.6 GB file in download size when it will be used.
- [NEW] Muse-Glimmer 1.5 30B picture reader can be set to the card or the CPU; on AMD cards it runs on the CPU.
- [NEW] Muse-Glimmer 1.5 30B model pages show memory estimates and say when it is too big or partly computed on the CPU.
- [NEW] Muse-Glimmer 1.5 30B version names show who made the build, such as Meta, Unsloth, or GSQ-RCO.
- [NEW] Ling-3.2-Air picture reader can be set to the card or the CPU.
- [NEW] Chat now shows how long it is waiting for an answer, and says picture reading can take minutes when the CPU does it.
- [NEW] Qwen4-35B-A3B Loop hint now says it runs one request at a time.
- [NEW] On-demand loading (off by default): with ON_DEMAND=1, a request for a model that is not loaded loads it first, and a model unused for KEEP_ALIVE unloads again.
- [NEW] New settings for on-demand loading: Keep loaded for (KEEP_ALIVE), Unload when unused (IDLE_UNLOAD), Load timeout (LOAD_TIMEOUT), and Max queued requests (MAX_QUEUE).
- [NEW] The web UI port serves a llama.cpp-style model list and load/unload routes, so OpenWebUI's llama.cpp connection shows the loaded model with a green dot and Eject.
- [NEW] The dashboard shows the idle countdown, requests in use, and requests waiting for a load under the loaded model.
- [BUG] A status timeout while a model stops is no longer shown as a Strata error, and a finished unload is logged.

## [v1.1.6] - 2026-12-22

Built on Strata `0.2.38`.

- [BUG] Fixed an issue where the loading badge jumped between loading and downloading while a model was downloading.
- [BUG] Fixed an issue where Qwen4-35B-A3B showed parallel requests as fit to the cards instead of Strata's choice.
- [NEW] Muse-Glimmer 1.5 30B models can now be added, configured, and run.
- [NEW] Muse-Glimmer 1.5 30B settings show thinking effort, drafter, picture reader, card use, and KV format.
- [NEW] Muse-Glimmer 1.5 30B thinking effort can be set to low, medium, high, or xhigh; it cannot be switched off.
- [NEW] Muse-Glimmer 1.5 30B starts on one card, and a second card can be chosen for bigger versions; with two cards it answers one request at a time.
- [NEW] Muse-Glimmer 1.5 30B drafter can be turned on or off, shows Strata's choice for the card, and includes its 1.6 GB file in download size when it will be used.
- [NEW] Muse-Glimmer 1.5 30B picture reader can be set to the card or the CPU; on AMD cards it runs on the CPU.
- [NEW] Muse-Glimmer 1.5 30B model pages show memory estimates and say when it is too big or partly computed on the CPU.
- [NEW] Muse-Glimmer 1.5 30B version names show who made the build, such as Meta, Unsloth, or GSQ-RCO.
- [NEW] Ling-3.2-Air picture reader can be set to the card or the CPU.
- [NEW] Chat now shows how long it is waiting for an answer, and says picture reading can take minutes when the CPU does it.
- [NEW] Qwen4-35B-A3B Loop hint now says it runs one request at a time.

## [v1.1.5.1] - 2026-12-21

Built on Strata `0.2.36`. Fork build of upstream v1.1.5 with on-demand loading.

- [NEW] NemoChonk-Nano-95B-A7B drafter settings now show whether the card drafts with it, and cards that cannot use it ignore the on setting.
- [NEW] A NemoChonk-Nano-95B-A7B model installed without the drafter file starts without it until you choose on.
- [NEW] NemoChonk-Nano-95B-A7B download size, file list, and model files page show the 1.1 GB drafter file when the model will use it.
- [NEW] NemoChonk-Nano-95B-A7B picture reader can be set to the card or the CPU; the card is faster but uses about 4 GB less room for experts, while the CPU uses about 2 GB more RAM.
- [NEW] NemoChonk-Nano-95B-A7B card note now says a second card is used only on NVIDIA when the whole model fits in both cards; otherwise it uses the strongest card and keeps the rest in RAM.
- [NEW] On-demand loading (off by default): with ON_DEMAND=1, a request for a model that is not loaded loads it first, and a model unused for KEEP_ALIVE unloads again.
- [NEW] New settings for on-demand loading: Keep loaded for (KEEP_ALIVE), Unload when unused (IDLE_UNLOAD), Load timeout (LOAD_TIMEOUT), and Max queued requests (MAX_QUEUE).
- [NEW] The web UI port serves a llama.cpp-style model list and load/unload routes, so OpenWebUI's llama.cpp connection shows the loaded model with a green dot and Eject.
- [NEW] The dashboard shows the idle countdown, requests in use, and requests waiting for a load under the loaded model.
- [BUG] A status timeout while a model stops is no longer shown as a Strata error, and a finished unload is logged.

## [v1.1.5] - 2026-12-21

Built on Strata `0.2.36`.

- [NEW] NemoChonk-Nano-95B-A7B drafter settings now show whether the card drafts with it, and cards that cannot use it ignore the on setting.
- [NEW] A NemoChonk-Nano-95B-A7B model installed without the drafter file starts without it until you choose on.
- [NEW] NemoChonk-Nano-95B-A7B download size, file list, and model files page show the 1.1 GB drafter file when the model will use it.
- [NEW] NemoChonk-Nano-95B-A7B picture reader can be set to the card or the CPU; the card is faster but uses about 4 GB less room for experts, while the CPU uses about 2 GB more RAM.
- [NEW] NemoChonk-Nano-95B-A7B card note now says a second card is used only on NVIDIA when the whole model fits in both cards; otherwise it uses the strongest card and keeps the rest in RAM.

## [v1.1.4.1] - 2026-12-21

Built on Strata `0.2.35`. Fork build of upstream v1.1.4 with on-demand loading.

- [NEW] On-demand loading (off by default): with ON_DEMAND=1, a request for a model that is not loaded loads it first, and a model unused for KEEP_ALIVE unloads again.
- [NEW] New settings for on-demand loading: Keep loaded for (KEEP_ALIVE), Unload when unused (IDLE_UNLOAD), Load timeout (LOAD_TIMEOUT), and Max queued requests (MAX_QUEUE).
- [NEW] The web UI port serves a llama.cpp-style model list and load/unload routes, so OpenWebUI's llama.cpp connection shows the loaded model with a green dot and Eject.
- [NEW] The dashboard shows the idle countdown, requests in use, and requests waiting for a load under the loaded model.
- [BUG] A status timeout while a model stops is no longer shown as a Strata error, and a finished unload is logged.

## [v1.1.4] - 2026-12-19

Built on Strata `0.2.35`.

- [NEW] NemoChonk-Nano-95B-A7B models can now be added, configured, and run.
- [NEW] NemoChonk-Nano-95B-A7B settings show thinking effort, drafter, picture reader, card use, and GPU memory for other apps.
- [NEW] NemoChonk-Nano-95B-A7B can use up to two cards, with a note that Strata chooses the computing card, and it runs one request at a time.
- [NEW] GPU memory for other apps for NemoChonk-Nano-95B-A7B keeps that much free on each card it uses.
- [NEW] Turning on the NemoChonk-Nano-95B-A7B drafter fetches the 1.1 GB DMTP5 file and includes it in the download size and file list.
- [NEW] NemoChonk-Nano-95B-A7B model files list shows shared tokenizer folders.
- [NEW] NemoChonk-Nano-95B-A7B model pages show memory estimates and after-load memory figures from Strata.
- [NEW] Chat errors for NemoChonk-Nano-95B-A7B picture requests now show a plain explanation below the error.

## [v1.1.3] - 2026-12-18

Built on Strata `0.2.34`.

- [BUG] Fixed an issue where a startup note about removed run settings could stay after Strata wrote the file again.
- [NEW] Startup notes about removed run settings now say Strata writes them again at the next load of that model.
- [NEW] Qwen4 .strata builds on AMD now show a maximum of 8 parallel requests.
- [NEW] Qwen4 models no longer show a faster engine available badge or move button on the Models page.
- [NEW] The top bar and banners no longer show moving states for Qwen4 model moves.

## [v1.1.2] - 2026-12-16

Built on Strata `0.2.33`.

- [NEW] Qwen4-35B-A3B models on AMD that Strata can run on its faster main engine now show a faster engine available badge on the dashboard and config pages.
- [NEW] The Models page can move those Qwen4 models to the faster main engine when no model is loaded, with progress, moving badges, and completion messages.
- [NEW] The top bar and banners now say moving when a Qwen4 model is being moved to the faster main engine.
- [NEW] The Models page lists Qwen4 files converted for the faster main engine under the model's main folder.
- [NEW] DFlash2 drafting can be chosen on more cards, and the settings form shows Strata's note when it is unavailable or slower.

## [v1.1.1] - 2026-12-16

Built on Strata `0.2.32`.

- [BUG] Fixed an issue where buttons could ignore clicks when the page updated.
- [BUG] Fixed an issue where Load and Unload did not show immediate loading or unloading state and could be clicked twice.
- [BUG] Fixed an issue where the Models page and config list waited for a slow model list before showing their current list.
- [NEW] Opening a new config or settings form now keeps the previous page visible with a spinner while it waits for the model list.
- [NEW] Qwen4 GGUF builds that offer it can choose the PLE table as default or BF16; the field shows only valid choices, and the file list and download size follow the choice.
- [NEW] Qwen3.8-Flash-Next Coder configs can choose the drafter as MTP or DFlash2, with Strata's choice by default.
- [NEW] Qwen4 .strata builds on NVIDIA now show a maximum of 8 parallel requests.
- [NEW] Qwen4 .strata builds on NVIDIA now show RAM used by experts in memory figures.

## [v1.1.0] - 2026-12-15

Built on Strata `0.2.31`.

- v1.1.0 --> first preparations for later settings menu
- [NEW] The dashboard can show configs in My groups or By model, remembers the view, and lets you create, rename, delete, collapse, and move configs between groups or to Ungrouped by drag or a Move to menu.
- [NEW] Dashboard groups have Collapse all and Expand all, and deleting a group moves its configs to Ungrouped without deleting the configs.
- [NEW] Dashboard config rows show an update available link, progress while an update runs, and refresh the model list when the update finishes.
- [NEW] When no model is loaded, the dashboard can show a running model update, the configs it affects, and its progress.
- [NEW] The Models page now groups Strata model files by family, with other files under Other models, and shows update and download status and total size for each group.
- [NEW] The Models page has Collapse all and Expand all for its groups.
- [NEW] The Models page can open directly at a model from the dashboard, keeps its group open, and highlights it for a few seconds.
- [NEW] Collapsed groups on the dashboard and Models page are remembered in your browser.
- [NEW] The dashboard Load line now shows CPU temperature and GPU temperature and power when available.
- [NEW] The Hardware page now shows system and CPU details, and graphics card tiles show more details, temperature, load, VRAM, and power, with unknown shown when unavailable.
- [NEW] Graphics card tiles on the Hardware page can be folded to show only their bars, and the folded state is remembered in your browser.
- [NEW] Progress text and bars on the dashboard and config pages are grouped so each line sits above its bar.

## [v1.0.16] - 2026-12-14

Built on Strata `0.2.31`.

- [BUG] Fixed an issue where an update arrow or progress bar could disappear before the update finished.
- [NEW] Qwen4-35B-A3B Compact and Balanced can now be updated from the v2 file to the v3 file from the Models page.
- [NEW] Model updates now show a progress bar with the current downloaded or checked size.
- [NEW] The Models page now lists Qwen4 Swift GGUF files under their build.
- [NEW] Dashboard tiles now have a "?" button that explains what the tile means.
- [NEW] Chat answers are now formatted as Markdown, with a Source button to show the raw text.
- [NEW] Chat can queue messages while an answer is running, and queued messages can be removed.
- [NEW] Stop now pauses queued chat messages until Send is pressed.
- [NEW] Chat pictures can be enlarged by clicking them.
- [NEW] Pictures can be dragged into the chat card.

## [v1.0.15] - 2026-12-13

Built on Strata `0.2.29`.

- The dashboard now shows a Drafter tile with Strata's drafting measurement and how many drafted tokens were kept.
- The dashboard now shows an Experts tile with VRAM, PCIe, RAM, and disk expert figures when the loaded model's engine reports them.
- The dashboard's reading phase now shows elapsed seconds.
- During a model download, the progress area now shows free space on the data disk.
- Fixed an issue where the Dashboard Speed tile shows false values.
- Fixed an issue where CPU load wasn't shown at all. Shows now whole server's CPU load.
- Fixed an issue where a false "Port is busy" error could appear while a model was loading or unloading.
- Fixed an issue where an expected error message could appear while unloading a model.
- Fixed an issue where a model that was loaded when the container was killed could stay in a stale state and block the next load.
- Builds that Strata no longer offers are now marked more clearly: red if Strata cannot load them, yellow if they still load.
- The Models page, config list, and config forms now refresh Strata's model list when opened.
- The Supervisor version in the sidebar now links to the Supervisor repository.

## [v1.0.14] - 2026-12-10

Built on Strata `0.2.29`.

- The dashboard now shows a Load line with the current GPU and CPU usage of the container.
- The dashboard's live model card now uses color-coded badges and progress bars for the model's phase (same colors as strate-desktop-app).
- The dashboard's progress bar now includes a second bar showing the total download size of all files in the build, which is useful when Strata's own progress line does not cover all files.
- Fixed an issue where the dashboard showed a "Port is busy" error banner while a model was loaded and running.
- The Models page now shows the correct download progress for files that are being downloaded in multiple pieces.
- The download size shown in the model picker and settings form now correctly excludes the DFlash 2 drafter file when the drafter is turned off for Inkling-2-Mini.

## [v1.0.13] - 2026-12-08

Built on Strata `0.2.29`.

- Added ISTA-DASLab's Qwen4-35B-A3B GGUF builds GSQ-RCO-IQ2_S, GSQ-RCO-IQ3_XXS and GSQ-RCO-IQ3_S, which Strata now offers on NVIDIA and AMD cards.
- Added a "Drafter" option for Qwen4-35B-A3B: DFlash2 instead of the MTP file. Strata offers it on NVIDIA RTX 20 series and newer cards only; elsewhere the choice is greyed out.
- The Models page now puts the files Strata makes for a Qwen4-35B-A3B GGUF build (trunk view, draft layer folder, expert profile) with the right build and config for every GGUF build, including UD-Q4_K_XL and the new GSQ-RCO builds.
- The Models page no longer lists Strata's setup marks (files ending in .prepared.json) as separate files; they are deleted together with their file.

## [v1.0.12] - 2026-12-06

Built on Strata `0.2.28`.

- Qwen4-35B-A3B models now support up to 64 parallel requests on NVIDIA and AMD builds with the latest engine, whereas older builds remain limited to one request at a time.
- The dashboard and model settings now correctly indicate whether a specific Qwen4-35B-A3B build can process images, based on what Strata reports for each build.
- Fixed an issue where the model list did not update immediately after a launch finished, ensuring newly downloaded models appear in the catalog right away.
- The dashboard now shows a model as "on disk" if its files are present, even if Strata's internal "installed" status is temporarily out of sync.
- Added screenshots to the Unraid template for the dashboard, chat, model configs, model page, and settings.

## [v1.0.11] - 2026-12-05

Built on Strata `0.2.27`.

- Fixed the memory line on the dashboard overlapping with long card names (e.g. two NVIDIA cards): at most three fields per row now, long names are cut with "…".

## [v1.0.10] - 2026-12-05

Built on Strata `0.2.27`.

- Added a Dashboard page as the new start page, showing live model metrics (speed, queue, context usage), a memory overview, and a list of all model configs with their status.
- Added a Chat tab to each model config, allowing you to test the loaded model directly in the browser, including support for sending images to vision-capable models.
- Added support for Ling-3.2-Air and Qwen4-35B-A3B models, including their specific settings (thinking, memory tiers, PLE tables, and loop options) in the config form.
- Improved the Models page to group files by build for native model families, allowing you to delete specific builds while keeping shared files, and to see the progress of unfinished downloads.
- Added a visual indicator (red exclamation mark) in the browser tab and sidebar when the web UI cannot reach the server.
- Made the sidebar width adjustable by dragging its right edge; double-click the edge to reset it to the default width.
- Added a toggle to fold or expand the list of model configs in the sidebar.
- Updated the download size estimates in the UI to reflect the specific files selected by your configuration options (such as MTP or PLE settings).
- Added a note in the UI for Hy4-Flash GGUF builds that cannot be downloaded automatically, explaining how to download them manually.

## [v1.0.9] - 2026-12-02

Built on Strata `0.2.24`.

- Added a button to update model files when Strata has a newer version available, visible on the Models page.
- The top bar now shows an "updating" status and a cancel button when Strata is downloading newer model files.
- The Logs page now displays output from Strata's setup process when updating model files, labeled as "update of [model name]".
- The Logs page "Supervisor" tab is now labeled "Container log" to clarify it matches docker logs.
- Error messages from Strata and the Supervisor are now clearly tagged in the UI and logs to distinguish their source.
- The model picker now shows badges for versions that are no longer offered by Strata or have updates available.
- Retired drafter files (DSpark, mtp.safetensors) are now marked as "old drafter, not used since Strata 0.2.23" on the Models page.
- The KV format default for Inkling-2-Mini is now shown as "fp8 on NVIDIA, else fp16" in the settings form.
- The drafter description for Inkling-2-Mini now correctly identifies it as DFlash 2 instead of DSpark.
- Added support for the Ornith model family in the KV format options.

## [v1.0.8] - 2026-11-30

Built on Strata `0.2.22`.

- When selecting a folder of custom GGUF files, the UI now asks Strata to identify the model and automatically fills in the family and version fields if recognized.
- If Strata cannot identify the model in the selected folder, the UI displays Strata's specific error message instead of guessing based on file headers.
- Fixed an issue where text selections in log views were lost during automatic updates.

## [v1.0.7] - 2026-11-27

Built on Strata `0.2.22`.

- The OpenAI- and Anthropic-compatible API is now available under /v1 on the web UI port, so you can use a single host port for both the interface and API calls; the separate API port remains optional for direct connections.
- The KV format options in the model settings now adapt to the specific model family, offering relevant choices like fp16 and fp8 for Qwen3.6 or Inkling-2-Mini, and hiding the option entirely for Hy4-Flash.
- A new "Strata's choice" option is available for GPU roles, allowing Strata to automatically select which cards to use and their roles when the model loads.
- The memory estimates for the conversation cache are now calculated based on your available RAM, reflecting the larger cache sizes Strata can now utilize on systems with more memory.
- The model overview page now displays the specific VRAM and RAM limits Strata applied during the last load, alongside its initial placement plan.
- The hardware page now clearly labels the web UI port as serving both the interface and the API, and updates the port status display to reflect the new routing.

## [v1.0.6] - 2026-11-24

Built on Strata `0.2.21`.

- Inkling-2-Mini: the drafter now defaults to Strata's choice. Strata measures at the first start of a setup whether the drafter is faster on your card and keeps it only then; that first start takes a few minutes longer. When the model is split over several NVIDIA cards, it runs without the drafter. You can still switch it off.
- Inkling-2-Mini GGUF builds now download the drafter as `mtp.safetensors` (0.64 GB) instead of `dspark-Inkling-2-Mini-Q8_0.gguf`; download progress and the Models page count the right file.

## [v1.0.5] - 2026-11-23

Built on Strata `0.2.20`.

- Added a changelog dialog that shows what changed in the current release; it appears automatically after an update and can be opened anytime by clicking the Supervisor version in the sidebar.
- Updated the card selection warning for Hy4-Flash and Inkling-2-Mini to reflect the new multi-card limits (up to 4 cards for Hy4-Flash, up to 4 for Inkling-2-Mini on CUDA, and up to 2 for Inkling-2-Mini on other backends).
- Removed the temporary warning about a potential bug with Inkling-2-Mini on two NVIDIA cards, as it is no longer relevant in the updated Strata version.
- Updated the model file listing logic to correctly identify and manage shared files for native models, including the new DSpark drafter file for Inkling-2-Mini GGUF builds.
- Added links in the sidebar to the Strata GitHub repository and its specific release notes.

## [v1.0.4] - 2026-11-22

Built on Strata `0.2.19`.

- Added support for Tencent Hy4-Flash and Inkling-2-Mini models, which use their own engine programs and file structures.
- Hy4-Flash and Inkling-2-Mini now show specific memory placement details (VRAM, RAM, and SSD usage) provided by Strata.
- For Hy4-Flash and Inkling-2-Mini, the "KV format," "RAM mode," and "VRAM reserve" settings are hidden as they are not used by these engines.
- The "Pictures" setting for Hy4-Flash and Inkling-2-Mini is limited to "on" or "off," as these models use their own image readers.
- The "Draft layer" setting for Hy4-Flash and Inkling-2-Mini is renamed to "Drafter" and limited to "on" or "off," reflecting the built-in drafting mechanism.
- Parallel request limits are now model-specific: Hy4-Flash allows 1 request, Inkling-2-Mini allows up to 64, and other models remain at 8.
- A warning is displayed when configuring Inkling-2-Mini to use two NVIDIA cards, noting a potential bug in Strata 0.2.19 that may cause setup failures.
- The model files page now lists individual files for Hy4-Flash and Inkling-2-Mini folders, allowing for more granular management of shared and specific model components.
- Download progress for Hy4-Flash and Inkling-2-Mini now accurately reflects only the files required for the selected configuration, excluding unused components.
- If a model launch fails due to a known Strata issue, a plain-English explanation of the problem is now displayed in the UI.

## [v1.0.3] - 2026-11-20

Built on Strata `0.2.17`.

- Added support for the Qwen3.6-35B-A3B model, which runs on a dedicated engine path using only the main GPU.
- When configuring Qwen3.6-35B-A3B, the KV format, RAM mode, and VRAM reserve settings are disabled as they are not used by this model.
- The "Split over all cards" option is hidden for Qwen3.6-35B-A3B, and helper roles are disabled since the model runs on a single card.
- Updated memory estimates for Qwen3.6-35B-A3B to reflect that experts are kept in RAM if they do not fit on the main card, with no conversation cache in RAM.
- The model overview page now displays specific memory usage details for Qwen3.6-35B-A3B, including context cache on the main card and expert placement.
- Improved detection of Qwen3.6-35B-A3B model files by name to automatically select the correct family.

## [v1.0.2] - 2026-11-19

Built on Strata `0.2.16`.

- Strata 0.2.16 dropped DeepSeek-V4.1-Flash (0.2.13 was the last version that ran it),
  so it is gone from the list of prepared models and the fit markers too.
  A saved DeepSeek config no longer loads; downloaded DeepSeek files stay in place,
  delete them on the Models page if you no longer need them.

## [v1.0.1] - 2026-11-09

Built on Strata `0.2.13`.

- Display names for Strata's new models ISTA-DAS Coder and the three NVFP4 versions.

## [v1.0.0] - 2026-11-07

First public release. Built on Strata `0.2.12`, one image per flavor: `cuda13` (also the tags without suffix), `cuda12`,
`rocm-gfx120x`, `rocm-gfx110x`, `rocm-gfx1151`.

- Several model configs, one TOML file each in `/config/models`; load and unload one at a time,
  only by hand. Nothing loads at container start.
- Config form with Strata's catalog (prepared models with fit marker) or your own GGUF folders,
  context, KV format, vision, draft layer, parallel requests, GPU roles, VRAM reserve and RAM mode.
- Plan and "Check download" ask Strata what a load would need without changing anything.
- State in the top bar, the list and the config page, including "loading (downloading)".
- Models page: Strata's downloads and your own GGUF folders with size and the configs that use
  them; delete with confirmation.
- Logs of the launch, the engine and the supervisor, with the API key hidden.
- Hardware page: start checks, cards with VRAM, RAM and swap of the container.
- Strata and Supervisor version at the bottom of the sidebar.
- API port placeholder: `503 No model loaded in Strata.` while no model runs.
- Unraid template and Community Applications profile.
