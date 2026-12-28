"""Reading Flutter ARB files without losing key order, repeated keys or section markers.

Real ARB files repeat keys: `@@comment` section markers, and sometimes a message key in two
sections. A plain JSON parser keeps only the last value, like Dart does at runtime, so
`messages` follows that rule while `pairs` keeps everything for reports and rewriting.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# language[_Script][_REGION]. Case separates a language from the words before it (`my_app_kk`);
# an all-lowercase region or script is accepted after a two-letter language only (`app_pt_br`).
_LOCALE_IN_NAME = re.compile(
    r"_([a-z]{2}_(?:[a-z]{2}|[a-z]{4})|[a-z]{2,3}(?:_[A-Z][a-z]{3})?(?:_(?:[A-Z]{2}|[0-9]{3}))?)\.arb$"
)


def _pairs_hook(pairs: list[tuple[str, Any]]) -> list[tuple[str, Any]]:
    return pairs


def _to_dict(value: Any) -> Any:
    """Nested metadata objects become plain dicts (last key wins)."""
    if isinstance(value, list) and all(isinstance(p, tuple) and len(p) == 2 for p in value):
        return {k: _to_dict(v) for k, v in value}
    return value


@dataclass
class Arb:
    path: Path | None
    pairs: list[tuple[str, Any]]
    locale: str
    data: dict = field(init=False)

    def __post_init__(self) -> None:
        self.data = {k: v for k, v in self.pairs}

    @classmethod
    def load(cls, path: str | Path) -> "Arb":
        path = Path(path)
        with path.open(encoding="utf-8-sig") as f:
            raw = json.load(f, object_pairs_hook=_pairs_hook)
        if not isinstance(raw, list):
            raise ValueError(f"{path}: ARB must be a JSON object")
        pairs = [(k, _to_dict(v)) for k, v in raw]
        data = dict(pairs)
        locale = data.get("@@locale") or locale_from_name(path.name) or "und"
        return cls(path, pairs, str(locale))

    @classmethod
    def from_dict(cls, data: dict, locale: str | None = None, path: Path | None = None) -> "Arb":
        return cls(path, list(data.items()), locale or str(data.get("@@locale", "und")))

    @property
    def messages(self) -> dict[str, str]:
        """Message keys in order of first appearance, with the value that wins at runtime."""
        return {k: v for k, v in self.data.items() if not k.startswith("@") and isinstance(v, str)}

    @property
    def sections(self) -> dict[str, str]:
        """Key → the `@@comment` section it first appears under."""
        out: dict[str, str] = {}
        section = ""
        for k, v in self.pairs:
            if k == "@@comment" and isinstance(v, str):
                section = v
            elif not k.startswith("@"):
                out.setdefault(k, section)
        return out

    @property
    def duplicates(self) -> dict[str, list[str]]:
        """Message keys that appear more than once, with every value in file order."""
        seen: dict[str, list[str]] = {}
        for k, v in self.pairs:
            if not k.startswith("@") and isinstance(v, str):
                seen.setdefault(k, []).append(v)
        return {k: vs for k, vs in seen.items() if len(vs) > 1}

    def meta(self, key: str) -> dict:
        m = self.data.get("@" + key)
        return m if isinstance(m, dict) else {}

    def description(self, key: str) -> str:
        d = self.meta(key).get("description")
        return d if isinstance(d, str) else ""

    def placeholder_type(self, key: str, name: str) -> str | None:
        ph = self.meta(key).get("placeholders")
        if isinstance(ph, dict) and isinstance(ph.get(name), dict):
            t = ph[name].get("type")
            return t if isinstance(t, str) else None
        return None

    @property
    def lang(self) -> str:
        return self.locale.replace("-", "_").split("_")[0].lower()


def locale_from_name(name: str) -> str | None:
    m = _LOCALE_IN_NAME.search(name)
    return m.group(1) if m else None
