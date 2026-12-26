# Two green builds, one broken greeting

Mira wins a prize. The English string knows her name. The German one congratulates somebody called “name”.

```diff
- "reward": "name, deine Belohnung!"
+ "reward": "{name}, deine Belohnung!"
```

Those two braces change what the player reads. In a build log the difference can disappear, because two very different runs of the same check both exit successfully.

## Run the experiment

From the repository root on macOS or Linux, run this with Python 3.10 or later.

```sh
PYTHONPATH=src python3 examples/greeting/replay.py
```

On Windows, install the project with `python -m pip install .` and run `python examples/greeting/replay.py`.

The [script](replay.py) invokes the real CLI three times, checks each exit code and reads back the JSON. It writes a fresh `greeting-reports` directory and refuses to overwrite a previous run. It uses [three source messages](intl_en.arb) and [three translations](intl_de.arb). The counter and plural serve as controls. Both keep their arguments intact.

### 1. Find the broken string

Open `before.html` and search for `reward`. The English source has a placeholder named `name`. In the translation that same sequence of letters is ordinary text. A check for the substring `name` would pass. Comparing the parsed argument names exposes the omission.

![The report lists the missing placeholder and a candidate translation.](preview.png)

The issue is high severity and `--fail-on high` is set, so locqa exits with **1**.

### 2. Let an existing issue through

The second command adds `--baseline greeting-reports/before.json`. Nothing in the translation changes. The check exits with **0**. Open `known.json` and the broken string is still there, marked `"status": "known"`.

That distinction is useful when a team introduces a check into an existing translation project. A translator can ship an unrelated change while the old issue stays visible. In locqa a baseline matches the message key, reported issue type and exact target text. A change to the source alone will not invalidate that match. Revisit the baseline when source messages change.

### 3. Fix the greeting

The script checks the exact suggestion for this invented fixture, writes a corrected copy and runs the check again **without a baseline**. The exit code is still **0**. Now `after.json` contains an empty findings list. The last row of the demo substitutes Mira into the corrected template to illustrate the result. There is no Flutter runtime in this experiment.

| File | Exit | Findings | Player sees |
| --- | --- | --- | --- |
| `before.json` | 1 | 1 | name, deine Belohnung! |
| `known.json` | 0 | 1 known | name, deine Belohnung! |
| `after.json` | 0 | 0 | Mira, deine Belohnung! |

For a release check, record both the exit code and the remaining finding count. If the goal is to fix a specific string, look for its key in the report and verify the rendered result. A plausible suggestion still needs review.

[Back to locqa](../../README.md)
