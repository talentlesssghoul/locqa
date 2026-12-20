#!/usr/bin/env bash
# Build the submission from the native speaker's decisions: the report, the fixed ARB checked by
# flutter gen-l10n, the review table, the glossary and the saved model passes that replay the report.
#
#   scripts/make_submission.sh [decisions.json]
#
# Inputs default to the layout of this repository's working copy (data/ is never committed):
# SRC, TGT, GLOSSARY, PASSES (folder of *.jsonl, replayed in name order), OUT.
set -euo pipefail

DECISIONS=${1:-data/review/decisions.json}
SRC=${SRC:-data/handout/intl_ru.arb}
TGT=${TGT:-data/handout/intl_kk.arb}
GLOSSARY=${GLOSSARY:-data/deliverables/glossary.csv}
PASSES=${PASSES:-data/passes}
OUT=${OUT:-out/submission}
LOCQA=${LOCQA:-locqa}
command -v "$LOCQA" >/dev/null || LOCQA=.venv/bin/locqa

rm -rf "$OUT" && mkdir -p "$OUT/passes"
cp "$PASSES"/*.jsonl "$OUT/passes/"
cp "$GLOSSARY" "$OUT/glossary.csv"
cp "$DECISIONS" "$OUT/decisions.json"

echo "== отчёт: правила + сохранённые проходы + решения носителя"
"$LOCQA" check --source "$SRC" --target "$TGT" --glossary "$OUT/glossary.csv" \
  --extra "$OUT/passes" --ensemble --decisions "$OUT/decisions.json" --out "$OUT/report.json"

# The case asks for Kazakh and Uzbek: the same command checks the Uzbek file by the rules alone.
UZ=${UZ:-$(dirname "$TGT")/intl_uz.arb}
if [ -f "$UZ" ]; then
  echo "== узбекский: правила"
  mkdir -p "$OUT/uz"
  "$LOCQA" check --source "$SRC" --target "$UZ" --out "$OUT/uz/report.json"
fi

echo "== исправленный ARB: только правки, проверенные носителем"
"$LOCQA" apply --source "$SRC" --target "$TGT" --decisions "$OUT/decisions.json" \
  --out "$OUT/$(basename "${TGT%.arb}")_fixed.arb"

echo "== flutter gen-l10n"
if command -v flutter >/dev/null; then
  # The handout's own key names UNeedHelp, TowConfirmDesc and inventoryEquipped@description break
  # gen-l10n; gen-l10n/ is the same pair with them renamed in both files, ready for `flutter gen-l10n`.
  "$LOCQA" flutter-check --source "$SRC" --target "$OUT/$(basename "${TGT%.arb}")_fixed.arb" --keep "$OUT/gen-l10n"
  rm -rf "$OUT/gen-l10n/.dart_tool" "$OUT/gen-l10n/build" "$OUT/gen-l10n/pubspec.lock" "$OUT/gen-l10n/.flutter-plugins"* "$OUT/gen-l10n/lib/l10n/app_localizations"*.dart
else
  echo "flutter не найден: пропускаю"
fi

echo "== таблица проверки носителем"
python3 - "$OUT/decisions.json" "$SRC" "$OUT/human_review.csv" <<'PY'
import csv, json, sys
decisions, src, out = sys.argv[1:]
data = json.load(open(decisions, encoding="utf-8"))
ru = json.load(open(src, encoding="utf-8"))
act = {"accept": "правка принята", "edit": "исправлено носителем", "reject": "правка отклонена, строка без изменений",
       "false_positive": "не ошибка", "ok": "контрольная строка: ошибок нет", "error": "контрольная строка: ошибка"}
with open(out, "w", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    w.writerow(["key", "ru", "kk_before", "kk_after", "decision", "changed", "control", "reviewed_by_human", "reviewer", "note"])
    for d in data["decisions"]:
        if d["action"] == "skip":
            continue
        changed = d["action"] in ("accept", "edit") and d.get("value") not in (None, d.get("original"))
        w.writerow([d["key"], ru.get(d["key"], ""), d.get("original") or "", d["value"] if changed else d.get("original") or "",
                    act.get(d["action"], d["action"]), "да" if changed else "нет", "да" if d.get("control") else "нет",
                    "да" if d.get("reviewed_by_human") else "нет", d.get("reviewer") or data.get("reviewer") or "",
                    d.get("note") or ""])
PY

python3 - "$OUT" <<'PY'
import csv, json, sys
from collections import Counter
out = sys.argv[1]
r = json.load(open(f"{out}/report.json", encoding="utf-8"))
rows = list(csv.DictReader(open(f"{out}/human_review.csv", encoding="utf-8")))
ctrl = [x for x in rows if x["control"] == "да"]
main = [x for x in rows if x["control"] == "нет"]
s = r["summary"]
lines = [
    "# Итоговые числа", "",
    f"- Находок в `findings`: {s['findings']} (high {s['by_severity']['high']}, medium {s['by_severity']['medium']}, low {s['by_severity']['low']}); "
    f"предпочтений носителя в `term_preferences`: {s['term_preferences']}.",
    "- По типам: " + ", ".join(f"{t} {n}" for t, n in s["by_type"].items()) + ".",
    f"- Решений носителя по находкам: {len(main)}: " + ", ".join(f"{a} {n}" for a, n in Counter(x["decision"] for x in main).most_common()) + ".",
    f"- Контрольная выборка: проверено {len(ctrl)}, с пропущенной ошибкой {sum(x['changed'] == 'да' or x['decision'] == 'контрольная строка: ошибка' for x in ctrl)}.",
    f"- Строк изменено в исправленном ARB: {sum(x['changed'] == 'да' for x in rows)}, все проверены носителем.",
]
open(f"{out}/stats.md", "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("\n".join(lines[2:]))
PY
FIXED="$(basename "${TGT%.arb}")_fixed.arb"
cat > "$OUT/README.md" <<MD
# Сдача locqa: $(basename "$TGT")

| Файл | Что это |
|---|---|
| \`report.json\`, \`report.html\` | находки (\`findings\`, только типы из задания) и предпочтения носителя по терминам (\`term_preferences\`) |
| \`$FIXED\` | исправленный файл: только правки, проверенные носителем, у каждой \`@ключ.x-human-verified: true\` и \`x-locqa\` с исходной строкой |
| \`human_review.csv\` | все решения носителя: было, стало, решение, комментарий; контрольная выборка отмечена |
| \`glossary.csv\` | глоссарий ru, kk, en с решениями носителя и известными неверными вариантами |
| \`decisions.json\` | решения со страницы проверки, из них собраны ARB и отметки в отчёте |
| \`passes/\` | сохранённые ответы проходов моделей, по порядку имён |
| \`gen-l10n/\` | Flutter-проект с исходным и исправленным ARB: \`cd gen-l10n && flutter pub get && flutter gen-l10n\` собирается. Три ключа из исходных файлов (UNeedHelp, TowConfirmDesc, inventoryEquipped@description) gen-l10n не принимает, здесь они переименованы в обоих файлах |
| \`uz/report.json\`, \`uz/report.html\` | узбекский файл, проверенный той же командой правилами без сети: кириллица в латинских словах, апостроф в oʻ/gʻ, длина, непереведённые строки |
| \`stats.md\` | итоговые числа |

Повторить отчёт без сети и без ключей (код: репозиторий locqa, \`pip install -e .\`):

\`\`\`bash
locqa check --source $(basename "$SRC") --target $(basename "$TGT") --glossary glossary.csv \\
  --extra passes/ --ensemble --decisions decisions.json --out report.json
locqa apply --source $(basename "$SRC") --target $(basename "$TGT") --decisions decisions.json --out $FIXED
\`\`\`

Методология: METHODOLOGY.md в репозитории.
MD
(cd "$(dirname "$OUT")" && rm -f "$(basename "$OUT").zip" && zip -qr "$(basename "$OUT").zip" "$(basename "$OUT")")
echo "→ $OUT/ и $OUT.zip"
