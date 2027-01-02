"""The config groups of the dashboard and the Model configs page (user, 2026-12-15): named groups the person makes and fills by drag and drop.

Kept in /config/supervisor-settings/model-config-groups.toml, apart from the model configs in /config/models/ (user:
the supervisor's settings never mix with the model configs). One file for every browser. Rules:

- Groups have a name (1 to 64 characters, no control characters) and keep their order; names are unique, compared
  without regard to case.
- A config belongs to at most one group. A config that is in no group is "ungrouped" (shown under "Ungrouped").
- A group can be empty: taking or deleting its last config keeps it. Only deleting the group removes it.
- The file is written atomically and owned like the model configs (PUID/PGID), so it stays editable from the host.

The file:

    [[group]]
    name = "Coding"
    configs = ["qwen-coder", "test-coder"]
"""

from __future__ import annotations

import threading
import tomllib
from pathlib import Path

from ..core.ownership import Owner, write_file
from ..strata.launcher import LaunchError, check_model_name
from ..strata.model_config import ConfigError, _toml_string, parse_toml

SETTINGS_DIR = "supervisor-settings"
FILE_NAME = "model-config-groups.toml"
NAME_MAX = 64
HEADER = ("# Strata Supervisor: the groups of model configs. Written by the dashboard and the Model configs page; you can "
          "edit it by hand.\n# Each [[group]] has a name and the names of its configs; a config is in at most one group.\n")

_lock = threading.Lock()


def path_of(config_dir: Path) -> Path:
    return Path(config_dir) / SETTINGS_DIR / FILE_NAME


def read_text(config_dir: Path) -> str:
    """The file as it is, for the Settings page's TOML View; without a file an empty one with its explanation."""
    try:
        return path_of(config_dir).read_text(encoding="utf-8")
    except FileNotFoundError:
        return HEADER
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{SETTINGS_DIR}/{FILE_NAME} cannot be read: {exc}") from None


def write_text(config_dir: Path, text: str, owner: Owner) -> None:
    """Save the text from the TOML View as it is, comments too, when it is valid."""
    data = parse_toml(text)
    groups = data.get("group", [])
    clean(groups)
    unknown = [k for k in data if k != "group"] + [f"group.{k}" for g in groups for k in g if k not in ("name", "configs")]
    if unknown:
        raise ConfigError(f"Unknown settings: {', '.join(dict.fromkeys(unknown))}.")
    with _lock:
        write_file(path_of(config_dir), text, owner, stop_at=Path(config_dir))


def read(config_dir: Path) -> list[dict]:
    """The groups in their order: [{"name", "configs"}]. No file: no groups. A file that cannot be read raises
    ConfigError with the reason, so the page can say it instead of dropping the groups."""
    path = path_of(config_dir)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{SETTINGS_DIR}/{FILE_NAME} cannot be read: {exc}") from None
    groups = data.get("group", [])
    if not isinstance(groups, list):
        raise ConfigError(f"{SETTINGS_DIR}/{FILE_NAME}: 'group' must be a list of [[group]] tables.")
    try:
        return clean(groups)
    except ConfigError as exc:
        raise ConfigError(f"{SETTINGS_DIR}/{FILE_NAME}: {exc}") from None


def clean(groups: object) -> list[dict]:
    """Check a list of groups as the page or the file gives it. Raises ConfigError with a readable message."""
    if not isinstance(groups, list):
        raise ConfigError("The groups must be a list.")
    out: list[dict] = []
    names: set[str] = set()
    placed: dict[str, str] = {}
    for group in groups:
        if not isinstance(group, dict):
            raise ConfigError("Each group needs a name and a list of configs.")
        name = group.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ConfigError("A group needs a name.")
        name = name.strip()
        if len(name) > NAME_MAX:
            raise ConfigError(f"The group name {name[:20]!r}… is longer than {NAME_MAX} characters.")
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in name):
            raise ConfigError(f"The group name {name!r} contains a control character.")
        if name.casefold() in names:
            raise ConfigError(f"There is already a group called {name!r}.")
        names.add(name.casefold())
        configs = group.get("configs", [])
        if not isinstance(configs, list) or not all(isinstance(c, str) for c in configs):
            raise ConfigError(f"The configs of {name!r} must be a list of config names.")
        kept: list[str] = []
        for config in configs:
            try:
                check_model_name(config)
            except LaunchError as exc:
                raise ConfigError(str(exc)) from None
            if config in placed:
                raise ConfigError(f"{config} is in two groups: {placed[config]!r} and {name!r}.")
            placed[config] = name
            kept.append(config)
        out.append({"name": name, "configs": kept})
    return out


def dumps(groups: list[dict]) -> str:
    parts = [HEADER]
    for group in groups:
        configs = ", ".join(_toml_string(c) for c in group["configs"])
        parts.append(f"\n[[group]]\nname = {_toml_string(group['name'])}\nconfigs = [{configs}]\n")
    return "".join(parts)


def write(config_dir: Path, groups: object, owner: Owner) -> list[dict]:
    """Check and save the whole list (the page sends it after every change). Returns what was saved."""
    groups = clean(groups)
    text = dumps(groups)
    tomllib.loads(text)  # the writer must always produce valid TOML
    with _lock:
        write_file(path_of(config_dir), text, owner, stop_at=Path(config_dir))
    return groups


def rename_config(config_dir: Path, name: str, new_name: str, owner: Owner) -> None:
    """A renamed config keeps its group and its place in it."""
    with _lock:
        try:
            groups = read(config_dir)
        except ConfigError:
            return  # a broken file is left as it is; the page shows why it cannot be read
    if not any(name in g["configs"] for g in groups):
        return
    # a name left over by hand in the file must not end up twice
    write(config_dir, [{"name": g["name"], "configs": [new_name if c == name else c for c in g["configs"] if c != new_name]}
                       for g in groups], owner)


def forget_config(config_dir: Path, name: str, owner: Owner) -> None:
    """A deleted config leaves its group; the group stays, also when it is empty now. No file: nothing to do."""
    with _lock:
        try:
            groups = read(config_dir)
        except ConfigError:
            return  # a broken file is left as it is; the page shows why it cannot be read
    if not any(name in g["configs"] for g in groups):
        return
    write(config_dir, [{"name": g["name"], "configs": [c for c in g["configs"] if c != name]} for g in groups], owner)
