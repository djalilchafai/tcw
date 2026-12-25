> **Moved.** TCW now lives in [watch-sites](https://github.com/djalilchafai/watch-sites/tree/main/tcw), together with its sister sites, history included. This repository is archived and no longer updated.

# TCW · Tau Ceti Watch

TCW builds a static dashboard for [Tau Ceti](https://github.com/TauCetiProject/TauCeti),
a Lean 4 mathematics library downstream of Mathlib. It puts the roadmaps you
follow first, with their formalization percentage, main arXiv category, whether
they are core and how many other roadmaps need them, PRs, latest layer change and, on demand, Tau Ceti's status summary, layers, next steps
and library activity. Each open pull request of yours shows what it waits for: its
status label (review, author, human approval, dependencies, scope check,
maintainer hold), corrected by the latest AI review verdict for each roadmap it
changes, and how many older pull requests wait for the same thing. A section then
lists, in each of your categories, the roadmaps merged in the last 14 days and
the roadmaps waiting in open pull requests, whatever their age.

AIM, AMW and TCW, three sister watch sites, are presented in
[this blog post](https://djalil.chafai.net/blog/2026/12/20/aim-amw-tcw/).

![TCW dashboard built offline from the fictional example settings](docs/screenshot.png)

TCW requires Python 3.11 or later on a Unix-like system and uses only the
standard library. The list of new roadmaps also needs `git`: TCW dates each
roadmap by the commit adding its README, in a blobless clone of TauCetiRoadmap
kept in `~/.cache/tcw` (about 15 MB, updated on each run). The same clone
fetches the heads of all open pull requests: a proposal is one adding the README
of a roadmap not yet on `main`, and its category is the `topic` of its
`metadata.toml`. What a pull request waits for comes from its labels, as
described in TauCetiRoadmap's CONTRIBUTING.md; the queue has no official order,
so TCW only counts the older pull requests. TCW keeps the clone small by pruning
the objects of closed pull requests now and then. For each roadmap you follow, the clone
also tells whether it is core (`core = true` in its `metadata.toml`) and which roadmaps on `main` need
it: those whose `*Needs:*` lines or Dependencies blocks cite it by name with a section or a layer
(`Name §1.2`, `Name Layer 2`), as Tau Ceti's README asks; a mention in prose does not count. The
first run downloads the READMEs of all roadmaps (about 25 MB), later runs only those that changed.

TCW is independent of the Tau Ceti project and released under the
[MIT licence](LICENSE).

## Local settings

Your roadmaps stay in an owner-only private directory, outside the repository
and outside the published site. A typical web site layout is:

```text
site/
├── htdocs/tcw/          public page, served at /tcw/
│   └── archives/        one saved edition a day, and their list (index.html)
└── tcw-private/         owner-only (0700)
    ├── settings.json    your roadmaps (0600)
    ├── personal.html    private view with milestones, next actions and notes
    └── cron.log         log of the last runs (0600)
```

Each run also saves the public page as the edition of the day,
`archives/YYYY-MM-DD.html` (a later run the same day replaces it), and brings the
navigation of the older editions up to date. ▲ lists every edition, ◀ and ▶ lead
to the previous and next one, and the search box filters the roadmaps and pull
requests of the page, without any request.

[`settings.example.json`](settings.example.json) is a fictional example.

| Key | Meaning |
| --- | --- |
| `output_dir` | Public directory for `index.html`. A relative path is resolved from the settings file's directory, for example `../htdocs/tcw`. When the sister watch sites [AIM](https://github.com/djalilchafai/aim) or [AMW](https://github.com/djalilchafai/amw) are published next to it (`../aim/index.html`, `../amw/index.html`), the public page links to them. |
| `areas` | Optional map of arXiv codes to labels, for example `{"math.PR": "Probability"}`, linked to the filtered Tau Ceti roadmap board. |
| `roadmaps` | The roadmaps you follow, described below. |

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
Assessments can lag the code. Your categories are those of your roadmaps and
of `areas`.

## When a source fails

TCW reads two Tau Ceti feeds, a third one for the layers of each roadmap, GitHub
without authentication and the clone. Each part can fail alone, for example when
GitHub refuses a request over its anonymous rate limit: TCW then writes both
pages with what it has, names the missing part on the standard error output and
exits with status 1. A run where everything was read exits with status 0.

After each successful reading of the PR states, TCW saves them in
`~/.cache/tcw/pr-states.json`. When GitHub fails, and with `--offline`, the
pages show these last known states, or the state typed in the settings for a
PR never read, and say "Last known PR states, not refreshed". TCW never writes
to the settings file.

When a `git` command fails in the clone, TCW logs git's message and deletes the
clone: the next run clones again.

If the settings are invalid, or if one of the two main feeds cannot be read,
TCW writes nothing, keeps the existing pages and exits with status 1.

## Installation

```sh
git clone https://github.com/djalilchafai/tcw.git /absolute/path/to/tcw
install -d -m 0700 /absolute/path/to/site/tcw-private
install -m 0600 /absolute/path/to/tcw/settings.example.json /absolute/path/to/site/tcw-private/settings.json
/absolute/path/to/tcw/tcw-cron.sh /absolute/path/to/site/tcw-private --offline
```

`--offline`, the only option, builds both pages without network access: the
pages then show your roadmaps without the upstream data. Without it, TCW reads
the public Tau Ceti feeds and GitHub. The script runs
`tcw.py site --config PRIVATE_DIR/settings.json`.

## Daily publication with cron

[`tcw-cron.sh`](tcw-cron.sh) takes the private directory, reads its
`settings.json` and publishes to its `output_dir`. Add the line from
[`crontab.example`](crontab.example) with `crontab -e`:

```cron
31 6 * * * /absolute/path/to/tcw/tcw-cron.sh /absolute/path/to/site/tcw-private >> /absolute/path/to/site/tcw-private/cron.log 2>&1
```

If the web server is another machine, append your synchronization command to
the same line, for example `; unison PROFILE -batch`.

## Tests

```sh
python3 -m unittest discover -s tests
```

The tests use neither the network nor `~/.cache/tcw`.
