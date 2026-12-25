"""Render TCW as a self-contained HTML page."""

import base64
from collections import Counter
from datetime import date, datetime, timedelta
from html import escape
import re
from pathlib import Path
from urllib.parse import quote

def favicon():
    """favicon.png embedded in each page, so that archives need no extra file."""
    path = Path(__file__).with_name("favicon.png")
    if not path.is_file():
        return ""
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


FAVICON = favicon()
FAVICON_LINK = f'<link rel="icon" type="image/png" href="{FAVICON}">' if FAVICON else ""
# The same picture before the name of the site, as in AIM, AMW and TCW.
BRAND_ICON = f'<img class="brand-icon" src="{FAVICON}" alt="" width="24" height="24">' if FAVICON else ""
PROJECT = "https://taucetiproject.org"
GH = "https://github.com/TauCetiProject"
REPO = "https://github.com/djalilchafai/tcw"
RECENT_DAYS = 14
RECENT_PREVIEW = 3
STALE_DAYS = 30
PROPOSALS = "https://github.com/TauCetiProject/TauCetiRoadmap/pulls"
# Sister watch sites, linked from the header when they are published next to
# this one (same parent directory); nothing is shown when none is found.
WATCH_SITES = (("aim", "AIM", "AI & Maths Watch"), ("amw", "AMW", "arXiv Math Watch"),
               ("tcw", "TCW", "Tau Ceti Watch"))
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
    return f'<time datetime="{value.isoformat()}">{value.day} {value:%b %Y}</time>'


def generation_line():
    """The last line of the footer, as in AIM and AMW: source code and generation time."""
    now = datetime.now().astimezone()
    return f'<a href="{REPO}">Source code on GitHub</a> · Generated on {now.day} {now:%b %Y · %H:%M %Z}'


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


def links_note(entry):
    """Whether the roadmap is core, and how many other roadmaps on main need it."""
    if "core" not in entry:
        return ""
    needed_by = entry["needed_by"]
    count = f"needed by {len(needed_by)} roadmap{'s' if len(needed_by) != 1 else ''}"
    tip = ("Core area" if entry["core"] else "Not in a core area") + " · " + (
        "needed by " + ", ".join(needed_by) if needed_by else "no other roadmap cites it in its needs")
    tip = escape(tip, quote=True)
    return (f'<span class="rm-links" title="{tip}" aria-label="{tip}">'
            f'{"core" if entry["core"] else "not core"} · {count}</span>')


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
        parts.append(f'<p><strong>Library PRs</strong> {activity["total"]:,} ({escape(str(activity.get("open") or 0))} open){last}</p>')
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


# What an open pull request waits for (the keys of tcw.waiting_for): sentence, short form.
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
    """Plain text, for tooltips."""
    short = WAITING[queue["waiting"]][1]
    others = queue["total"] - 1
    return (f'by its label it waits for {short}, like {others} other pull request{"" if others == 1 else "s"}, '
            f'{queue["older"]} of them older')


def verdict_groups(verdicts):
    groups = {}
    for item in verdicts:
        groups.setdefault(VERDICTS.get(item["verdict"], item["verdict"]), []).append(item["roadmap"])
    return groups


def ai_text(verdicts):
    """Plain text, for tooltips."""
    if not verdicts:
        return "No AI review verdict found."
    parts = [f'{", ".join(names)} {verdict}' for verdict, names in verdict_groups(verdicts).items()]
    stale = "" if all(item["current"] for item in verdicts) else " The latest commit is not reviewed yet."
    return f'AI review: {"; ".join(parts)}.{stale}'


def actual_wait(queue, verdicts):
    """What the pull request really waits for: its label, corrected by the AI verdicts."""
    if queue["waiting"] != "review" or not verdicts:
        return WAITING[queue["waiting"]][0]
    if not all(item["current"] for item in verdicts):
        return "the AI review of its latest commit"
    needing = verdict_groups(verdicts).get("need changes")
    if needing:
        return f'its author: the AI review asks for changes to {", ".join(escape(name) for name in needing)}'
    return "a human review, the AI review having accepted every roadmap it changes"


def ai_short(verdicts):
    if not verdicts:
        return "no AI verdict"
    accepted = sum(item["verdict"] == "approve" for item in verdicts)
    return f"AI: {accepted} of {len(verdicts)} roadmap{'' if len(verdicts) == 1 else 's'} accepted"


def waiting_panel(entry):
    """One short line per open pull request; the details are in its tooltip."""
    lines = []
    for submission in entry["submissions"]:
        queue = submission.get("queue")
        if not queue:
            continue
        number = submission["number"]
        verdicts = submission["ai"]
        short = WAITING[queue["waiting"]][1]
        tip = escape(f'{ai_text(verdicts)} {capitalized(queue_text(queue))}.', quote=True)
        lines.append(f'<p title="{tip}"><a href="{ROADMAP_PULLS}/{number}">#{number}</a> waits for '
                     f'{actual_wait(queue, verdicts)} · {ai_short(verdicts)} · {queue["older"]} older waiting for {short}</p>')
    return f'<div class="rm-waiting">{"".join(lines)}</div>' if lines else ""


def proposal_row(item):
    queue = item.get("queue")
    waiting, tip = "", ""
    if queue:
        sentence, short = WAITING[queue["waiting"]]
        waiting = f' · {short} · {queue["older"]} older'
        tip = escape(f'Waits for {sentence}: {queue_text(queue)}', quote=True)
    return (f'<li><span class="recent-date">{dated(item["date"])}</span>'
            f'{link(item["url"], item["title"])}<span class="muted" title="{tip}">#{item["number"]}{waiting}</span></li>')


def capitalized(text):
    return text[:1].upper() + text[1:]


def recent_section(recent):
    if not recent or not recent["categories"]:
        return ""
    proposals = recent.get("proposals")
    stale_since = (date.today() - timedelta(days=STALE_DAYS)).isoformat()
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
            fresh = [item for item in proposed if item["date"] >= stale_since]
            stale = proposed[len(fresh):]
            lists += f'<h3>Waiting, open pull requests</h3><ul class="recent-list">{"".join(map(proposal_row, fresh))}</ul>'
            if stale:
                lists += (f'<details class="recent-stale"><summary>{len(stale)} opened more than {STALE_DAYS} days ago</summary>'
                          f'<ul class="recent-list">{"".join(map(proposal_row, stale))}</ul></details>')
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
<p class="muted">Merged: dated by the commit adding the README. Waiting: open pull requests, category from their
metadata, with what their label says they wait for and how many older ones wait for the same. {note}</p>
</section>"""


def personal_card(entry, changes, private):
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
<div class="rm-title"><h3>{title}</h3>{category_link(entry)}{links_note(entry)}<span class="pill {color}">{label}</span>{due}</div>
{formalization_note(entry)}
<div class="rm-prs">{"".join(chips)}</div>
{layer_change(entry["upstream"] if on_board else "", changes)}
{waiting_panel(entry)}{details_panel(entry)}{extras}</article>"""


def area_links(areas):
    return "".join(link(f"{PROJECT}/structure.html?area={quote(code)}", f"{label} roadmaps ↗") for code, label in areas)


def personal_section(entries, changes, private, areas):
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
        evidence = "PR states from GitHub" if live_prs else "Last known PR states, not refreshed"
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


def watch_sites(output_dir, prefix="../"):
    """Links to the sister sites found next to output_dir; prefix leads from a page to its parent."""
    found = {name for name, _, _ in WATCH_SITES
             if name != "tcw" and (output_dir.parent / name / "index.html").is_file()}
    if not found:
        return ""
    links = [(f'<span aria-current="page" title="{escape(title)}">{label}</span>' if name == "tcw"
              else f'<a href="{prefix}{name}/" title="{escape(title)}">{label}</a>')
             for name, label, title in WATCH_SITES if name == "tcw" or name in found]
    return '<div class="watch-sites">' + "".join(links) + "</div>"


SEARCH_SCRIPT = """(() => {
  const box = document.querySelector('.site-search');
  const fold = text => text.normalize('NFD').replace(/\\p{M}/gu, '').toLowerCase();
  box.hidden = false;
  box.querySelector('input').addEventListener('input', event => {
    const terms = fold(event.target.value).split(/\\s+/).filter(Boolean);
    for (const item of document.querySelectorAll('main article.roadmap-row, main .recent-list > li, main .archive-list > li'))
      item.hidden = !terms.every(term => fold(item.textContent).includes(term));
    for (const group of document.querySelectorAll('main details.recent-group'))
      if (terms.length) group.open = Boolean(group.querySelector('.recent-list > li:not([hidden])'));
  });
})();"""


def site_tools(up, previous=None, following=None, prefix=""):
    """Search, then all editions (up: its link; None on the listing itself, with greyed
    arrows that keep every button in place; False: no archives), previous and next
    edition. The same in AIM and AMW."""
    links = []
    if up is None:
        links.append('<span class="nav-arrow" aria-current="page" title="All editions">▲</span>')
    elif up:
        links.append(f'<a class="nav-arrow" href="{up}" aria-label="All editions" title="All editions">▲</a>')
    for neighbor, label, triangle, relation in ((previous, "Previous edition", "◀", "prev"),
                                                (following, "Next edition", "▶", "next")):
        if links and neighbor:
            links.append(f'<a class="nav-arrow" href="{prefix}{neighbor}.html" rel="{relation}" '
                         f'aria-label="{label}" title="{label}">{triangle}</a>')
        elif links:
            links.append(f'<span class="nav-arrow" aria-disabled="true" '
                         f'aria-label="{label} unavailable" title="{label} unavailable">{triangle}</span>')
    pager = ('<span class="edition-pager" role="group" aria-label="Browse editions">' + "".join(links)
             + "</span>") if links else ""
    return ('<div class="site-tools"><div class="site-search" hidden><input type="search" '
            'aria-label="Find in this page" placeholder="Roadmap, area or pull request…"></div>'
            f'{pager}</div><script>{SEARCH_SCRIPT}</script>')


NAVIGATION = re.compile(r"<!-- navigation -->.*?<!-- /navigation -->", re.S)


def navigation(tools, sites):
    """The part of the header that every run rebuilds in the archives: tools and sister sites."""
    return f"<!-- navigation -->{tools}\n    {sites}<!-- /navigation -->"


def restyle(page):
    """A saved page with the current style and site name (its icon included)."""
    css = Path(__file__).with_name("style.css").read_text(encoding="utf-8")
    page = re.sub(r"<style>.*?</style>", lambda _: f"<style>{css}</style>", page, count=1, flags=re.S)
    return re.sub(r'(<a class="brand" href="[^"]*">).*?(</a>)',
                  lambda match: match[1] + BRAND_ICON + "Tau Ceti Watch" + match[2], page, count=1, flags=re.S)


def refresh(page, tools, sites):
    """An archived page with the current style, site name, tools and sister sites."""
    return NAVIGATION.sub(lambda _: navigation(tools, sites), restyle(page), count=1)


def listing(days, tools, sites):
    """archives/index.html: every saved edition, latest first."""
    css = Path(__file__).with_name("style.css").read_text(encoding="utf-8")
    items = "".join(f'<li><a href="{day}.html">{dated(day)}</a></li>' for day in days)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
{FAVICON_LINK}
<title>Tau Ceti Watch · Archives</title>
<style>{css}</style>
</head>
<body>
<header class="site-header">
  <div class="shell header-layout">
    <a class="brand" href="../">{BRAND_ICON}Tau Ceti Watch</a>
    {navigation(tools, sites)}
  </div>
</header>
<main id="top" class="shell">
  <section class="panel archive-section"><div class="panel-top"><h2>All editions</h2></div>
    <ul class="archive-list">{items}</ul>
  </section>
</main>
<footer class="shell site-footer">
  Independent dashboard: each edition is the public page as published that day.<br>
  {generation_line()}
</footer>
</body>
</html>
"""


def render(data, entries, changes, live, private, areas, recent, sites="", tools="", home="#top"):
    """Show the roadmaps in entries first; a public page omits milestones, next actions and notes."""
    origin = "Tau Ceti's published feeds" if live else "a bundled snapshot of Tau Ceti's feeds"
    stamp = date.today().isoformat()
    updated_tip = escape(f'Page built {date.today():%d %b %Y} from {origin}: library {data["library_date"]}, '
                         f'roadmaps {data["roadmap_date"]}', quote=True)
    library_tip = escape(f'Library commit {data["library_commit"][:7]}', quote=True)
    roadmap_tip = escape(f'Roadmap commit {data["roadmap_commit"][:7]}, '
                         f'assessed library {data["assessment_library_commit"][:7]}', quote=True)
    counts_feed = f'<a href="{PROJECT}/data/library-counts.json" title="{library_tip}">library counts</a>'
    roadmap_feed = f'<a href="{PROJECT}/static/roadmap-completion.json" title="{roadmap_tip}">roadmap completion</a>'
    css = Path(__file__).with_name("style.css").read_text(encoding="utf-8")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
{FAVICON_LINK}
<title>Tau Ceti Watch{" · Personal" if private else ""}</title>
<style>{css}</style>
</head>
<body>
<header class="site-header">
  <div class="shell header-layout">
    <a class="brand" href="{home}">{BRAND_ICON}Tau Ceti Watch</a>
    <span class="updated" title="{updated_tip}">{dated(stamp)}</span>
    {navigation(tools, sites)}
  </div>
</header>
<main id="top" class="shell">
  <section class="hero">
    <h1 class="sr-only">Tau Ceti Watch</h1>
    <p class="eyebrow"><span></span> Lean 4 · Mathlib</p>
    <p class="intro">Follow the <a href="{GH}/TauCeti">formal mathematics library</a> and its
      human-curated <a href="{PROJECT}/structure.html">roadmaps</a>.</p>
  </section>
{personal_section(entries, changes, private, areas)}
{recent_section(recent)}
</main>
<footer class="shell site-footer">
  Data from Tau Ceti: {counts_feed} · {roadmap_feed} · Independent dashboard<br>
  {generation_line()}
</footer>
</body>
</html>
"""
