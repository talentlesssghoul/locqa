"""Build a source/target ARB pair with the real `flutter gen-l10n` in a throwaway project.

Key names that gen-l10n rejects (`UNeedHelp`, `name@description`) are renamed the same way in both
files first and reported separately: they are a fact about the project, not about the translation.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .arb import Arb
from .i18n import msg

_VALID_NAME = re.compile(r"^[a-z][A-Za-z0-9_]*$")
_PUBSPEC = """name: locqa_l10n_check
publish_to: none
environment:
  sdk: ">=3.0.0 <4.0.0"
dependencies:
  flutter:
    sdk: flutter
  flutter_localizations:
    sdk: flutter
  intl: any
flutter:
  generate: true
"""


@dataclass
class FlutterCheck:
    ok: bool
    renamed_keys: dict[str, str] = field(default_factory=dict)
    output: str = ""


def _sanitize(arb: Arb, renamed: dict[str, str]) -> dict:
    out: dict = {}
    for key, value in arb.pairs:
        if key.startswith("@@"):
            if key == "@@locale":
                out[key] = value
            continue
        meta = key.startswith("@")
        base = key[1:] if meta else key
        if not _VALID_NAME.match(base):
            new = re.sub(r"[^A-Za-z0-9_]", "_", base)
            new = new[0].lower() + new[1:]
            renamed[base] = new
            base = new
        out[("@" if meta else "") + base] = value
    return out


def check(source: Arb, target: Arb, flutter: str = "flutter", keep: Path | None = None) -> FlutterCheck:
    """`keep`: build the project in this folder and leave it there, so anyone can rerun gen-l10n."""
    exe = shutil.which(flutter)
    if not exe:
        raise OSError(msg("missing_flutter"))
    renamed: dict[str, str] = {}
    if keep is not None:
        keep.mkdir(parents=True, exist_ok=True)
    with (contextlib.nullcontext(str(keep)) if keep is not None else tempfile.TemporaryDirectory(prefix="locqa-l10n-")) as tmp:
        root = Path(tmp)
        l10n = root / "lib" / "l10n"
        l10n.mkdir(parents=True, exist_ok=True)
        (root / "pubspec.yaml").write_text(_PUBSPEC, encoding="utf-8")
        tpl = f"intl_{source.lang}.arb"
        (root / "l10n.yaml").write_text(
            f"arb-dir: lib/l10n\ntemplate-arb-file: {tpl}\noutput-localization-file: app_localizations.dart\n",
            encoding="utf-8",
        )
        for arb in (source, target):
            data = _sanitize(arb, renamed)
            (l10n / f"intl_{arb.lang}.arb").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        subprocess.run([exe, "pub", "get", "--offline"], cwd=root, capture_output=True, text=True)
        run = subprocess.run([exe, "gen-l10n"], cwd=root, capture_output=True, text=True)
        output = "\n".join(
            line for line in (run.stdout + run.stderr).splitlines()
            if line.strip() and "l10n.yaml" not in line and "command line arguments" not in line
        )
        return FlutterCheck(run.returncode == 0, renamed, output)
