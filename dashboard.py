"""Render TCW as a self-contained HTML page."""

import base64
from collections import Counter
from datetime import date
from html import escape
import re
from pathlib import Path
from urllib.parse import quote

def favicon_link():
    """Embed favicon.png in each page so archives need no extra file."""
    path = Path(__file__).with_name("favicon.png")
    if not path.is_file():
        return ""
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f'<link rel="icon" type="image/png" href="data:image/png;base64,{data}">'


FAVICON_LINK = favicon_link()
PROJECT = "https://taucetiproject.org"
GH = "https://github.com/TauCetiProject"
REPO = "https://github.com/djalilchafai/tcw"
RECENT_DAYS = 14
RECENT_PREVIEW = 3
PROPOSALS = "https://github.com/TauCetiProject/TauCetiRoadmap/pulls"
STATUS = {
    "planned": ("Planned", "neutral"),
    "in_progress": ("In progress", "cyan"),
    "in_review": ("In review", "purple"),
    "blocked": ("Blocked", "coral"),
    "done": ("Done", "lime"),
    "closed": ("Closed", "neutral"),
}
PR_STATUS = {
    "draft": ("Draft", "neutral"),
    "open": ("Open", "cyan"),
    "merged": ("Merged", "lime"),
    "closed": ("Closed without merge", "coral"),
}
ROADMAP_PULLS = f"{GH}/TauCetiRoadmap/pull"


def link(url, label, css=""):
    attribute = f' class="{css}"' if css else ""
    return f'<a{attribute} href="{escape(url, quote=True)}">{escape(label)}</a>'


def dated(day):
    value = date.fromisoformat(day)
    return f'<time datetime="{value.isoformat()}">{value:%d %b %Y}</time>'


def metric(label, number, detail, color):
    return f"""<article class="metric {color}">
<span class="metric-label">{label}</span>
<strong>{number:,}</strong>
<span class="metric-detail">{detail}</span>
</article>"""


def theorem_chart(history):
    peak = max((value for _, value in history), default=0) or 1
    bars = []
    for day, value in history:
        label = f"{date.fromisoformat(day):%d %b %Y} · {value:,} theorems"
        height = value / peak * 100
        bars.append(f'<li tabindex="0" style="--height:{height:.2f}%" aria-label="{label}">'
                    f'<span class="column"></span><span class="tooltip" aria-hidden="true">{label}</span></li>')
    first, last = history[0][0], history[-1][0]
    return (f'<ul class="chart" aria-label="Daily theorem counts, zero baseline">{"".join(bars)}</ul>'
            f'<div class="chart-dates">{dated(first)}{dated(last)}</div>')


def project_overview(data):
    complete = data["completed_layers"]
    total = data["layers"]
    pending = data["unassessed_layers"]
    assessed = total - complete - pending
    width = max(total, 1)
    library_date = dated(data["library_date"])
    roadmap_date = dated(data["roadmap_date"])
    return f"""
<section aria-label="Project totals" class="metrics">
{metric("Theorems", data["theorems"], f"As of {library_date}", "cyan")}
{metric("Definitions", data["definitions"], f"As of {library_date}", "purple")}
{metric("Instances", data["instances"], f"As of {library_date}", "lime")}
{metric("Roadmaps", data["roadmaps"], f'{data["completed_roadmaps"]:,} archived as complete', "coral")}
</section>
<div class="panels">
<section id="library" class="panel">
  <div class="panel-top"><h2>Library growth</h2>{link(f"{PROJECT}/growth.html", "Upstream growth ↗")}</div>
  <p>Theorems on the last reported days</p>
  {theorem_chart(data["theorem_history"])}
</section>
<section id="roadmaps" class="panel">
  <div class="panel-top"><h2>Roadmap coverage</h2>{link(f"{PROJECT}/structure.html", "Roadmap board ↗")}</div>
  <p>Layer status as of {roadmap_date}</p>
  <div class="layers-total"><strong>{complete:,}</strong> / {total:,} layers reported done</div>
  <div class="coverage" aria-hidden="true">
    <i class="done-layer" style="flex:{complete / width:.8f}"></i>
    <i class="assessed-layer" style="flex:{assessed / width:.8f}"></i>
    <i class="pending-layer" style="flex:{pending / width:.8f}"></i>
  </div>
  <dl class="legend">
    <div><dt class="cyan">Reported done</dt><dd>{complete:,}</dd></div>
    <div><dt class="purple">Assessed, still open</dt><dd>{assessed:,}</dd></div>
    <div><dt class="neutral">Not yet assessed</dt><dd>{pending:,}</dd></div>
  </dl>
  <p class="methodology">{data["stale_assessments"]:,} assessments flagged stale by the source.
  Layers vary in scope. These counts describe the upstream reports.</p>
</section>
</div>"""


def upstream_url(path):
    return f"{GH}/TauCetiRoadmap/blob/main/{quote(path)}/README.md"


def layer_change(path, changes):
    if not path or changes is None:
        return ""
    slug = path.split("/", 1)[1]
    if slug not in changes:
        return '<span class="rm-change" title="Latest net change in reported done layers">No layer change yet</span>'
    day, units = changes[slug]
    return (f'<span class="rm-change" title="Latest net change in reported done layers">'
            f'{units:+,} layer{"s" if abs(units) != 1 else ""} · {dated(day)}</span>')


def formalization_note(entry):
    if "formalization" not in entry:
        return '<div class="formalization"></div>'
    counts = entry["formalization"]
    if not counts or not counts["layers"]:
        return '<div class="formalization muted">Not on the roadmap board yet</div>'
    total = counts["layers"]
    if counts["unassessed"] == total:
        return f'<div class="formalization muted">Not yet assessed · {total} layers</div>'
    percent = round(100 * counts["done"] / total)
    details = [f'{counts["done"]}/{total} done']
    details += [f'{counts[state]} {state}' for state in ("partial", "unassessed") if counts[state]]
    rest = total - counts["done"] - counts["partial"]
    bar = (f'<span class="layer-bar" aria-hidden="true"><i class="done" style="flex:{counts["done"]}"></i>'
           f'<i class="partial" style="flex:{counts["partial"]}"></i><i class="rest" style="flex:{rest}"></i></span>')
    label = escape(f'{percent}% of {total} layers reported done by Tau Ceti; {counts["partial"]} partial, not counted', quote=True)
    return (f'<div class="formalization" title="{label}"><strong>{percent}%</strong>{bar}'
            f'<span>{" · ".join(details)}</span></div>')


def category_link(entry):
    if not entry.get("category"):
        return ""
    code, topic = entry["category"]
    tip = escape(f"Main category: {code} · {topic}", quote=True)
    return (f'<a class="category" href="{PROJECT}/structure.html?area={quote(code)}" title="{tip}" '
            f'aria-label="{tip}">{escape(code)}</a>')


def inline(text):
    """Escape upstream text and show its `code` spans."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", escape(text))


LAYER_STATE = {"done": "lime", "partial": "purple", "untouched": "neutral", "unassessed": "muted"}


def details_panel(entry):
    detail = entry.get("detail")
    if not detail:
        return ""
    layers = "".join(f'<li class="{LAYER_STATE.get(state, "muted")}" title="{escape(state, quote=True)}">'
                     f'{inline(name)}</li>' for name, state in detail["layers"])
    parts = []
    if detail["glance"]:
        report = f' <span class="muted">· report {dated(detail["report"])}</span>' if detail["report"] else ""
        parts.append(f'<p>{inline(detail["glance"])}{report}</p>')
    if layers:
        parts.append(f'<ol class="layer-list">{layers}</ol>')
    if detail["frontier"]:
        parts.append('<p><strong>Next steps</strong> ' + " · ".join(inline(name) for name in detail["frontier"]) + "</p>")
    activity = detail["activity"]
    if activity and activity.get("total"):
        last = f' · last {dated(activity["last"][:10])}' if activity.get("last") else ""
        parts.append(f'<p><strong>Library PRs</strong> {activity["total"]:,} ({activity.get("open") or 0} open){last}</p>')
    summary = "Status, layers and next steps"
    return f'<details class="rm-details"><summary>{summary}</summary>{"".join(parts)}</details>'


def recent_row(item):
    url = f"{GH}/TauCetiRoadmap/blob/main/{quote(item['id'])}/README.md"
    title = capitalized(item["title"])
    if item["unassessed"] == item["layers"]:
        state = f'{item["layers"]} layers · not yet assessed'
    else:
        state = f'{round(100 * item["done"] / item["layers"])}% · {item["done"]}/{item["layers"]} done'
        if item["partial"]:
            state += f' · {item["partial"]} partial'
    return (f'<li><span class="recent-date">{dated(item["date"])}</span>'
            f'{link(url, title)}<span class="muted">{state}</span></li>')


# What an open pull request waits for (keys from tcw.WAITING_LABELS): sentence, short form.
WAITING = {
    "review": ("a review", "review"),
    "author": ("its author, after a review asked for changes", "author"),
    "approval": ("a human approval, the AI review having found no errors", "human approval"),
    "dependencies": ("the pull requests it depends on", "dependencies"),
    "scope": ("a maintainer's scope check", "scope check"),
    "hold": ("the end of a maintainer hold", "maintainer hold"),
    "draft": ("its author: it is a draft", "draft"),
    "unlabelled": ("the awaiting-review label, without which reviewers may not see it", "no label"),
}
VERDICTS = {"approve": "accepted", "changes needed": "need changes"}


def queue_text(queue):
    sentence, short = WAITING.get(queue["waiting"], (queue["waiting"], queue["waiting"]))
    others = queue["total"] - 1
    return (f'by its label it waits for {escape(short)}, like {others} other pull request{"" if others == 1 else "s"}, '
            f'{queue["older"]} of them older')


def verdict_groups(verdicts):
    groups = {}
    for item in verdicts:
        groups.setdefault(VERDICTS.get(item["verdict"], item["verdict"]), []).append(item["roadmap"])
    return groups


def ai_text(verdicts):
    if not verdicts:
        return "No AI review verdict found."
    parts = [f'{", ".join(escape(name) for name in names)} {verdict}' for verdict, names in verdict_groups(verdicts).items()]
    stale = "" if all(item["current"] for item in verdicts) else " The latest commit is not reviewed yet."
    return f'AI review: {"; ".join(parts)}.{stale}'


def actual_wait(queue, verdicts):
    """What the pull request really waits for: its label, corrected by the AI verdicts."""
    if queue["waiting"] != "review" or not verdicts:
        return WAITING.get(queue["waiting"], (queue["waiting"],))[0]
    if not all(item["current"] for item in verdicts):
        return "the AI review of its latest commit"
    needing = verdict_groups(verdicts).get("need changes")
    if needing:
        return f'its author: the AI review asks for changes to {", ".join(escape(name) for name in needing)}'
    return "a human review, the AI review having accepted every roadmap it changes"


def waiting_panel(entry):
    lines = []
    for submission in entry["submissions"]:
        queue = submission.get("queue")
        if not queue:
            continue
        number = submission["number"]
        verdicts = submission.get("ai", [])
        text = queue_text(queue)
        lines.append(f'<p><a href="{ROADMAP_PULLS}/{number}">#{number}</a> waits for {actual_wait(queue, verdicts)}. '
                     f'{ai_text(verdicts)} {text[:1].upper()}{text[1:]}.</p>')
    return f'<div class="rm-waiting">{"".join(lines)}</div>' if lines else ""


def proposal_row(item):
    queue = item.get("queue")
    waiting, tip = "", ""
    if queue:
        sentence, short = WAITING.get(queue["waiting"], (queue["waiting"],) * 2)
        waiting = f' · {escape(short)} · {queue["older"]} older'
        tip = escape(f'Waits for {sentence}: {queue_text(queue)}', quote=True)
    return (f'<li><span class="recent-date">{dated(item["date"])}</span>'
            f'{link(item["url"], item["title"])}<span class="muted" title="{tip}">#{item["number"]}{waiting}</span></li>')


def capitalized(text):
    return text[:1].upper() + text[1:]


def recent_section(recent):
    if not recent or not recent["categories"]:
        return ""
    proposals = recent.get("proposals")
    groups = []
    for code in recent["categories"]:
        merged = [item for item in recent["merged"] if item["arxiv"] == code]
        proposed = [item for item in proposals or () if code in item["topics"]]
        board = link(f"{PROJECT}/structure.html?area={quote(code)}", code, "category")
        if not merged and not proposed:
            groups.append(f'<p class="recent-group">{board} <span class="muted">nothing new or waiting</span></p>')
            continue
        counts = [f"{len(merged)} merged"] + ([f"{len(proposed)} waiting"] if proposals is not None else [])
        newest = sorted(proposed + merged, key=lambda item: item["date"], reverse=True)[:RECENT_PREVIEW]
        latest = ", ".join(escape(capitalized(item["title"])) for item in newest)
        more = "…" if len(merged) + len(proposed) > RECENT_PREVIEW else ""
        lists = ""
        if proposed:
            lists += f'<h3>Waiting, open pull requests</h3><ul class="recent-list">{"".join(map(proposal_row, proposed))}</ul>'
        if merged:
            lists += f'<h3>Merged in the last {RECENT_DAYS} days</h3><ul class="recent-list">{"".join(map(recent_row, merged))}</ul>'
        groups.append(f'<details class="recent-group"><summary>{board} <strong>{" · ".join(counts)}</strong> '
                      f'<span class="muted">· latest: {latest}{more}</span></summary>{lists}</details>')
    pulls = link(PROPOSALS, "open pull requests ↗")
    if proposals is None:
        note = f"Proposals are unavailable now (GitHub limit?); see the {pulls}."
    else:
        note = f"{len(proposals)} roadmap{'' if len(proposals) == 1 else 's'} waiting in all areas; see also the {pulls}."
    return f"""<section id="recent" class="panel recent-section">
<div class="panel-top"><h2>New and waiting roadmaps in my categories</h2>
<div class="personal-totals"><span class="evidence">Merged in the last {RECENT_DAYS} days, or waiting in an open pull request</span></div></div>
{"".join(groups)}
<p class="muted">Merged roadmaps are dated by the commit adding their README; waiting ones by their pull request,
whose roadmap category comes from its metadata. For each waiting one: what its status label says it waits
for, and how many pull requests waiting for the same thing are older (there is no official order). {note}</p>
</section>"""


def personal_card(entry, changes, private=True):
    submissions = entry["submissions"]
    label, color = STATUS[entry["status"]] if entry["status"] else PR_STATUS[submissions[0]["state"]]
    due = ""
    if entry["due"]:
        overdue = label not in ("Done", "Merged", "Closed", "Closed without merge") and date.fromisoformat(entry["due"]) < date.today()
        due = f' <span class="pill {"coral" if overdue else "neutral"}">{"Overdue" if overdue else "Due"} {dated(entry["due"])}</span>'
    on_board = entry["upstream"] and (not submissions or submissions[0]["state"] == "merged")
    if on_board:
        title = link(upstream_url(entry["upstream"]), entry["title"])
    elif submissions:
        title = link(f'{ROADMAP_PULLS}/{submissions[0]["number"]}', entry["title"])
    else:
        title = escape(entry["title"])
    chips = []
    for submission in submissions:
        pr_label, pr_color = PR_STATUS[submission["state"]]
        number = submission["number"]
        tip = escape(f"#{number} {submission['title']} · {pr_label}", quote=True)
        chips.append(f'<a class="pill {pr_color}" href="{ROADMAP_PULLS}/{number}" title="{tip}" aria-label="{tip}">#{number}</a>')
    extras = ""
    if private:
        milestones = entry["milestones"]
        if milestones:
            done = sum(checked for _, checked in milestones)
            items = "".join(f'<li>{"✓" if checked else "○"} {escape(name)}</li>' for name, checked in milestones)
            extras += f'<div class="checklist"><p>{done} / {len(milestones)} milestones</p><ul>{items}</ul></div>'
        if entry["next"]:
            extras += f'<p><strong>Next</strong> {escape(entry["next"])}</p>'
        if entry["notes"]:
            extras += f'<p class="notes">{escape(entry["notes"])}</p>'
    extras = f'<div class="rm-extras">{extras}</div>' if extras else ""
    return f"""<article class="roadmap-row">
<div class="rm-title"><h3>{title}</h3>{category_link(entry)}<span class="pill {color}">{label}</span>{due}</div>
{formalization_note(entry)}
<div class="rm-prs">{"".join(chips)}</div>
{layer_change(entry["upstream"] if on_board else "", changes)}
{waiting_panel(entry)}{details_panel(entry)}{extras}</article>"""


def area_links(areas):
    return "".join(link(f"{PROJECT}/structure.html?area={quote(code)}", f"{label} roadmaps ↗") for code, label in areas)


def personal_section(entries, changes, private=True, areas=()):
    counts = Counter(entry["status"] for entry in entries if entry["status"])
    pr_counts = Counter(pr["state"] for entry in entries for pr in entry["submissions"])
    totals = " ".join(
        [f'<span class="pill {color}">{counts[key]} {label.lower()}</span>'
         for key, (label, color) in STATUS.items() if counts[key]]
        + [f'<span class="pill {color}">{pr_counts[key]} {label.lower()} PR{"s" if pr_counts[key] != 1 else ""}</span>'
           for key, (label, color) in PR_STATUS.items() if pr_counts[key]]
    )
    rows = "".join(personal_card(entry, changes, private) for entry in entries)
    evidence = ""
    if pr_counts:
        live_prs = all(entry.get("prs_live") for entry in entries if entry["submissions"])
        evidence = "PR states from GitHub" if live_prs else "PR states from your settings"
        evidence = f'<span class="evidence">{evidence}</span>'
    private_pill = '<span class="pill neutral">Private view</span>' if private else ""
    return f"""<section id="personal" class="personal-section panel">
<div class="panel-top"><h2>{"Personal roadmaps" if private else "My roadmaps"}</h2>
<div class="personal-totals">{private_pill}{totals}{evidence}{area_links(areas)}</div></div>
<div class="roadmap-list">{rows or '<p>No roadmaps configured.</p>'}</div>
<p class="formalization-legend">Formalization: share of the roadmap's layers that Tau Ceti reports
<span class="key done"></span>done. <span class="key partial"></span>Partial layers are shown but not counted.
Layers vary in size and assessments can lag the code.</p>
</section>"""


def render(data, entries, changes, live, private=True, areas=(), recent=None):
    """Show the roadmaps in entries first; a public page omits milestones, next actions and notes."""
    personal = "" if entries is None else personal_section(entries, changes, private, areas)
    personal_nav = "" if entries is None else '<a href="#personal">My roadmaps</a>'
    origin = "Published feeds" if live else "Bundled snapshot"
    library_tip = f'Library commit {data["library_commit"][:7]}'
    roadmap_tip = (f'Roadmap commit {data["roadmap_commit"][:7]}, '
                   f'assessed library {data["assessment_library_commit"][:7]}')
    counts_feed = (f'<a href="{PROJECT}/data/library-counts.json" title="{library_tip}">library counts</a>')
    roadmap_feed = (f'<a href="{PROJECT}/static/roadmap-completion.json" title="{roadmap_tip}">roadmap completion</a>')
    css = Path(__file__).with_name("style.css").read_text(encoding="utf-8")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
{FAVICON_LINK}
<title>Tau Ceti Watch{" · Personal" if entries is not None and private else ""}</title>
<style>{css}</style>
</head>
<body>
<header class="site-header">
  <div class="shell header-layout">
    <a class="brand" href="#top"><span class="brand-icon" aria-hidden="true">τ</span> Tau Ceti Watch</a>
    <nav aria-label="Dashboard"><a href="{PROJECT}/structure.html">Roadmaps</a>{personal_nav}</nav>
    <a class="project-link" href="{GH}/TauCeti" aria-label="Tau Ceti on GitHub">Tau Ceti ↗</a>
    <a class="project-link repo-link" href="{REPO}" aria-label="TCW on GitHub">GitHub</a>
  </div>
</header>
<main id="top" class="shell">
  <section class="hero">
    <div class="hero-copy">
      <p class="eyebrow"><span></span> Lean 4 · Mathlib</p>
      <h1>Tau Ceti <em>Watch</em></h1>
      <p class="intro">Follow the formal mathematics library and its human-curated roadmaps.</p>
      <p class="snapshot"><span>{origin}</span> <span>Library {dated(data["library_date"])}</span>
        <span>Roadmaps {dated(data["roadmap_date"])}</span></p>
    </div>
    <div class="hero-art" aria-hidden="true"><div class="orbit orbit-one"></div>
      <div class="orbit orbit-two"></div><div class="orbit orbit-three"></div>
      <span class="symbol">τ</span><i class="orb cyan-orb"></i><i class="orb pink-orb"></i><i class="orb lime-orb"></i>
    </div>
  </section>
{personal}
{recent_section(recent)}
{project_overview(data)}
</main>
<footer class="shell site-footer">
  Data from Tau Ceti: {counts_feed} · {roadmap_feed} · Independent dashboard
</footer>
</body>
</html>
"""
