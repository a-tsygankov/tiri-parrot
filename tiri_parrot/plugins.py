"""Pluggable logic parts with settings that can be saved, loaded and replayed. Standard library only.

A part is a small frozen dataclass whose fields are made with number(). A Registry holds
the parts of one kind and turns them into flat settings, such as

    {"rule_just_seen": true, "rule_just_seen_seconds": 1.0, ...}

The simulator, its recordings and reruns store and compare exactly this form. Profiles
saves such settings under a name as a JSON file; the same file configures the robot.

recognition.py is the first kind. Game logic can become the second one: give it its own
Registry with another prefix, and settings, saving and the page's controls come with it.
"""
import json
import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import ClassVar

SCHEMA = 1
# What a person may call saved settings. Nothing that means something in HTML: pages show it as it is.
NAME = re.compile(r"^[^\W_][\w .,()%+-]{0,39}$")


def number(default, low, high, label, step=0.05):
    """A tunable number of a part, with its range and its name on the page."""
    return field(default=default, metadata={"low": low, "high": high, "label": label, "step": step})


@dataclass(frozen=True)
class Part:
    id: ClassVar[str]
    title: ClassVar[str]
    detail: ClassVar[str]


class Registry:
    def __init__(self, kind, prefix):
        self.kind, self.prefix = kind, prefix
        self.parts = {}  # id -> class, in the order they are shown
        self.presets = {}  # name -> flat settings, fixed in the code

    def add(self, cls):
        """Class decorator."""
        if cls.id in self.parts:
            raise ValueError(f"two parts are called {cls.id}")
        self.parts[cls.id] = cls
        return cls

    def _numbers(self):
        for part in self.parts.values():
            for f in fields(part):
                yield f"{self.prefix}_{part.id}_{f.name}", part, f

    def numbers(self):
        """(low, high) of every number, by setting name."""
        return {key: (float(f.metadata["low"]), float(f.metadata["high"])) for key, _, f in self._numbers()}

    def switches(self):
        return tuple(f"{self.prefix}_{name}" for name in self.parts)

    def settings(self, on=()):
        """Default numbers, with only the parts in `on` switched on."""
        return {key: key.removeprefix(f"{self.prefix}_") in on for key in self.switches()} \
            | {key: float(f.default) for key, _, f in self._numbers()}

    def pick(self, settings):
        """The settings of this kind out of a larger set, missing ones filled in (parts off)."""
        own = self.settings()
        return own | {k: v for k, v in settings.items() if k in own}

    def check(self, settings):
        """Complete settings of this kind from possibly partial ones, or ValueError."""
        if not isinstance(settings, dict):
            raise ValueError("settings must be an object")
        limits, switches = self.numbers(), self.switches()
        for key, value in settings.items():
            if key in switches:
                if not isinstance(value, bool):
                    raise ValueError(f"{key} must be true or false")
            elif key not in limits:
                raise ValueError(f"unknown {self.kind} setting {key}")
            elif isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not limits[key][0] <= value <= limits[key][1]:
                raise ValueError(f"{key} must be between {limits[key][0]:g} and {limits[key][1]:g}")
        return self.pick({k: v if isinstance(v, bool) else float(v) for k, v in settings.items()})

    def make(self, settings):
        """The parts that are switched on, with their numbers. Settings of other kinds are ignored."""
        out = []
        for name, cls in self.parts.items():
            if settings.get(f"{self.prefix}_{name}") is True:
                keys = {f.name: f"{self.prefix}_{name}_{f.name}" for f in fields(cls)}
                out.append(cls(**{n: settings[key] for n, key in keys.items() if key in settings}))
        return tuple(out)

    def same(self, a, b):
        """Whether two settings do the same. Numbers of parts that are off do not matter."""
        return self.make(self.pick(a)) == self.make(self.pick(b))

    def describe(self):
        """What a page needs to show the parts and their controls."""
        out = {name: {"id": name, "switch": f"{self.prefix}_{name}", "title": p.title, "detail": p.detail, "numbers": []}
               for name, p in self.parts.items()}
        for key, part, f in self._numbers():
            out[part.id]["numbers"].append({"name": key} | {k: f.metadata[k] for k in ("label", "low", "high", "step")})
        return list(out.values())

    def load(self, name_or_path):
        """Settings from a preset or a file saved by Profiles."""
        if name_or_path in self.presets:
            return self.presets[name_or_path]
        if not Path(name_or_path).is_file():
            raise ValueError(f"{self.kind} settings must be one of {', '.join(self.presets)} or a saved file")
        return self.read(name_or_path)[1]

    def read(self, path):
        """(name, settings) of a saved file."""
        try:
            data = json.loads(Path(path).read_text("utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"cannot read {Path(path).name}") from exc
        if not isinstance(data, dict) or data.get("kind") != f"tiri-{self.kind}-settings" or data.get("schema") != SCHEMA \
                or not isinstance(data.get("name"), str) or not NAME.match(data["name"]):
            raise ValueError(f"{Path(path).name} does not hold {self.kind} settings")
        return data["name"], self.check(data.get("settings"))


class Profiles:
    """Named settings of one kind, one JSON file each."""

    def __init__(self, folder, registry):
        self.folder, self.registry = Path(folder) / registry.kind, registry

    def _path(self, name):
        if not isinstance(name, str) or not NAME.match(name) or name != name.strip():
            raise ValueError("a name has 1 to 40 letters, digits, spaces or . , ( ) % + - _ and starts with a letter or digit")
        if name.casefold() in (p.casefold() for p in self.registry.presets):
            raise ValueError(f"{name} is built in; choose another name")
        # not the name itself: Windows forbids some names and ignores case
        return self.folder / (name.casefold().encode("utf-8").hex() + ".json")

    def save(self, name, settings):
        path, clean = self._path(name), self.registry.check(self.registry.pick(settings))
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"kind": f"tiri-{self.registry.kind}-settings", "schema": SCHEMA, "name": name,
                                         "settings": clean}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temporary, path)
        return path

    def saved(self):
        """name -> settings. A file that cannot be used is left out."""
        out = {}
        for path in self.folder.glob("*.json"):
            try:
                name, settings = self.registry.read(path)
            except ValueError:
                continue
            out[name] = settings
        return dict(sorted(out.items(), key=lambda x: x[0].casefold()))

    def get(self, name):
        found = self.registry.presets | self.saved()
        if not isinstance(name, str) or name not in found:
            raise ValueError(f"no {self.registry.kind} settings with that name")
        return found[name]

    def name_of(self, settings):
        """The preset or saved name that does the same as `settings`, or None."""
        found = self.registry.presets | self.saved()
        return next((name for name, known in found.items() if self.registry.same(settings, known)), None)

    def delete(self, name):
        path = self._path(name)
        if not path.is_file():
            raise ValueError(f"no {self.registry.kind} settings with that name")
        path.unlink()

    def listing(self):
        return {"parts": self.registry.describe(), "presets": self.registry.presets, "saved": self.saved()}


__all__ = ["Part", "Profiles", "Registry", "number"]
