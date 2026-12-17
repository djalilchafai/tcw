#!/usr/bin/env python3
"""Build a public Tau Ceti dashboard or a private roadmap watchlist."""

import argparse
from collections import Counter
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from urllib.error import URLError
from urllib.request import Request, urlopen

from dashboard import render

ROOT = Path(__file__).resolve().parent
PROJECT = "https://taucetiproject.org"
LIBRARY_FEED = f"{PROJECT}/data/library-counts.json"
ROADMAP_FEED = f"{PROJECT}/static/roadmap-completion.json"
PROGRESS_FEED = f"{PROJECT}/static/progress.json"
PROGRESS_SCHEMA = 3
ROADMAP_REPO = "https://github.com/TauCetiProject/TauCetiRoadmap.git"
RECENT_DAYS = 14
LAYER_STATES = ("done", "partial", "untouched", "unassessed")
STATUSES = ("planned", "in_progress", "in_review", "blocked", "done", "closed")
PR_STATES = ("draft", "open", "merged", "closed")
PR_API = "https://api.github.com/repos/TauCetiProject/TauCetiRoadmap/pulls"
ISSUES_API = "https://api.github.com/repos/TauCetiProject/TauCetiRoadmap/issues"
REVIEW_BOT = "tauceti-roadmap-app[bot]"
# What an open pull request waits for, from its labels (CONTRIBUTING.md of TauCetiRoadmap);
# the first matching label wins.
WAITING_LABELS = (
    ("administrative-hold", "hold"),
    ("possibly-out-of-scope", "scope"),
    ("borderline-topic", "scope"),
    ("awaiting-dependencies", "dependencies"),
    ("awaiting-author", "author"),
    ("awaiting-human-approval", "approval"),
    ("ai-found-no-errors", "approval"),
    ("awaiting-review", "review"),
)
UPSTREAM_PATH = re.compile(r"(?:TauCetiRoadmap|Completed)/(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*[A-Za-z0-9_][A-Za-z0-9_.-]*")
ROADMAP_FIELDS = (
    "roadmaps", "completed_roadmaps", "layers", "completed_layers",
    "unassessed_layers", "stale_assessments",
)


def xdg_dir(variable, fallback):
    path = Path(os.environ.get(variable, ""))
    return path if path.is_absolute() else Path.home() / fallback


def get_json(url):
    request = Request(url, headers={"User-Agent": "TauCetiWatch/1.0", "Accept": "application/json"})
    with urlopen(request, timeout=20) as response:
        payload = response.read(16 * 1024 * 1024 + 1)
    if len(payload) > 16 * 1024 * 1024:
        raise ValueError(f"source response is too large: {url}")
    return json.loads(payload)


def public_data(library, completion):
    """Use each feed's own last complete day, even when their dates differ."""
    if completion["schema_version"] != 1:
        raise ValueError("unsupported Tau Ceti roadmap feed version")
    library_date = library["last_full_day"]
    index = library["dates"].index(library_date)
    fields = ("theorems", "definitions", "instances")
    for field in fields:
        if len(library[field]) != len(library["dates"]):
            raise ValueError(f"library source has misaligned {field} counts")
    roadmap_date = completion["last_full_day"]
    latest = next((row for row in completion["history"] if row["date"] == roadmap_date), None)
    if latest is None:
        raise ValueError("roadmap feed has no aggregate for its last full day")
    history = list(zip(library["dates"][:index + 1], library["theorems"][:index + 1]))
    return {
        "library_date": library_date,
        "library_commit": library["commit"],
        **{field: library[field][index] for field in fields},
        "theorem_history": history[-14:],
        "roadmap_date": roadmap_date,
        "roadmap_commit": completion["roadmap_commit"],
        "assessment_library_commit": completion["library_commit"],
        **{field: latest[field] for field in ROADMAP_FIELDS},
    }


def text_field(record, key, required=False):
    value = record.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"'{key}' must be {'nonempty ' if required else ''}text")
    return value.strip()


def parse_submissions(record):
    submissions = record.get("submissions", [])
    if not isinstance(submissions, list):
        raise ValueError("'submissions' must be an array")
    result = []
    for submission in submissions:
        if not isinstance(submission, dict):
            raise ValueError("a submission must be an object")
        number = submission.get("number")
        state = submission.get("state")
        if type(number) is not int or number < 1 or state not in PR_STATES:
            raise ValueError("a submission needs a positive PR number and a draft, open, merged or closed state")
        result.append({"number": number, "state": state,
                       "title": text_field(submission, "title", required=True)})
    return result


def read_settings(path):
    if path == ROOT or ROOT in path.parents:
        raise ValueError("the personal config must be outside the TCW checkout")
    if not path.is_file():
        raise ValueError(f"personal config file not found: {path}")
    if path.stat().st_mode & 0o077:
        raise ValueError(f"personal config must be owner-only (chmod 600): {path}")
    settings = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(settings, dict) or not isinstance(settings.get("roadmaps"), list):
        raise ValueError("personal config must contain a 'roadmaps' array")
    return settings


def load_settings(settings):
    result = []
    for index, record in enumerate(settings["roadmaps"], 1):
        try:
            if not isinstance(record, dict):
                raise ValueError("expected an object")
            submissions = parse_submissions(record)
            status = text_field(record, "status", required=not submissions)
            if status and status not in STATUSES:
                raise ValueError(f"'status' must be one of {', '.join(STATUSES)}")
            due = text_field(record, "due")
            if due and (not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", due)
                        or date.fromisoformat(due).isoformat() != due):
                raise ValueError("'due' must use YYYY-MM-DD")
            upstream = text_field(record, "upstream")
            if upstream and not UPSTREAM_PATH.fullmatch(upstream):
                raise ValueError("'upstream' must be a path under TauCetiRoadmap/ or Completed/")
            milestones = record.get("milestones", [])
            if not isinstance(milestones, list):
                raise ValueError("'milestones' must be an array")
            parsed = []
            for item in milestones:
                if not isinstance(item, dict) or type(item.get("done")) is not bool:
                    raise ValueError("a milestone needs a title and a boolean 'done'")
                parsed.append((text_field(item, "title", required=True), item["done"]))
            result.append({
                "title": text_field(record, "title", required=True),
                "status": status, "due": due, "upstream": upstream,
                "milestones": parsed, "next": text_field(record, "next"),
                "notes": text_field(record, "notes"),
                "submissions": submissions,
            })
        except ValueError as exc:
            raise ValueError(f"roadmaps[{index}]: {exc}") from exc
    return result


def load_areas(settings):
    """Read the optional {"math.PR": "Probability"} map of arXiv areas to link on the roadmap board."""
    areas = settings.get("areas", {})
    if not isinstance(areas, dict):
        raise ValueError("'areas' must map arXiv codes such as math.PR to labels")
    result = []
    for code, label in areas.items():
        if not re.fullmatch(r"[a-z-]+\.[A-Z]{2}", code) or not isinstance(label, str) or not label.strip():
            raise ValueError("'areas' must map arXiv codes such as math.PR to nonempty labels")
        result.append((code, label.strip()))
    return result


def refresh_submissions(entries):
    def read_pr(number):
        data = get_json(f"{PR_API}/{number}")
        if data["number"] != number or data["state"] not in ("open", "closed"):
            raise ValueError(f"GitHub returned an unexpected response for PR #{number}")
        state = "merged" if data["merged"] else data["state"]
        if state == "open" and data["draft"]:
            state = "draft"
        return {"number": number, "state": state, "title": data["title"]}

    numbers = sorted({item["number"] for entry in entries for item in entry["submissions"]})
    with ThreadPoolExecutor(max_workers=4) as pool:
        refreshed = dict(zip(numbers, pool.map(read_pr, numbers)))
    for entry in entries:
        entry["submissions"] = [refreshed[item["number"]] for item in entry["submissions"]]


def last_layer_changes(completion, entries):
    """Return each watched roadmap's latest dated changes in the public event feed."""
    watched = {roadmap_slug(entry["upstream"]) for entry in entries if entry["upstream"]}
    latest = {}
    for event in completion["completion_events"]:
        if event["basis"] != "layers" or event["date"] > completion["last_full_day"]:
            continue
        category, _, suffix = event["id"].partition("/")
        roadmap, _, _ = suffix.rpartition("/")
        if category not in ("TauCetiRoadmap", "Completed") or roadmap not in watched:
            continue
        day = event["date"]
        previous_day, units = latest.get(roadmap, ("", 0))
        if day > previous_day:
            latest[roadmap] = day, event["units"]
        elif day == previous_day:
            latest[roadmap] = day, units + event["units"]
    return latest


def roadmap_slug(path):
    return path.removeprefix("TauCetiRoadmap/").removeprefix("Completed/")


def formalization(progress, entries):
    """Set each watched roadmap's layer states from the public progress feed."""
    if progress.get("schema_version") != PROGRESS_SCHEMA:
        raise ValueError(f"unsupported Tau Ceti progress feed version {progress.get('schema_version')!r}")
    rows, categories, details = {}, {}, {}
    for row in progress["rows"]:
        category, _, slug = row["id"].partition("/")
        if category in ("TauCetiRoadmap", "Completed"):
            states = row["states"]
            if any(state not in LAYER_STATES for state in states):
                raise ValueError(f"unexpected layer state in {row['id']}")
            rows[slug] = {state: states.count(state) for state in LAYER_STATES} | {"layers": len(states)}
            if row.get("arxiv"):
                categories[slug] = (row["arxiv"], row.get("topic") or row["arxiv"])
            details[slug] = roadmap_details(row)
    for entry in entries:
        slug = roadmap_slug(entry["upstream"]) if entry["upstream"] else None
        entry["formalization"] = rows.get(slug)
        entry["category"] = categories.get(slug)
        entry["detail"] = details.get(slug)


def roadmap_details(row):
    """Status summary, layers, next steps and library activity of one roadmap."""
    status = row.get("status") or {}
    activity = row.get("activity") or {}
    names = row.get("layers") or row.get("layer_ids") or [f"Layer {n}" for n in range(1, len(row["states"]) + 1)]
    return {
        "glance": status.get("glance") or "",
        "report": (status.get("ts") or "")[:10],
        "frontier": [item["name"] for item in status.get("frontier") or [] if item.get("name")],
        "layers": list(zip(names, row["states"])),
        "activity": {key: activity.get(key) for key in ("total", "open", "last")} if activity else None,
    }


def cache_dir():
    return xdg_dir("XDG_CACHE_HOME", ".cache") / "tcw"


def git(*args, stdin=None, check=True):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(["git", *args], check=check, capture_output=True, text=True, timeout=300,
                          env=env, input=stdin).stdout


def roadmap_first_dates(cache):
    """Date each roadmap by the commit adding its README, from a blobless clone of TauCetiRoadmap."""
    if not (cache / "HEAD").is_file():
        cache.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        git("clone", "-q", "--bare", "--filter=blob:none", "--single-branch", ROADMAP_REPO, str(cache))
    else:
        git("-C", str(cache), "fetch", "-q", "--filter=blob:none", "origin", "+refs/heads/main:refs/heads/main")
    log = git("-C", str(cache), "log", "--diff-filter=A", "--format=C %as", "--name-only", "main", "--",
              "TauCetiRoadmap/*/README.md", "Completed/*/README.md")
    first, day = {}, ""
    for line in log.splitlines():
        if line.startswith("C "):
            day = line[2:]
        elif line.strip():
            slug = line.split("/")[1]
            first[slug] = min(day, first.get(slug, day))
    return first


def recent_roadmaps(progress, first, categories, exclude, today, days=RECENT_DAYS):
    """Top-level roadmaps of these categories whose README appeared in the last days."""
    cutoff = (today - timedelta(days=days)).isoformat()
    result = []
    for row in progress["rows"]:
        kind, _, slug = row["id"].partition("/")
        if (kind not in ("TauCetiRoadmap", "Completed") or row.get("parent")
                or row.get("arxiv") not in categories or slug in exclude):
            continue
        day = first.get(slug)
        if day and day >= cutoff:
            states = row["states"]
            result.append({"id": row["id"], "title": row.get("title") or slug, "arxiv": row["arxiv"],
                           "date": day, "layers": len(states), "done": states.count("done"),
                           "partial": states.count("partial"), "unassessed": states.count("unassessed")})
    return sorted(result, key=lambda item: (item["date"], item["title"]), reverse=True)


def open_pull_requests(pages=10):
    """Every open TauCetiRoadmap pull request, oldest first."""
    found = []
    for page in range(1, pages + 1):
        batch = get_json(f"{PR_API}?state=open&sort=created&direction=asc&per_page=100&page={page}")
        found += batch
        if len(batch) < 100:
            return found
    raise ValueError(f"more than {100 * pages} open pull requests")


def waiting_for(pr):
    if pr.get("draft"):
        return "draft"
    labels = {label["name"] for label in pr.get("labels", ())}
    return next((key for label, key in WAITING_LABELS if label in labels), "unlabelled")


def queue_positions(pulls):
    """What each open pull request waits for, and how many older ones wait for the same thing.

    The queue has no official order; this only counts the pull requests opened earlier."""
    groups = {}
    for pr in sorted(pulls, key=lambda pr: (pr["created_at"], pr["number"])):
        groups.setdefault(waiting_for(pr), []).append(pr["number"])
    return {number: {"waiting": key, "older": rank, "total": len(numbers)}
            for key, numbers in groups.items() for rank, number in enumerate(numbers)}


def ai_verdicts(number, head):
    """Latest AI review verdict per roadmap of a pull request, and whether it covers the current head."""
    comments = []
    for page in range(1, 21):
        batch = get_json(f"{ISSUES_API}/{number}/comments?per_page=100&page={page}")
        comments += batch
        if len(batch) < 100:
            break
    latest = {}
    for comment in comments:
        if comment["user"]["login"] != REVIEW_BOT:
            continue
        verdict = re.search(r"Verdict: ([A-Z][A-Z ]*[A-Z]) \(roadmap `([^`]+)`\)", comment["body"])
        reviewed = re.search(r"Reviewed head: ([0-9a-f]{7,40})", comment["body"])
        if verdict:
            latest[verdict[2]] = {"roadmap": verdict[2], "verdict": verdict[1].lower(),
                                  "current": bool(reviewed and head.startswith(reviewed[1]))}
    return sorted(latest.values(), key=lambda item: item["roadmap"])


def queue_details(entries, pulls):
    """Attach the wait, the queue rank and the AI verdicts to my open pull requests."""
    positions = queue_positions(pulls)
    heads = {pr["number"]: pr["head"]["sha"] for pr in pulls}
    for entry in entries:
        for submission in entry["submissions"]:
            number = submission["number"]
            if number in positions:
                submission["queue"] = positions[number]
                submission["ai"] = ai_verdicts(number, heads[number])


def roadmap_proposals(cache, pulls, known):
    """Open pull requests adding the README of a roadmap not yet on main, with their arXiv topics.

    Fetches the pull request heads into the blobless clone, finds the README files each one adds,
    then reads the topic in metadata.toml (only these small files are downloaded).
    """
    available = set()
    for line in git("-C", str(cache), "ls-remote", "origin", "refs/pull/*/head").splitlines():
        number = line.split("refs/pull/", 1)[1].split("/", 1)[0]
        if number.isdigit():
            available.add(int(number))
    numbers = [pr["number"] for pr in pulls if pr["number"] in available]
    for line in git("-C", str(cache), "for-each-ref", "--format=%(refname)", "refs/pull").splitlines():
        if int(line.rsplit("/", 1)[1]) not in numbers:
            git("-C", str(cache), "update-ref", "-d", line)
    if numbers:
        git("-C", str(cache), "fetch", "-q", "--no-tags", "--filter=blob:none", "origin",
            *[f"+refs/pull/{n}/head:refs/pull/{n}" for n in numbers])
    if len(list((cache / "objects" / "pack").glob("*.pack"))) > 20:
        # Each run adds a pack; drop the objects of closed pull requests now and then.
        git("-C", str(cache), "gc", "--quiet", "--prune=now")
    proposals, blobs = [], {}
    for pr in pulls:
        if pr["number"] not in numbers:
            continue
        ref = f"refs/pull/{pr['number']}"
        base = git("-C", str(cache), "merge-base", "main", ref, check=False).strip()
        if not base:
            continue
        added = git("-C", str(cache), "diff", "--name-only", "--diff-filter=A", base, ref, "--",
                    "TauCetiRoadmap/*/README.md").split()
        slugs = [path.split("/")[1] for path in added if path.count("/") == 2 and path.split("/")[1] not in known]
        if not slugs:
            continue
        metadata = {}
        for slug in slugs:
            entry = git("-C", str(cache), "ls-tree", ref, f"TauCetiRoadmap/{slug}/metadata.toml").split()
            if entry:
                metadata[slug] = entry[2]
                blobs[entry[2]] = None
        proposals.append({"number": pr["number"], "title": pr["title"].strip(), "date": pr["created_at"][:10],
                          "url": pr["html_url"], "slugs": slugs, "metadata": metadata})
    if blobs:
        git("-C", str(cache), "-c", "fetch.negotiationAlgorithm=noop", "fetch", "-q", "--no-tags",
            "--no-write-fetch-head", "--filter=blob:none", "origin", *blobs)
        output = git("-C", str(cache), "cat-file", "--batch", stdin="\n".join(blobs) + "\n")
        for oid, text in re.findall(r"^([0-9a-f]{40}) blob \d+\n(.*?)(?=^[0-9a-f]{40} blob |\Z)", output, re.S | re.M):
            topic = re.search(r'^topic\s*=\s*"([^"]+)"', text, re.M)
            blobs[oid] = topic[1] if topic else None
    for proposal in proposals:
        metadata = proposal.pop("metadata")
        proposal["topics"] = sorted({blobs[oid] for oid in metadata.values() if blobs.get(oid)})
    return sorted(proposals, key=lambda item: (item["date"], item["number"]), reverse=True)


def roadmap_news(entries, areas, progress, today):
    """My categories' new and waiting roadmaps, and the review queue of my pull requests.

    Each part fails alone: the page is built with what is available."""
    categories = {entry["category"][0] for entry in entries if entry.get("category")} | {code for code, _ in areas}
    mine = {roadmap_slug(entry["upstream"]) for entry in entries if entry["upstream"]}
    numbers = {pr["number"] for entry in entries for pr in entry.get("submissions", ())}
    recent = cache = first = None
    try:
        cache = cache_dir() / "TauCetiRoadmap.git"
        first = roadmap_first_dates(cache)
        # The category of most of my roadmaps first.
        weight = Counter(entry["category"][0] for entry in entries if entry.get("category"))
        recent = {"categories": sorted(categories, key=lambda code: (-weight[code], code)), "proposals": None,
                  "merged": recent_roadmaps(progress, first, categories, mine, today)}
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(f"tcw: recent roadmaps unavailable: {exc}", file=sys.stderr)
    pulls = None
    try:
        pulls = open_pull_requests()
        queue_details(entries, pulls)
    except (OSError, URLError, ValueError, KeyError, TypeError) as exc:
        print(f"tcw: review queue unavailable: {exc}", file=sys.stderr)
    if recent is not None and pulls is not None:
        try:
            # Every open proposal, whatever its age: a roadmap may wait for weeks.
            positions = queue_positions(pulls)
            others = [pr for pr in pulls if pr["number"] not in numbers]
            recent["proposals"] = [dict(item, queue=positions[item["number"]])
                                   for item in roadmap_proposals(cache, others, set(first))]
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            print(f"tcw: open proposals unavailable: {exc}", file=sys.stderr)
    return recent


def private_dir(directory):
    resolved = directory.resolve()
    if resolved == ROOT or ROOT in resolved.parents:
        raise ValueError("personal output must live outside the TCW checkout")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = directory.stat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ValueError(f"the personal output directory must be owner-only (chmod 700): {directory}")
    return resolved


def write_page(path, page, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(page)
            handle.close()
            temp.chmod(mode)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def read_public_data(live):
    if not live:
        return json.loads((ROOT / "snapshot.json").read_text(encoding="utf-8")), None
    with ThreadPoolExecutor(max_workers=2) as pool:
        library = pool.submit(get_json, LIBRARY_FEED)
        completion = pool.submit(get_json, ROADMAP_FEED)
        report = completion.result()
        return public_data(library.result(), report), report


def prepare_entries(entries, report, keep=None):
    """Refresh linked PRs once and return the latest layer changes when the feeds are live.

    When keep is a dict, the progress feed is stored in keep["progress"] for other sections."""
    if report is None:
        return None
    changes = last_layer_changes(report, entries)
    try:
        progress = get_json(PROGRESS_FEED)
        formalization(progress, entries)
        if keep is not None:
            keep["progress"] = progress
    except (OSError, URLError, ValueError, KeyError, TypeError) as exc:
        # The per-roadmap feed is internal to the Tau Ceti site: report a change, keep the rest.
        print(f"tcw: formalization data unavailable: {exc}", file=sys.stderr)
    try:
        refresh_submissions(entries)
    except (OSError, URLError, ValueError, KeyError, TypeError) as exc:
        # GitHub limits anonymous requests; keep the saved PR states and the rest of the live data.
        print(f"tcw: PR refresh failed, using saved states: {exc}", file=sys.stderr)
    else:
        for entry in entries:
            entry["prs_live"] = True
    return changes


def build_page(path, sources, entries=None, areas=()):
    snapshot, report = sources
    changes = None if entries is None else prepare_entries(entries, report)
    write_page(path, render(snapshot, entries, changes, report is not None, areas=areas),
               0o644 if entries is None else 0o600)
    print(path)


def write_dashboard(path, sources, entries, changes, private, areas=(), recent=None):
    snapshot, report = sources
    write_page(path, render(snapshot, entries, changes, report is not None, private, areas, recent),
               0o600 if private else 0o644)
    print(path)


def site_path(settings, private):
    path = Path(text_field(settings, "output_dir", required=True)).expanduser()
    if not path.is_absolute():
        path = private / path
    if path.is_symlink():
        raise ValueError("output_dir must not be a symbolic link")
    path = path.resolve()
    for protected in (private, ROOT):
        if path == protected or path in protected.parents or protected in path.parents:
            raise ValueError("output_dir must be separate from the private directory and checkout")
    return path / "index.html"


def site_job(config, settings, offline, seed):
    private = private_dir(config.parent)
    public = site_path(settings, private)
    personal = private / "personal.html"
    if personal == config:
        raise ValueError("the personal config cannot be the dashboard output file")
    update_public = not seed or not public.is_file()
    update_personal = not seed or not personal.is_file()
    if update_public or update_personal:
        sources = read_public_data(not (offline or seed))
    status = 0
    entries = changes = recent = None
    areas = []
    keep = {}
    if update_public or update_personal:
        try:
            areas = load_areas(settings)
            entries = load_settings(settings)
            changes = prepare_entries(entries, sources[1], keep)
        except (OSError, URLError, ValueError, KeyError, TypeError) as exc:
            # Keep the saved PR states if GitHub or the feeds fail.
            print(f"tcw roadmaps: {exc}", file=sys.stderr)
            changes = None
            status = 1
    if "progress" in keep and entries is not None:
        recent = roadmap_news(entries, areas, keep["progress"], date.today())
    if update_personal and entries is not None:
        try:
            write_dashboard(personal, sources, entries, changes, True, areas, recent)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"tcw personal: {exc}", file=sys.stderr)
            status = 1
    try:
        if update_public:
            write_dashboard(public, sources, entries, changes, False, areas, recent)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"tcw public: {exc}", file=sys.stderr)
        status = 1
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode")
    public = modes.add_parser("public", help="build the public dashboard")
    public.add_argument("--offline", action="store_true", help="use the bundled public snapshot")
    public.add_argument("--output", type=Path, default=ROOT / "docs" / "index.html")
    personal = modes.add_parser("personal", help="build the private roadmap dashboard")
    personal.add_argument("--config", type=Path,
                          default=xdg_dir("XDG_CONFIG_HOME", ".config") / "tcw" / "settings.json")
    personal.add_argument("--state-dir", type=Path,
                          default=xdg_dir("XDG_STATE_HOME", ".local/state") / "tcw")
    personal.add_argument("--refresh", action="store_true", help="refresh public feeds and linked GitHub PRs")
    site = modes.add_parser("site", help="refresh the configured local instance")
    site.add_argument("--config", type=Path, required=True, help="private site settings file")
    site_mode = site.add_mutually_exclusive_group()
    site_mode.add_argument("--offline", action="store_true", help="rebuild both pages from local data")
    site_mode.add_argument("--seed", action="store_true", help="build missing pages offline and publish")
    args = parser.parse_args(argv)
    if args.mode is None:
        return main(["public"])

    try:
        if args.mode == "public":
            build_page(args.output.expanduser().absolute(), read_public_data(not args.offline))
        else:
            config = args.config.expanduser().resolve()
            settings = read_settings(config)
            if args.mode == "site":
                return site_job(config, settings, args.offline, args.seed)
            path = private_dir(args.state_dir.expanduser()) / "personal.html"
            if path == config:
                raise ValueError("the personal config cannot be the dashboard output file")
            entries = load_settings(settings)
            build_page(path, read_public_data(args.refresh), entries, load_areas(settings))
    except (OSError, URLError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"tcw: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
