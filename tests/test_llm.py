import json
import sys
from pathlib import Path

from locqa.cli import main
from locqa.llm import parse_answer

FIX = Path(__file__).parent / "fixtures"

# Stands in for `claude -p --output-format json`: reads the batch from stdin, flags one key it
# knows and adds two lines the parser must drop.
FAKE_CLAUDE = r'''#!{python}
import json, sys
args = sys.argv[1:]
assert "-p" in args and "--output-format" in args and args[args.index("--tools") + 1] == ""
rows = [json.loads(l) for l in sys.stdin if l.strip()]
out = []
for r in rows:
    if r["key"] == "family_invite_text":
        out.append(json.dumps({{"key": r["key"], "issue_type": "machine_translation_suspect", "severity": "high",
                               "evidence": "проверка", "suggestion": "Отбасыға шақыру", "confidence": 0.8}}, ensure_ascii=False))
out.append('{{"key": "no_such_key", "issue_type": "orthography"}}')
out.append("не JSON")
with open({log!r}, "a") as f:
    f.write("call\n")
print(json.dumps({{"result": "\n".join(out), "total_cost_usd": 0.0125, "is_error": False,
                  "usage": {{"input_tokens": 1000, "cache_read_input_tokens": 500, "output_tokens": 200}}}}))
'''


def _fake(tmp_path: Path) -> tuple[Path, Path]:
    log = tmp_path / "calls.log"
    exe = tmp_path / "claude"
    exe.write_text(FAKE_CLAUDE.format(python=sys.executable, log=str(log)), encoding="utf-8")
    exe.chmod(0o755)
    return exe, log


def _check(tmp_path, exe, out_name):
    out = tmp_path / out_name
    code = main(["check", "--source", str(FIX / "intl_ru.arb"), "--target", str(FIX / "intl_kk.arb"),
                 "--out", str(out), "--no-html", "--llm", "claude", "--llm-exe", str(exe),
                 "--llm-batch", "10", "--llm-cache", str(tmp_path / "cache")])
    assert code == 0
    return json.loads(out.read_text(encoding="utf-8"))


def test_llm_findings_join_the_report_and_cost_is_reported(tmp_path):
    exe, log = _fake(tmp_path)
    report = _check(tmp_path, exe, "r1.json")
    llm = [f for f in report["findings"] if "LLM: claude/sonnet" in f["evidence"]]
    assert [(f["key"], f["suggestion"]) for f in llm] == [("family_invite_text", "Отбасыға шақыру")]
    calls = len(log.read_text().splitlines())
    assert report["llm"]["batches"] == calls > 1
    assert report["llm"]["cost_usd"] == round(0.0125 * calls, 4)
    assert report["llm"]["input_tokens"] == 1500 * calls


def test_second_run_comes_from_cache(tmp_path, monkeypatch, capsys):
    exe, log = _fake(tmp_path)
    first = _check(tmp_path, exe, "r1.json")
    calls = len(log.read_text().splitlines())
    capsys.readouterr()
    monkeypatch.setenv("LOCQA_LANG", "en")
    second = _check(tmp_path, exe, "r2.json")
    assert "(cached)" in capsys.readouterr().err
    assert len(log.read_text().splitlines()) == calls  # no new calls
    assert second["llm"]["cached_batches"] == second["llm"]["batches"] and second["llm"]["cost_usd"] == 0
    assert [f["key"] for f in second["findings"]] == [f["key"] for f in first["findings"]]


def test_parse_answer_keeps_only_valid_findings():
    text = '```\n{"key": "a", "issue_type": "orthography"}\n{"key": "b", "issue_type": "made_up"}\noops {\n```'
    found, bad = parse_answer(text, {"a", "b"})
    assert [d["key"] for d in found] == ["a"] and bad == 1


def test_ensemble_rewards_agreement(tmp_path):
    from locqa.ensemble import vote
    from locqa.model import Issue
    ext, cl = "внешняя проверка", "LLM: claude/sonnet"
    a = Issue("k1", "machine_translation_suspect", "high", "ru", "kk", "смысл", confidence=0.7, origin=ext, passes={ext})
    b = Issue("k1", "machine_translation_suspect", "high", "ru", "kk", "смысл", confidence=0.7, origin=cl, passes={cl})
    c = Issue("k2", "machine_translation_suspect", "high", "ru", "kk", "одна", confidence=0.7, origin=cl, passes={cl})
    d = Issue("k3", "orthography", "high", "ru", "kk", "правило", confidence=0.9, passes={cl})
    e = Issue("k1", "inconsistent_term", "medium", "ru", "kk", "другой тип", confidence=0.7, origin=cl, passes={cl})
    a.passes = b.passes = {ext, cl}  # merged: both passes named this type
    vote([a, b, c, d, e])
    assert a.confidence == b.confidence == 0.8
    assert e.confidence == 0.4 and "другим типом" in e.evidence
    assert c.confidence == 0.5 and "только один" in c.evidence
    assert d.confidence == 0.9  # rule findings keep their confidence


def test_partial_pass_counts_only_where_it_read():
    from locqa.ensemble import vote
    from locqa.model import Issue
    a, b, third = "внешняя проверка: a", "внешняя проверка: b", "внешняя проверка: третье мнение"
    agreed = Issue("k1", "machine_translation_suspect", "high", "ru", "kk", "x", confidence=0.6, origin=a, passes={a, third})
    lone = Issue("k2", "machine_translation_suspect", "high", "ru", "kk", "x", confidence=0.6, origin=a, passes={a})
    unseen = Issue("k3", "machine_translation_suspect", "high", "ru", "kk", "x", confidence=0.6, origin=b, passes={a, b})
    vote([agreed, lone, unseen], {third: {"k1", "k2"}})
    assert agreed.confidence == 0.7 and "отметили 2 из 3" in agreed.evidence
    assert lone.confidence == 0.4 and "из 3 независимых" in lone.evidence
    assert "отметили 2 из 2" in unseen.evidence  # the third opinion never saw k3


def test_extra_file_marks_clean_strings(tmp_path):
    full = tmp_path / "run1.result.jsonl"
    third = tmp_path / "third.result.jsonl"
    rows = [{"key": k, "issue_type": "machine_translation_suspect", "evidence": "x", "confidence": 0.7}
            for k in ("welcome_message", "gift_received")]
    full.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    third.write_text(json.dumps(rows[0]) + "\n" + json.dumps({"key": "gift_received", "ok": True}), encoding="utf-8")
    out = tmp_path / "r.json"
    main(["check", "--source", str(FIX / "intl_ru.arb"), "--target", str(FIX / "intl_kk.arb"),
          "--no-auto-refs", "--extra", str(full), "--extra", str(third), "--ensemble",
          "--min-confidence", "0", "--out", str(out), "--no-html"])
    found = {(f["key"], f["issue_type"]): f for f in json.loads(out.read_text())["findings"]}
    assert "отметили 2 из 2" in found[("welcome_message", "machine_translation_suspect")]["evidence"]
    assert "из 2 независимых проходов отметил только один" in found[("gift_received", "machine_translation_suspect")]["evidence"]


def test_two_votes_out_of_many_readers_do_not_lift():
    from locqa.ensemble import vote
    from locqa.model import Issue
    full = ["внешняя проверка: a", "внешняя проверка: b", "внешняя проверка: c", "внешняя проверка: d"]
    extra = ["внешняя проверка: e", "внешняя проверка: f", "внешняя проверка: g", "внешняя проверка: h"]
    two = Issue("k1", "machine_translation_suspect", "high", "ru", "kk", "x", confidence=0.6, origin=full[0], passes={full[0], extra[0]})
    three = Issue("k2", "machine_translation_suspect", "high", "ru", "kk", "x", confidence=0.6, origin=full[0], passes={full[0], *extra[:2]})
    other = Issue("k9", "orthography", "high", "ru", "kk", "x", confidence=0.6, origin=full[1], passes=set(full[1:]))
    vote([two, three, other], {p: {"k1", "k2"} for p in extra})
    assert two.confidence == 0.4 and "отметили 2 из 8 независимых проходов, остальные промолчали" in two.evidence
    assert three.confidence == 0.75 and "отметили 3 из 8" in three.evidence


def test_claude_api_with_own_key(monkeypatch):
    import sys
    import types

    from locqa.llm import AnthropicAPI
    seen = {}

    class Stream:
        def __init__(self, **kw):
            seen.update(kw)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def get_final_message(self):
            usage = types.SimpleNamespace(input_tokens=1000, cache_creation_input_tokens=0,
                                          cache_read_input_tokens=0, output_tokens=200)
            blocks = [types.SimpleNamespace(type="thinking", thinking=""),
                      types.SimpleNamespace(type="text", text='{"key": "a"}')]
            return types.SimpleNamespace(stop_reason="end_turn", usage=usage, content=blocks)

    class Client:
        def __init__(self, timeout=None):
            self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(stream=lambda **kw: Stream(**kw)))

    fake = types.SimpleNamespace(Anthropic=Client, APIStatusError=type("E1", (Exception,), {}),
                                 APIConnectionError=type("E2", (Exception,), {}))
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    p = AnthropicAPI()
    assert p.available()
    a = p.ask("system", "prompt", "data")
    assert a.text == '{"key": "a"}' and a.error is None
    assert a.cost_usd == (1000 * 4 + 200 * 20) / 1_000_000
    assert seen["model"] == "claude-opus-5-5" and seen["system"] == "system"
    assert seen["messages"][0]["content"] == "prompt\n\ndata"
