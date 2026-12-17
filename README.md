# TCW · Tau Ceti Watch

TCW builds a static dashboard for [Tau Ceti](https://github.com/TauCetiProject/TauCeti),
a Lean 4 mathematics library downstream of Mathlib. The public page shows theorem,
definition and instance counts, recent theorem growth, and roadmap assessment totals.
The personal view adds locally tracked roadmaps, milestones, due dates and next actions.

Python 3.9 or later on a Unix-like system. Standard library only.

## Public dashboard

Open [docs/index.html](docs/index.html) in a browser to see the bundled snapshot.
Build from the current public feeds, or use the bundled snapshot offline.

```sh
python3 tcw.py public --output /path/to/website/index.html
python3 tcw.py public --offline
```

With no output path, TCW writes `docs/index.html`. The output is a self-contained
HTML file. A refresh error leaves the previous file available. Use a daily cron
job to run the first command with absolute paths if you want regular updates.

The [library counts](https://taucetiproject.org/data/library-counts.json) and
[roadmap completion](https://taucetiproject.org/static/roadmap-completion.json) feeds
each supply their own last full day and source commits. The dashboard identifies them
individually. Roadmap layer counts follow [Tau Ceti’s reporting methodology](https://taucetiproject.org/structure.html#how-to-read-this-board).
A layer reported done can differ in size from other layers, and assessments can lag
the code or roadmap.

## Personal roadmaps

Create your own settings from the fictional example. Edit the copy under your
configuration directory.

```sh
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/tcw"
install -d -m 0700 "$config_dir"
install -m 0600 settings.example.json "$config_dir/settings.json"
python3 tcw.py personal
```

Open the file path printed by the command. By default this is
`~/.local/state/tcw/personal.html`, or `$XDG_STATE_HOME/tcw/personal.html` if
set. The output directory is owner-only and the HTML is written with mode 0600.
Use `--config /absolute/path/settings.json` for another owner-only settings file
outside the checkout. The public command does not read settings.

Each entry in the `roadmaps` array needs a title and a status. Choose `planned`,
`in_progress`, `in_review`, `blocked`, or `done`. Optional fields are:

| Field | Meaning |
| --- | --- |
| `due` | Deadline in `YYYY-MM-DD`. Past deadlines are marked overdue unless the roadmap is done. |
| `milestones` | A list of objects with a `title` and a boolean `done`. |
| `next` | Next action. |
| `notes` | Personal notes. |
| `upstream` | Directory in TauCetiRoadmap, for example `TauCetiRoadmap/GaussianComparisonInequalities`. |

`python3 tcw.py personal --refresh` downloads the same project-wide public feeds
as the public command. For each linked roadmap it shows the latest dated net change
in reported completed layers, where available. Your titles, watchlist, notes and
milestones stay on your machine. The default personal command runs offline.

## Checks

```sh
python3 -m unittest discover -s tests
```

TCW is independent of the Tau Ceti project and is released under the [MIT licence](LICENSE).
