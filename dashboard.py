"""Render TCW as a self-contained HTML page."""

from collections import Counter
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import quote

PROJECT = "https://taucetiproject.org"
GH = "https://github.com/TauCetiProject"
STATUS = {
    "planned": ("Planned", "neutral"),
    "in_progress": ("In progress", "cyan"),
    "in_review": ("In review", "purple"),
    "blocked": ("Blocked", "coral"),
    "done": ("Done", "lime"),
}


def link(url, label):
    return f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'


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


def upstream_note(path, changes):
    if not path:
        return ""
    base = f"{GH}/TauCetiRoadmap/blob/main/{quote(path)}/README.md"
    label = link(base, "Upstream roadmap ↗")
    if changes is None:
        return f'<p class="upstream">{label}</p>'
    slug = path.split("/", 1)[1]
    if slug not in changes:
        evidence = "No recorded layer change in the public feed."
    else:
        day, units = changes[slug]
        evidence = f"Latest recorded layer change {units:+,} net · {dated(day)}."
    return f'<p class="upstream">{label} <span>{evidence}</span></p>'


def personal_card(entry, changes):
    label, color = STATUS[entry["status"]]
    due = ""
    if entry["due"]:
        overdue = entry["status"] != "done" and date.fromisoformat(entry["due"]) < date.today()
        due = f'<span class="{"coral" if overdue else "neutral"}">{"Overdue" if overdue else "Due"} {dated(entry["due"])}</span>'
    milestones = entry["milestones"]
    progress = ""
    if milestones:
        done = sum(checked for _, checked in milestones)
        items = "".join(f'<li>{"✓" if checked else "○"} {escape(name)}</li>' for name, checked in milestones)
        progress = (f'<div class="checklist"><progress aria-label="Milestones completed" value="{done}" '
                    f'max="{len(milestones)}"></progress><p>{done} / {len(milestones)} milestones</p>'
                    f'<ul>{items}</ul></div>')
    next_action = f'<p><strong>Next</strong> {escape(entry["next"])}</p>' if entry["next"] else ""
    notes = f'<p class="notes">{escape(entry["notes"])}</p>' if entry["notes"] else ""
    return f"""<article class="panel personal-card">
<div class="personal-meta"><span class="pill {color}">{label}</span>{due}</div>
<h3>{escape(entry["title"])}</h3>
{progress}{next_action}{notes}{upstream_note(entry["upstream"], changes)}
</article>"""


def personal_section(entries, changes):
    counts = Counter(entry["status"] for entry in entries)
    totals = " ".join(f'<span class="pill {color}">{counts[key]} {label.lower()}</span>'
                      for key, (label, color) in STATUS.items())
    cards = "".join(personal_card(entry, changes) for entry in entries)
    evidence = "" if changes is None else "<p>Public layer changes are reported separately from your milestone checklist.</p>"
    return f"""<section id="personal" class="personal-section">
<div class="panel-top"><h2>Personal roadmaps</h2><span class="pill neutral">Private view</span></div>
<div class="personal-totals">{totals}</div>
{evidence}
<div class="personal-grid">{cards or '<p>No roadmaps configured.</p>'}</div>
</section>"""


def render(data, entries, changes, live):
    personal = "" if entries is None else personal_section(entries, changes)
    personal_nav = "" if entries is None else '<a href="#personal">My roadmaps</a>'
    origin = "Published feeds" if live else "Bundled snapshot"
    counts_feed = link(f"{PROJECT}/data/library-counts.json", "Library counts JSON")
    roadmap_feed = link(f"{PROJECT}/static/roadmap-completion.json", "Roadmap completion JSON")
    library_commit = link(f'{GH}/TauCeti/commit/{data["library_commit"]}', data["library_commit"][:7])
    assessments_commit = link(f'{GH}/TauCeti/commit/{data["assessment_library_commit"]}', data["assessment_library_commit"][:7])
    roadmap_commit = link(f'{GH}/TauCetiRoadmap/commit/{data["roadmap_commit"]}', data["roadmap_commit"][:7])
    css = Path(__file__).with_name("style.css").read_text(encoding="utf-8")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Tau Ceti Watch{" · Personal" if entries is not None else ""}</title>
<style>{css}</style>
</head>
<body>
<header class="site-header">
  <div class="shell header-layout">
    <a class="brand" href="#top"><span class="brand-icon" aria-hidden="true">τ</span> Tau Ceti Watch</a>
    <nav aria-label="Dashboard"><a href="#library">Library</a><a href="#roadmaps">Roadmaps</a>{personal_nav}</nav>
    <a class="project-link" href="{GH}/TauCeti" aria-label="Tau Ceti on GitHub">Tau Ceti on GitHub ↗</a>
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
{project_overview(data)}
</main>
<footer class="shell site-footer">
  <div><strong>Sources</strong> {counts_feed} {roadmap_feed} {link(f"{PROJECT}/health.html", "Project health ↗")}</div>
  <div>Library {library_commit} · Roadmaps {roadmap_commit} · Assessed library {assessments_commit}</div>
  <div>Independent dashboard</div>
</footer>
</body>
</html>
"""
