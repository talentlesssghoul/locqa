"""A small parser for the ICU message subset that Flutter gen-l10n accepts.

Covers simple placeholders `{name}`, `{n, number}`-style arguments and `plural` / `select`
arguments with nested messages. Apostrophe escaping (gen-l10n `use-escaping`) is off by default
in Flutter, so quotes are treated as plain text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .i18n import msg

PLURAL_CATEGORIES = {"zero", "one", "two", "few", "many", "other"}
_EXACT = re.compile(r"^=\d+$")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class IcuError(ValueError):
    pass


@dataclass
class Arg:
    name: str
    kind: str | None = None  # None for {name}; "plural", "select", "number", ...
    options: dict[str, list] = field(default_factory=dict)


Node = str | Arg


def parse(text: str) -> list[Node]:
    nodes, _ = _nodes(text, 0, top=True)
    return nodes


def _nodes(s: str, i: int, top: bool) -> tuple[list[Node], int]:
    nodes: list[Node] = []
    buf: list[str] = []
    while i < len(s):
        c = s[i]
        if c == "{":
            if buf:
                nodes.append("".join(buf))
                buf = []
            arg, i = _arg(s, i + 1)
            nodes.append(arg)
        elif c == "}":
            if top:
                raise IcuError(msg("unexpected_close", pos=i))
            if buf:
                nodes.append("".join(buf))
            return nodes, i
        else:
            buf.append(c)
            i += 1
    if not top:
        raise IcuError(msg("unclosed_brace"))
    if buf:
        nodes.append("".join(buf))
    return nodes, i


def _arg(s: str, i: int) -> tuple[Arg, int]:
    j = i
    while j < len(s) and s[j] not in ",{}":
        j += 1
    if j >= len(s) or s[j] == "{":
        raise IcuError(msg("unclosed_placeholder", pos=i - 1))
    name = s[i:j].strip()
    if not _IDENT.match(name):
        raise IcuError(msg("bad_name", name=name))
    if s[j] == "}":
        return Arg(name), j + 1

    k = j + 1
    while k < len(s) and s[k] not in ",{}":
        k += 1
    if k >= len(s) or s[k] == "{":
        raise IcuError(msg("unclosed_argument", name=name))
    kind = s[j + 1 : k].strip()
    if s[k] == "}":
        return Arg(name, kind), k + 1

    # Options: selector{message} selector{message} ...
    arg = Arg(name, kind)
    i = k + 1
    while True:
        while i < len(s) and s[i].isspace():
            i += 1
        if i >= len(s):
            raise IcuError(msg("unclosed_argument", name=name))
        if s[i] == "}":
            return arg, i + 1
        m = i
        while m < len(s) and s[m] not in "{}" and not s[m].isspace():
            m += 1
        selector = s[i:m]
        while m < len(s) and s[m].isspace():
            m += 1
        if not selector or m >= len(s) or s[m] != "{":
            raise IcuError(msg("missing_open", selector=selector, name=name))
        sub, end = _nodes(s, m + 1, top=False)
        arg.options[selector] = sub
        i = end + 1


def walk(nodes: list[Node]):
    """Yield every Arg in the tree, depth first."""
    for n in nodes:
        if isinstance(n, Arg):
            yield n
            for sub in n.options.values():
                yield from walk(sub)


def placeholders(nodes: list[Node]) -> set[str]:
    return {a.name for a in walk(nodes)}


def choice_args(nodes: list[Node]) -> dict[str, Arg]:
    """Plural and select arguments by name."""
    return {a.name: a for a in walk(nodes) if a.kind in ("plural", "select")}


def plain_text(nodes: list[Node]) -> str:
    """Text a user would see, keeping {name} markers and taking the `other` branch of choices."""
    out: list[str] = []
    for n in nodes:
        if isinstance(n, str):
            out.append(n)
        elif n.options:
            branch = n.options.get("other") or next(iter(n.options.values()))
            out.append(plain_text(branch))
        else:
            out.append("{" + n.name + "}")
    return "".join(out)


def is_valid_selector(selector: str, kind: str) -> bool:
    if kind == "plural":
        return selector in PLURAL_CATEGORIES or bool(_EXACT.match(selector))
    return bool(selector)


_PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")


def strip_placeholders(text: str) -> str:
    return _PLACEHOLDER.sub(" ", text)


def visible_length(text: str, placeholder_len: int = 5) -> int:
    """Length on screen, counting each {placeholder} as a typical value of `placeholder_len` chars."""
    return len(_PLACEHOLDER.sub("x" * placeholder_len, text).strip())
