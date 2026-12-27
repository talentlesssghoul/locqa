"""A small parser for the ICU message subset that Flutter gen-l10n accepts.

Covers simple placeholders `{name}`, `{n, number}`-style arguments and `plural` / `select`
arguments with nested messages. Apostrophe escaping (gen-l10n `use-escaping`) is off by default
in Flutter, so quotes are treated as plain text.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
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
    if not kind:
        raise IcuError(msg("missing_type", name=name))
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
        if selector in arg.options:
            raise IcuError(msg("duplicate_selector", selector=selector, name=name))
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
    """Index choice names. Use choices() when validating individual occurrences."""
    return {a.name: a for a in choices(nodes)}


def choices(nodes: list[Node]) -> Iterator[Arg]:
    """Yield all choices, even when sibling branches reuse a variable."""
    return (a for a in walk(nodes) if a.kind in ("plural", "select"))


def _direct_choices(nodes: list[Node]) -> dict[tuple[str, str], Arg]:
    groups: dict[tuple[str, str], list[Arg]] = defaultdict(list)
    for node in nodes:
        if isinstance(node, Arg) and node.kind in ("plural", "select"):
            groups[(node.name, node.kind)].append(node)
    # The translation may reorder repeated choices. Do not guess their pairing.
    return {key: group[0] for key, group in groups.items() if len(group) == 1}


def branch_losses(
    source: list[Node], target: list[Node], shared: frozenset[str] = frozenset(), path: tuple[str, ...] = ()
) -> Iterator[str]:
    """Compare matching paths without assuming locales use the same plural categories."""
    translated = _direct_choices(target)
    for key, original in _direct_choices(source).items():
        choice = translated.get(key)
        if choice is None:
            continue
        # A translation can factor a value out of the choice into the surrounding text.
        outside = shared | {choice.name} | placeholders([n for n in target if n is not choice])
        for selector, expected in original.options.items():
            if selector not in choice.options:
                continue
            actual = choice.options[selector]
            here = (*path, f"{choice.name}={selector}")
            missing = placeholders(expected) - placeholders(actual) - outside
            if missing:
                names = ", ".join("{" + name + "}" for name in sorted(missing))
                yield msg("branch_missing", path=" / ".join(here), names=names)
            else:
                yield from branch_losses(expected, actual, outside, here)


def plain_text(nodes: list[Node]) -> str:
    """Text a user would see, keeping {name} markers and taking the `other` branch of choices."""
    out: list[str] = []
    for n in nodes:
        if isinstance(n, str):
            out.append(n)
        elif n.options:
            branch = n.options["other"] if "other" in n.options else next(iter(n.options.values()))
            out.append(plain_text(branch))
        else:
            out.append("{" + n.name + "}")
    return "".join(out)


def choice_error(arg: Arg) -> str | None:
    """Validate one choice without deduplicating occurrences by argument name."""
    bad = [sel for sel in arg.options if not is_valid_selector(sel, arg.kind)]
    if bad:
        return msg("unknown_forms", name=arg.name, forms=", ".join(bad))
    if "other" not in arg.options:
        return msg("missing_other", name=arg.name, kind=arg.kind)
    return None


def is_valid_selector(selector: str, kind: str | None) -> bool:
    if kind == "plural":
        return selector in PLURAL_CATEGORIES or bool(_EXACT.match(selector))
    return bool(selector)


_PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")


def strip_placeholders(text: str) -> str:
    return _PLACEHOLDER.sub(" ", text)


def visible_length(text: str, placeholder_len: int = 5) -> int:
    """Length on screen, counting each {placeholder} as a typical value of `placeholder_len` chars."""
    return len(_PLACEHOLDER.sub("x" * placeholder_len, text).strip())
