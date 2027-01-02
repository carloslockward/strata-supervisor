"""The supervisor's own settings, set on the Settings page (user, 2027-01-02).

One file per section of the page in /config/supervisor-settings/ (user: a mistake in one then touches only that section),
the same for every browser; the config groups have theirs there too (dashboard_groups.py). Each file has one table per
group of settings. A missing file, table or name means the default. The files are written atomically and owned like the
model configs.

    dashboard.toml                         what the dashboard shows, each name true or false
        [view]                             its lines
        load = true
        [model-tiles]                      the tiles of the loaded model's card
        speed = false

    disks.toml
        [monitor]
        ids = ["naa.5000000000000001"]     the disks whose load is shown (host/disks.py); empty: none

    downloads.toml                         the download queue (downloads.py)
        [queue]
        beside_loaded_model = true
        [window]                           only between these times, in the container's time zone; also over midnight
        enabled = false
        from = "22:00"
        to = "06:00"

    page-views.toml                        how the pages are set, written by them (js/page-views.js)
        [configs]                          the config list on the dashboard and the Model configs page
        view = "groups"
        folded = ["group:Coding"]
"""

from __future__ import annotations

import re
import threading
import tomllib
from pathlib import Path

from ..core.ownership import Owner, write_file
from ..strata.model_config import ConfigError, _toml_string, parse_toml
from .dashboard_groups import SETTINGS_DIR

TEXT_MAX = 1024   # an entry of a list: a disk's wwid, a folded group (with the path of an own GGUF folder)
HEADER = "# Strata Supervisor: {title}. Written by the web UI; you can edit it by hand.\n"
# section -> (title, {table: (comment, {name: default})}). True or False, a list of texts (all start empty), or a tuple:
# one of these texts, the first is the default. A plain text is a time of day (TIME).
FILES: dict[str, tuple[str, dict[str, tuple[str, dict]]]] = {
    "dashboard": ("what the dashboard shows", {
        "view": ("The lines of the dashboard", {"load": True, "memory": True, "disks": True}),
        "model-tiles": ("The tiles of the loaded model",
                        {"phase": True, "speed": True, "queue": True, "context": True, "drafter": True, "experts": True}),
    }),
    "disks": ("the disks it watches", {
        "monitor": ("ids: the disks whose load is shown, by their wwid (/sys/block/<disk>/wwid or device/wwid)", {"ids": []}),
    }),
    "downloads": ("the download queue", {
        "queue": ("false: downloads wait while a model is loaded", {"beside_loaded_model": True}),
        "window": ("Download only between these times (the container's time zone); may go over midnight",
                   {"enabled": False, "from": "22:00", "to": "06:00"}),
    }),
    "page-views": ("how the pages are set, the same in every browser", {
        "configs": ('The config list on the dashboard and the Model configs page; view: "groups" (My groups) or "model" (By model)',
                    {"view": ("groups", "model"), "folded": [], "ungrouped_folded": True}),
        "models": ("The groups of the Models page", {"folded": []}),
        "hardware": ("The cards of the Hardware page, by their PCI address", {"folded": []}),
        "sidebar": ("The list below Model configs in the sidebar", {"configs_folded": False}),
    }),
}

TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")

_lock = threading.Lock()


def path_of(config_dir: Path, section: str) -> Path:
    return Path(config_dir) / SETTINGS_DIR / f"{section}.toml"


def defaults(section: str) -> dict:
    return {table: {name: list(v) if isinstance(v, list) else v[0] if isinstance(v, tuple) else v for name, v in values.items()}
            for table, (_, values) in FILES[section][1].items()}


def read(config_dir: Path, section: str) -> dict:
    """A section's settings, defaults filled in. A file that cannot be read raises ConfigError with the reason."""
    label = f"{SETTINGS_DIR}/{section}.toml"
    try:
        return clean(section, tomllib.loads(path_of(config_dir, section).read_text(encoding="utf-8")))
    except FileNotFoundError:
        return defaults(section)
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{label} cannot be read: {exc}") from None
    except ConfigError as exc:
        raise ConfigError(f"{label}: {exc}") from None


def clean(section: str, data: object) -> dict:
    """Check a section as the page or the file gives it. Raises ConfigError with a readable message. Names it does not
    know are skipped, so the file of a newer version still works."""
    if not isinstance(data, dict):
        raise ConfigError(f"The settings of {section} must be tables.")
    out = defaults(section)
    for table, values in out.items():
        given = data.get(table, {})
        if not isinstance(given, dict):
            raise ConfigError(f"'{table}' must be a table.")
        for name, default in values.items():
            value = given.get(name, default)
            if isinstance(default, bool):
                if not isinstance(value, bool):
                    raise ConfigError(f"'{name}' in [{table}] must be true or false.")
            elif isinstance(default, str):
                allowed = FILES[section][1][table][1][name]
                if isinstance(allowed, str):
                    if not isinstance(value, str) or not TIME.fullmatch(value):
                        raise ConfigError(f"'{name}' in [{table}] must be a time like \"{allowed}\".")
                elif value not in allowed:
                    raise ConfigError(f"'{name}' in [{table}] must be " + " or ".join(f'"{a}"' for a in allowed) + ".")
            elif not isinstance(value, list) or not all(
                    isinstance(i, str) and i.strip() and len(i) <= TEXT_MAX and i.isprintable() for i in value):
                raise ConfigError(f"'{name}' in [{table}] must be a list of texts.")
            else:
                value = list(dict.fromkeys(value))
            values[name] = value
    return out


def in_window(now: str, start: str, end: str) -> bool:
    """Whether a time of day ("HH:MM") is between two others; the end is the first minute outside. Over midnight
    too; two equal times are the whole day."""
    return start <= now < end if start < end else now >= start or now < end


def _line(name: str, value: object) -> str:
    if isinstance(value, bool):
        return f"{name} = {'true' if value else 'false'}\n"
    if isinstance(value, str):
        return f"{name} = {_toml_string(value)}\n"
    return f"{name} = [{', '.join(_toml_string(i) for i in value)}]\n"


def _table(section: str, table: str, values: dict) -> str:
    return f"\n[{table}]\n# {FILES[section][1][table][0]}\n" + "".join(_line(k, v) for k, v in values.items())


def dumps(section: str, settings: dict) -> str:
    return HEADER.format(title=FILES[section][0]) + "".join(_table(section, table, values) for table, values in settings.items())


def write(config_dir: Path, section: str, changes: object, owner: Owner) -> dict:
    """Save what the page changed in a section; names it does not send stay as they are in the file, so two browsers that
    change different things do not undo each other. A file that cannot be read is left as it is (ConfigError)."""
    clean(section, changes)
    with _lock:
        now = read(config_dir, section)
        settings = clean(section, {table: {**values, **changes.get(table, {})} for table, values in now.items()})
        text = dumps(section, settings)
        tomllib.loads(text)  # the writer must always produce valid TOML
        write_file(path_of(config_dir, section), text, owner, stop_at=Path(config_dir))
    return settings


# ---- the files as text, for the page's TOML View


def read_text(config_dir: Path, section: str) -> str:
    """The file, completed(); a faulty one as it is; without a file what it would hold (the defaults)."""
    try:
        return completed(section, path_of(config_dir, section).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return dumps(section, defaults(section))
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{SETTINGS_DIR}/{section}.toml cannot be read: {exc}") from None


def completed(section: str, text: str) -> str:
    """The file's text with every setting it does not name yet, at its default, so that the TOML View shows all there are
    (user, 2027-01-02). What is there stays as it is. A text that is not valid, or written in a way this does not know,
    comes back unchanged."""
    try:
        data = tomllib.loads(text)
        before = clean(section, data)
        out = text if text.endswith("\n") or not text else text + "\n"
        for table, values in defaults(section).items():
            if table not in data:
                out += _table(section, table, values)
                continue
            missing = "".join(_line(k, v) for k, v in values.items() if k not in data[table])
            out = re.sub(rf"(?m)^[ \t]*\[[ \t]*{re.escape(table)}[ \t]*\][^\n]*\n", lambda m: m.group(0) + missing, out, count=1)
        return out if clean(section, parse_toml(out)) == before else text
    except (tomllib.TOMLDecodeError, ConfigError):
        return text


def write_text(config_dir: Path, section: str, text: str, owner: Owner) -> None:
    """Save the text as it is, comments too, when it is valid. Unknown names are refused here: a typing error would
    silently do nothing."""
    data = parse_toml(text)
    clean(section, data)
    known = defaults(section)
    unknown = [k for k in data if k not in known] + [f"{t}.{k}" for t in known for k in data.get(t, {}) if k not in known[t]]
    if unknown:
        raise ConfigError(f"Unknown settings: {', '.join(unknown)}.")
    with _lock:
        write_file(path_of(config_dir, section), text, owner, stop_at=Path(config_dir))
