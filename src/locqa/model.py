"""Findings and the shared context every check reads."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from functools import cached_property

from . import icu, lang
from .arb import Arb
from .glossary import GlossaryEntry

ISSUE_TYPES = (
    "untranslated",
    "same_as_source",
    "placeholder_mismatch",
    "plural_mismatch",
    "glossary_violation",
    "length_overflow",
    "machine_translation_suspect",
    "inconsistent_term",
    "suffix_harmony",
    "orthography",
    "wrong_language",
    "case_mismatch",
)
# The task allows only its own types in report.json; a case mismatch is reported as orthography.
REPORTED_AS = {"case_mismatch": "orthography"}
SEVERITIES = ("high", "medium", "low")


@dataclass
class Issue:
    key: str
    issue_type: str
    severity: str
    source: str | None
    target: str | None
    evidence: str
    # A full replacement for the target string, or None when the fix needs a human or an LLM.
    suggestion: str | None = None
    confidence: float = 0.5
    reviewed_by_human: bool = False
    status: str | None = None  # "new" or "known" when checked against a baseline
    # Where the finding came from and which independent full passes flagged it too; kept out of
    # report.json, used to weigh model findings against each other.
    origin: str = "rules"
    passes: set[str] = field(default_factory=set)
    # "findings", or "term_preferences" for a glossary decision that replaces the file's own
    # most common variant: a native speaker's choice, fixed in the ARB but not counted as an error.
    section: str = "findings"

    def to_dict(self) -> dict:
        d = {
            "key": self.key,
            "issue_type": REPORTED_AS.get(self.issue_type, self.issue_type),
            "severity": self.severity,
            "source": self.source,
            "target": self.target,
            "evidence": self.evidence,
            "suggestion": self.suggestion,
            "confidence": round(self.confidence, 2),
            "reviewed_by_human": self.reviewed_by_human,
        }
        if self.status:
            d["status"] = self.status
        return d


@dataclass
class Parsed:
    raw: str
    nodes: list | None
    error: str | None

    @property
    def text(self) -> str:
        """What the user sees; falls back to the raw string when ICU does not parse."""
        return icu.plain_text(self.nodes) if self.nodes is not None else self.raw


def is_message_key(key: str) -> bool:
    """`name@description`-style keys hold notes for translators, not UI text."""
    return not key.startswith("@") and "@" not in key


def parse(raw: str) -> Parsed:
    try:
        return Parsed(raw, icu.parse(raw), None)
    except icu.IcuError as e:
        return Parsed(raw, None, str(e))


@dataclass
class Context:
    source: Arb
    target: Arb
    refs: list[Arb] = field(default_factory=list)
    glossary: list[GlossaryEntry] = field(default_factory=list)

    @cached_property
    def lang(self) -> lang.LangProfile:
        return lang.profile(self.target.lang)

    @cached_property
    def src(self) -> dict[str, Parsed]:
        return {k: parse(v) for k, v in self.source.messages.items()}

    @cached_property
    def tgt(self) -> dict[str, Parsed]:
        return {k: parse(v) for k, v in self.target.messages.items()}

    @cached_property
    def pairs(self) -> list[tuple[str, Parsed, Parsed]]:
        """Keys present and non-empty in both files, in source order."""
        return [
            (k, s, self.tgt[k])
            for k, s in self.src.items()
            if k in self.tgt and self.tgt[k].raw.strip() and is_message_key(k)
        ]

    @cached_property
    def target_vocab(self) -> Counter:
        return lang.vocab(p.text for p in self.tgt.values())

    @cached_property
    def translated_vocab(self) -> Counter:
        """Target words from strings that differ from the source, i.e. real translations."""
        return lang.vocab(t.text for _, s, t in self.pairs if t.raw.strip() != s.raw.strip())

    @cached_property
    def source_vocab(self) -> Counter:
        return lang.vocab(p.text for p in self.src.values())

    def ref(self, code: str) -> Arb | None:
        return next((r for r in self.refs if r.lang == code), None)
