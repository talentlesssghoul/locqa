"""Run the real locqa check three times. No network or writes to the example inputs."""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def check(target: Path, name: str, output: Path, expected: int, baseline: Path | None = None) -> dict:
    report = output / f"{name}.json"
    command = [
        sys.executable, "-m", "locqa", "check", "--lang", "en",
        "--source", str(HERE / "intl_en.arb"), "--target", str(target),
        "--no-auto-refs", "--out", str(report), "--summary-md", str(report.with_suffix(".md")),
        "--fail-on", "high",
    ]
    if baseline:
        command.extend(["--baseline", str(baseline)])
    result = subprocess.run(command, check=False)
    if result.returncode != expected:
        raise SystemExit(f"Expected exit {expected}, got {result.returncode}")
    return json.loads(report.read_text(encoding="utf-8"))


def main() -> None:
    output = Path("greeting-reports")
    try:
        output.mkdir()
    except FileExistsError:
        raise SystemExit(f"{output} already exists. Run the demo from a new directory.") from None
    target = HERE / "intl_de.arb"
    before = check(target, "before", output, 1)
    [finding] = before["findings"]
    if (finding["key"], finding["issue_type"], finding["suggestion"]) != (
        "reward", "placeholder_mismatch", "{name}, deine Belohnung!"
    ):
        raise SystemExit("The example no longer matches the expected finding")
    fixed = json.loads(target.read_text(encoding="utf-8"))
    known = check(target, "known", output, 0, baseline=output / "before.json")
    [accepted] = known["findings"]
    if accepted.get("status") != "known" or accepted["target"] != finding["target"]:
        raise SystemExit("The baseline should keep the original finding visible")
    # Only this known fixture has a pre-reviewed correction.
    fixed["reward"] = finding["suggestion"]
    candidate = output / target.name
    candidate.write_text(json.dumps(fixed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    after = check(candidate, "after", output, 0)
    if after["findings"]:
        raise SystemExit("There are still findings in the corrected fixture")
    print("First check   exit 1   1 finding   " + finding["target"])
    print("With baseline exit 0   1 finding   " + accepted["target"])
    print("After fix     exit 0   0 findings  " + fixed["reward"].replace("{name}", "Mira"))
    print("Reports")
    for name in ("before", "known", "after"):
        print((output / f"{name}.html").resolve().as_uri())


if __name__ == "__main__":
    main()
