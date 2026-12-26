"""Semantic review through a locally installed coding agent: Claude Code (`claude -p`) or Codex.

No API key handling of our own: the agent uses whatever login its owner already has. Strings go
in batches with the same instructions a human-run pass uses (locqa/prompts/review_kk.md), the file's
own terminology and the glossary sit in the system prompt (cached across batches), and every
answer is stored on disk by a hash of its input, so a second run costs nothing and gives the
same report.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .align import mine_terms
from .handoff import rows_for_review
from .i18n import msg
from .model import ISSUE_TYPES, SEVERITIES, Context, Issue

PROMPT_VERSION = "review_kk/1"
PROMPTS = Path(__file__).resolve().parent / "prompts"

_CLI_NOTE = """

## Режим CLI

Таблица терминов и глоссарий приведены ниже, файлы читать не нужно. Пакет строк приходит во входном
сообщении. Ответ — только JSONL, по одной находке на строку, без markdown и пояснений. Если в пакете
нет ошибок, ответь пустой строкой.
"""


@dataclass
class Answer:
    text: str
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None
    cached: bool = False


@dataclass
class RunStats:
    provider: str
    model: str | None
    batches: int = 0
    cached_batches: int = 0
    failed_batches: int = 0
    strings: int = 0
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        per_1000 = self.cost_usd / self.strings * 1000 if self.strings else 0.0
        return {
            "provider": self.provider, "model": self.model, "prompt_version": PROMPT_VERSION,
            "batches": self.batches, "cached_batches": self.cached_batches,
            "failed_batches": self.failed_batches, "strings": self.strings,
            "cost_usd": round(self.cost_usd, 4), "cost_per_1000_strings_usd": round(per_1000, 4),
            "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
        }


class ClaudeCode:
    """`claude -p` with tools off and our own system prompt: a plain completion, billed to the
    owner's Claude login. The run reports its own cost."""

    name = "claude"

    def __init__(self, model: str | None = "sonnet", exe: str | None = None, timeout: int = 1200):
        self.model = model
        self.exe = exe or os.environ.get("LOCQA_CLAUDE_BIN") or "claude"
        self.timeout = timeout

    def available(self) -> bool:
        return shutil.which(self.exe) is not None

    def ask(self, system: str, prompt: str, data: str) -> Answer:
        cmd = [self.exe, "-p", prompt, "--output-format", "json", "--no-session-persistence",
               "--system-prompt", system, "--tools", ""]
        if self.model:
            cmd += ["--model", self.model]
        # A neutral working folder, so no project instructions or hooks leak into the review.
        proc = subprocess.run(cmd, input=data, capture_output=True, text=True,
                              timeout=self.timeout, cwd=tempfile.gettempdir())
        try:
            out = json.loads(proc.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return Answer("", error=(proc.stderr or proc.stdout or "нет ответа").strip()[:300])
        usage = out.get("usage") or {}
        tokens_in = sum(int(usage.get(k) or 0) for k in
                        ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        return Answer(
            text=out.get("result") or "",
            cost_usd=float(out.get("total_cost_usd") or 0.0),
            input_tokens=tokens_in,
            output_tokens=int(usage.get("output_tokens") or 0),
            error=str(out.get("result"))[:300] if out.get("is_error") else None,
        )


class Codex:
    """`codex exec` in a read-only sandbox; the last message is the answer. Codex does not
    report a price, so the cost stays unknown (0)."""

    name = "codex"

    def __init__(self, model: str | None = None, exe: str | None = None, timeout: int = 1800):
        self.model = model
        self.exe = exe or os.environ.get("LOCQA_CODEX_BIN") or "codex"
        self.timeout = timeout

    def available(self) -> bool:
        return shutil.which(self.exe) is not None

    def ask(self, system: str, prompt: str, data: str) -> Answer:
        with tempfile.TemporaryDirectory(prefix="locqa-codex-") as tmp:
            last = Path(tmp) / "answer.txt"
            cmd = [self.exe, "exec", "-s", "read-only", "--skip-git-repo-check", "-C", tmp,
                   "-o", str(last), f"{system}\n\n{prompt}"]
            if self.model:
                cmd[2:2] = ["-m", self.model]
            proc = subprocess.run(cmd, input=data, capture_output=True, text=True, timeout=self.timeout)
            if not last.exists():
                return Answer("", error=(proc.stderr or "нет ответа").strip()[-300:])
            return Answer(last.read_text(encoding="utf-8"))


class AnthropicAPI:
    """The Claude API with the caller's own key (ANTHROPIC_API_KEY, or a profile from `ant auth
    login`): no Claude Code needed. Needs the `anthropic` package: pip install "locqa[api]"."""

    name = "anthropic"
    # $ per million input and output tokens, for the cost line in the report.
    PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}

    def __init__(self, model: str | None = None, exe: str | None = None, timeout: int = 1200):
        self.model = model or "claude-opus-5-5"
        self.exe = "anthropic (pip install anthropic)"
        self.timeout = timeout

    def available(self) -> bool:
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return True

    def ask(self, system: str, prompt: str, data: str) -> Answer:
        import anthropic
        client = anthropic.Anthropic(timeout=self.timeout)
        try:
            # A long batch answer: stream it, so a big max_tokens does not hit the HTTP timeout.
            with client.beta.messages.stream(
                model=self.model, max_tokens=64000, system=system,
                messages=[{"role": "user", "content": f"{prompt}\n\n{data}"}],
                output_config={"effort": "medium"},
                # A request a safety classifier declines is re-run on a fallback model.
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            ) as stream:
                msg = stream.get_final_message()
        except anthropic.APIStatusError as e:
            return Answer("", error=f"{e.status_code}: {e.message}"[:300])
        except anthropic.APIConnectionError as e:
            return Answer("", error=f"нет связи с API: {e}"[:300])
        if msg.stop_reason == "refusal":
            return Answer("", error="модель отказалась отвечать на этот пакет")
        usage = msg.usage
        tokens_in = sum(int(getattr(usage, k, 0) or 0) for k in
                        ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        tokens_out = int(usage.output_tokens or 0)
        price_in, price_out = self.PRICES.get(self.model, (0.0, 0.0))
        return Answer(
            text="".join(b.text for b in msg.content if b.type == "text"),
            cost_usd=(tokens_in * price_in + tokens_out * price_out) / 1_000_000,
            input_tokens=tokens_in, output_tokens=tokens_out,
        )


PROVIDERS = {"claude": ClaudeCode, "codex": Codex, "anthropic": AnthropicAPI}


def system_prompt(ctx: Context, max_terms: int = 200) -> str:
    parts = [(PROMPTS / "review_kk.md").read_text(encoding="utf-8"), _CLI_NOTE]
    terms = mine_terms(ctx)[:max_terms]
    if terms:
        parts.append("\n## Терминология файла (ru_stem → kk_prefix, строк, из них так, ключи-отступления)\n")
        parts += [f"{t.ru_stem} → {t.kk_prefix}\t{t.keys}\t{t.together}\t{','.join(t.deviations[:8])}\n" for t in terms]
    if ctx.glossary:
        parts.append("\n## Глоссарий (ru | kk | неверные варианты | комментарий)\n")
        parts += [f"{e.ru} | {' / '.join(e.kk)} | {' / '.join(e.avoid)} | {e.comment[:160]}\n" for e in ctx.glossary]
    return "".join(parts)


def _cache_path(cache: Path, provider, system: str, batch: str) -> Path:
    h = hashlib.sha256("\0".join([provider.name, provider.model or "", PROMPT_VERSION, system, batch]).encode())
    return cache / f"{h.hexdigest()[:32]}.json"


def batch_key(batch: list[dict]) -> str:
    """The strings themselves, not what the rules said about them: a rule tweak must not throw the
    paid answers away."""
    return "".join(json.dumps({k: v for k, v in r.items() if k != "rule_findings"}, ensure_ascii=False) + "\n"
                   for r in batch)


def parse_answer(text: str, keys: set[str]) -> tuple[list[dict], int]:
    """Findings from the model's JSONL; lines that are not valid findings are counted and dropped."""
    found, bad = [], 0
    for line in text.splitlines():
        line = line.strip().strip("`")
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if d.get("key") in keys and d.get("issue_type") in ISSUE_TYPES:
            found.append(d)
        else:
            bad += 1
    return found, bad


def to_issues(found: list[dict], ctx: Context, origin: str) -> list[Issue]:
    issues = []
    for d in found:
        key = d["key"]
        t = ctx.tgt.get(key)
        try:
            conf = min(max(float(d.get("confidence", 0.7)), 0.0), 1.0)
        except (TypeError, ValueError):
            conf = 0.7
        issues.append(Issue(
            key, d["issue_type"], d.get("severity") if d.get("severity") in SEVERITIES else "medium",
            ctx.src[key].raw, t.raw if t is not None else None,
            f"{str(d.get('evidence', '')).strip()} [{origin}]".strip(),
            suggestion=d.get("suggestion") if isinstance(d.get("suggestion"), str) and d.get("suggestion") else None,
            confidence=conf, origin=origin, passes={origin},
        ))
    return issues


def semantic_review(ctx: Context, rule_issues: list[Issue], provider, batch_size: int = 150,
                    workers: int = 4, cache_dir: str | Path = ".locqa-cache",
                    max_cost_usd: float | None = None, log=None) -> tuple[list[Issue], RunStats]:
    log = log or (lambda msg: print(msg, file=sys.stderr, flush=True))
    rows = rows_for_review(ctx, rule_issues)
    batches = [rows[i:i + batch_size] for i in range(0, len(rows), batch_size)]
    system = system_prompt(ctx)
    prompt = "Проверь пакет строк из входного сообщения по инструкции. Ответ — только JSONL."
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    stats = RunStats(provider.name, provider.model, batches=len(batches), strings=len(rows))
    origin = f"LLM: {provider.name}" + (f"/{provider.model}" if provider.model else "")

    def run(n: int, batch: list[dict]) -> tuple[int, list[dict], Answer]:
        data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in batch)
        path = _cache_path(cache, provider, system, batch_key(batch))
        if path.exists():
            a = Answer(**json.loads(path.read_text(encoding="utf-8")))
            a.cached = True
        else:
            if max_cost_usd is not None and stats.cost_usd >= max_cost_usd:
                return n, [], Answer("", error="превышен лимит стоимости --llm-max-cost")
            a = provider.ask(system, prompt, data)
            if a.error is None:
                path.write_text(json.dumps({k: v for k, v in a.__dict__.items() if k != "cached"},
                                           ensure_ascii=False), encoding="utf-8")
        found, _ = parse_answer(a.text, {r["key"] for r in batch})
        return n, found, a

    issues: list[Issue] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for n, found, a in pool.map(lambda nb: run(*nb), enumerate(batches, 1)):
            stats.cost_usd += 0 if a.cached else a.cost_usd
            stats.input_tokens += a.input_tokens
            stats.output_tokens += a.output_tokens
            stats.cached_batches += a.cached
            if a.error:
                stats.failed_batches += 1
                stats.errors.append(msg("model_error", number=n, error=a.error))
                log(msg("batch_error", number=n, total=len(batches), error=a.error))
                continue
            issues += to_issues(found, ctx, origin)
            log(msg("batch_done", number=n, total=len(batches), count=len(found))
                + (msg("cached") if a.cached else f", ${a.cost_usd:.3f}"))
    return issues, stats
