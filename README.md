# TCW · Tau Ceti Watch

TCW builds a static dashboard for [Tau Ceti](https://github.com/TauCetiProject/TauCeti),
a Lean 4 mathematics library downstream of Mathlib. It puts the roadmaps you
follow first, with their formalization percentage, main arXiv category, PRs and
latest layer change, then the library's theorem, definition and instance counts,
recent growth and roadmap coverage.

![TCW dashboard built offline from the fictional example settings](docs/screenshot.png)

TCW requires Python 3.9 or later on a Unix-like system. It uses only the
standard library. It is independent of the Tau Ceti project and released under
the [MIT licence](LICENSE). The tab icon `favicon.png` adapts the Tau Ceti
icon, which belongs to the Tau Ceti project and is not covered by the MIT licence.

## Local settings

Your roadmaps stay in an owner-only private directory, outside the repository
and outside the published site. A typical web site layout is:

```text
site/
├── htdocs/tcw/          public page, served at /tcw/
└── tcw-private/         owner-only (0700)
    ├── settings.json    your roadmaps (0600)
    ├── personal.html    private view with milestones, next actions and notes
    └── cron.log         log of the last runs (0600)
```

[`settings.example.json`](settings.example.json) is a fictional example.

| Key | Meaning |
| --- | --- |
| `output_dir` | Public directory for `index.html`. A relative path is resolved from the settings file's directory, for example `../htdocs/tcw`. |
| `areas` | Optional map of arXiv codes to labels, for example `{"math.PR": "Probability"}`, linked to the filtered Tau Ceti roadmap board. |
| `roadmaps` | The roadmaps you follow, described below. |
| `publish_dir` | Optional copy of `index.html` to a web root on the same machine. |

Each roadmap needs a `title` and either a `status` (`planned`, `in_progress`,
`in_review`, `blocked`, `done` or `closed`) or a list of `submissions`.

| Field | Meaning |
| --- | --- |
| `upstream` | Directory in TauCetiRoadmap, for example `TauCetiRoadmap/GaussianComparisonInequalities`. It supplies the formalization percentage, category and layer changes. |
| `submissions` | TauCetiRoadmap PRs with a `number`, a `title` and a `state` (`draft`, `open`, `merged` or `closed`), the original submission first. Their states are refreshed from GitHub. |
| `due` | Deadline in `YYYY-MM-DD`. |
| `milestones`, `next`, `notes` | Private: a list of `{"title", "done"}`, the next action and notes. They appear only in `personal.html`. |

The public page shows titles, statuses, due dates, PRs and upstream data. The
formalization percentage is the share of the roadmap's layers that Tau Ceti
reports done, following its [reporting methodology](https://taucetiproject.org/structure.html#how-to-read-this-board).
Assessments can lag the code. If GitHub refuses a request, for example over its
anonymous rate limit, TCW keeps the PR states saved in the settings and says so.

## Installation

```sh
git clone https://github.com/djalilchafai/tcw.git /absolute/path/to/tcw
install -d -m 0700 /absolute/path/to/site/tcw-private
install -m 0600 /absolute/path/to/tcw/settings.example.json /absolute/path/to/site/tcw-private/settings.json
/absolute/path/to/tcw/tcw-cron.sh /absolute/path/to/site/tcw-private --offline
```

`--offline` builds both pages from the bundled snapshot without network access.
Without it, TCW reads the public Tau Ceti feeds and GitHub.

## Daily publication with cron

[`tcw-cron.sh`](tcw-cron.sh) takes the private directory, reads its
`settings.json` and publishes to its `output_dir`. Add the line from
[`crontab.example`](crontab.example) with `crontab -e`:

```cron
31 6 * * * /absolute/path/to/tcw/tcw-cron.sh /absolute/path/to/site/tcw-private >> /absolute/path/to/site/tcw-private/cron.log 2>&1
```

If the web server is another machine, append your synchronization command to
the same line, for example `; unison PROFILE -batch`.

## Without settings

`python3 tcw.py public [--offline] [--output FILE]` builds the project-wide
dashboard alone, by default in `docs/index.html`. `python3 tcw.py personal`
builds the private view from `~/.config/tcw/settings.json`.

## Tests

```sh
python3 -m unittest discover -s tests
```
