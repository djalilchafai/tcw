#!/usr/bin/env python3
"""Build the public and the private Tau Ceti Watch pages from private settings."""

import argparse
from collections import Counter
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from urllib.request import Request, urlopen

from dashboard import PROJECT, RECENT_DAYS, listing, refresh as refresh_archive, render, site_tools, watch_sites

ROOT = Path(__file__).resolve().parent
LIBRARY_FEED = f"{PROJECT}/data/library-counts.json"
ROADMAP_FEED = f"{PROJECT}/static/roadmap-completion.json"
PROGRESS_FEED = f"{PROJECT}/static/progress.json"
PROGRESS_SCHEMA = 3
ROADMAP_REPO = "https://github.com/TauCetiProject/TauCetiRoadmap.git"
# What a failed feed, GitHub call, git command or unexpected answer raises.
ERRORS = (OSError, ValueError, LookupError, TypeError, AttributeError, subprocess.SubprocessError)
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
    """The last complete day and the commits of each feed, shown in the page's tooltips."""
    if completion["schema_version"] != 1:
        raise ValueError("unsupported Tau Ceti roadmap feed version")
    return {
        "library_date": library["last_full_day"],
        "library_commit": library["commit"],
        "roadmap_date": completion["last_full_day"],
        "roadmap_commit": completion["roadmap_commit"],
        "assessment_library_commit": completion["library_commit"],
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


def states_file():
    return cache_dir() / "pr-states.json"


def last_known_states(entries):
    """Replace the PR states typed in the settings by the last ones read from GitHub, where there are any."""
    try:
        saved = parse_submissions({"submissions": json.loads(states_file().read_text(encoding="utf-8"))})
    except (OSError, ValueError):
        saved = []
    known = {item["number"]: item for item in saved}
    for entry in entries:
        entry["submissions"] = [known.get(item["number"], item) for item in entry["submissions"]]


def pr_summary(number, data):
    if data["number"] != number or data["state"] not in ("open", "closed"):
        raise ValueError(f"GitHub returned an unexpected response for PR #{number}")
    state = "merged" if data["merged_at"] else "draft" if data["state"] == "open" and data["draft"] else data["state"]
    return {"number": number, "state": state, "title": data["title"]}


def refresh_submissions(entries, pulls):
    """Read my PR states from GitHub and save them as the last known ones.

    The list of open pull requests has the open ones; only the others are read one by one."""
    found = {pr["number"]: pr for pr in pulls}
    numbers = sorted({item["number"] for entry in entries for item in entry["submissions"]})
    absent = [number for number in numbers if number not in found]
    with ThreadPoolExecutor(max_workers=4) as pool:
        found.update(zip(absent, pool.map(lambda number: get_json(f"{PR_API}/{number}"), absent)))
    refreshed = {number: pr_summary(number, found[number]) for number in numbers}
    for entry in entries:
        entry["submissions"] = [refreshed[item["number"]] for item in entry["submissions"]]
        entry["prs_live"] = True
    write_page(states_file(), json.dumps(list(refreshed.values()), indent=1) + "\n", 0o600)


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


def read_progress(entries):
    progress = get_json(PROGRESS_FEED)
    formalization(progress, entries)
    return progress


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
    result = subprocess.run(["git", *args], capture_output=True, text=True, timeout=300, env=env, input=stdin)
    if check and result.returncode:
        raise subprocess.SubprocessError(f"git {' '.join(args)[:200]} failed: {result.stderr.strip()}")
    return result.stdout


def in_clone(action, cache, *args):
    """Run a function that uses the clone; when git fails, delete the clone so that the next run clones again."""
    try:
        return action(cache, *args)
    except subprocess.SubprocessError:
        shutil.rmtree(cache, ignore_errors=True)
        raise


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
                # Both or none: a failed fetch must not read as "no verdict".
                submission["ai"], submission["queue"] = ai_verdicts(number, heads[number]), positions[number]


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


def read_blobs(cache, oids):
    """Text of these blobs of main, fetching in one request those the blobless clone lacks."""
    missing = {line[1:] for line in git("-C", str(cache), "rev-list", "--objects", "--missing=print",
                                         "--no-walk", "main").splitlines() if line.startswith("?")}
    wanted = sorted(set(oids))
    lacking = [oid for oid in wanted if oid in missing]
    for start in range(0, len(lacking), 500):
        git("-C", str(cache), "-c", "fetch.negotiationAlgorithm=noop", "fetch", "-q", "--no-tags",
            "--no-write-fetch-head", "--filter=blob:none", "origin", *lacking[start:start + 500])
    if not wanted:
        return {}
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    output = subprocess.run(["git", "-C", str(cache), "cat-file", "--batch"], input="\n".join(wanted).encode() + b"\n",
                            capture_output=True, timeout=300, env=env, check=True).stdout
    texts, at = {}, 0
    while at < len(output):
        end = output.index(b"\n", at)
        oid, kind, size = output[at:end].decode().split()
        if kind != "blob":
            raise ValueError(f"unexpected object {oid} of type {kind}")
        start = end + 1
        texts[oid] = output[start:start + int(size)].decode("utf-8", "replace")
        at = start + int(size) + 1
    return texts


def needs_text(readme):
    """The lines that state a roadmap's needs: its *Needs:* paragraphs and its Dependencies blocks."""
    kept, block = [], None
    for paragraph in re.split(r"\n\s*\n", readme):
        if paragraph.startswith("#"):
            block = paragraph.strip().lstrip("#").strip() == "Dependencies"
            continue
        if block or paragraph.lstrip().startswith("*Needs:*"):
            kept.append(paragraph)
    return "\n".join(kept)


def roadmap_links(cache, entries):
    """Mark each of my roadmaps core or not, and list the other roadmaps on main that need it.

    Core comes from its metadata.toml; a roadmap needs mine when its *Needs:* lines or Dependencies
    blocks cite mine by name and section or layer, as Tau Ceti's README asks (`Name §1.2`, `Name Layer 2`).
    """
    files = {}
    for line in git("-C", str(cache), "ls-tree", "-r", "main", "--", "TauCetiRoadmap", "Completed").splitlines():
        meta, path = line.split("\t", 1)
        parts = path.split("/")
        if len(parts) == 3 and parts[2] in ("README.md", "metadata.toml"):
            files[(parts[1], parts[2])] = meta.split()[2]
    mine = {roadmap_slug(entry["upstream"]) for entry in entries if entry["upstream"]}
    oids = [oid for (slug, name), oid in files.items() if name == "README.md" or slug in mine]
    texts = read_blobs(cache, oids)
    cited = {slug: re.compile(rf"(?<![\w/]){re.escape(slug)}\s+(?:§|Layer\b)") for slug in mine}
    needed_by = {slug: [] for slug in mine}
    for (slug, name), oid in sorted(files.items()):
        if name != "README.md":
            continue
        needs = needs_text(texts[oid])
        for target, pattern in cited.items():
            if target != slug and pattern.search(needs):
                needed_by[target].append(slug)
    for entry in entries:
        slug = roadmap_slug(entry["upstream"]) if entry["upstream"] else None
        if slug in mine and (slug, "README.md") in files:
            meta = texts.get(files.get((slug, "metadata.toml")), "")
            entry["core"] = bool(re.search(r"^core\s*=\s*true\s*$", meta, re.M))
            entry["needed_by"] = needed_by[slug]


def roadmap_news(entries, areas, progress, first, today):
    """My categories and their roadmaps merged recently; the open proposals are added afterwards."""
    categories = {entry["category"][0] for entry in entries if entry.get("category")} | {code for code, _ in areas}
    mine = {roadmap_slug(entry["upstream"]) for entry in entries if entry["upstream"]}
    # The category of most of my roadmaps first.
    weight = Counter(entry["category"][0] for entry in entries if entry.get("category"))
    return {"categories": sorted(categories, key=lambda code: (-weight[code], code)), "proposals": None,
            "merged": recent_roadmaps(progress, first, categories, mine, today)}


def open_proposals(cache, entries, pulls, first):
    """Every open proposal that is not mine, whatever its age: a roadmap may wait for weeks."""
    numbers = {pr["number"] for entry in entries for pr in entry["submissions"]}
    positions = queue_positions(pulls)
    others = [pr for pr in pulls if pr["number"] not in numbers]
    return [dict(item, queue=positions[item["number"]]) for item in roadmap_proposals(cache, others, set(first))]


def refresh(entries, areas, report, today):
    """Add the live data to the entries; return the layer changes, my categories' news and the failed parts.

    Each part fails alone: the page is built with what is available."""
    failed = []

    def attempt(part, action, *args):
        try:
            return action(*args)
        except ERRORS as exc:
            print(f"tcw: {part} unavailable: {type(exc).__name__}: {exc}", file=sys.stderr)
            failed.append(part)

    changes = attempt("layer changes", last_layer_changes, report, entries)
    progress = attempt("formalization data", read_progress, entries)
    pulls = attempt("open pull requests", open_pull_requests)
    if pulls is not None:
        # On a failure the entries keep their last known PR states.
        attempt("PR states", refresh_submissions, entries, pulls)
        attempt("review queue", queue_details, entries, pulls)
    recent = None
    if progress is not None:
        cache = cache_dir() / "TauCetiRoadmap.git"
        first = attempt("roadmap dates", in_clone, roadmap_first_dates, cache)
        if first is not None:
            attempt("roadmap links", in_clone, roadmap_links, cache, entries)
            recent = attempt("recent roadmaps", roadmap_news, entries, areas, progress, first, today)
        if recent is not None and pulls is not None:
            recent["proposals"] = attempt("open proposals", in_clone, open_proposals, cache, entries, pulls, first)
    return changes, recent, failed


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
    """The feeds' dates and commits, and the roadmap completion feed when live."""
    if not live:
        return json.loads((ROOT / "snapshot.json").read_text(encoding="utf-8")), None
    with ThreadPoolExecutor(max_workers=2) as pool:
        library = pool.submit(get_json, LIBRARY_FEED)
        completion = pool.submit(get_json, ROADMAP_FEED)
        report = completion.result()
        return public_data(library.result(), report), report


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


def site_job(config, settings, offline):
    """Write both pages and return 1 if a part of the live data was unavailable, 0 otherwise.

    Any other error is raised before the first page is written: the pages online are kept."""
    private = private_dir(config.parent)
    public = site_path(settings, private)
    personal = private / "personal.html"
    if personal == config:
        raise ValueError("the personal config cannot be the dashboard output file")
    areas = load_areas(settings)
    entries = load_settings(settings)
    snapshot, report = read_public_data(not offline)
    last_known_states(entries)
    changes, recent, failed = (None, None, []) if offline else refresh(entries, areas, report, date.today())
    # The public page is also saved as the edition of the day, in archives/ next to it;
    # every run rebuilds the navigation of the older editions (their next edition).
    # Only the public pages, published next to the sister sites, link to them.
    site, today = public.parent, date.today().isoformat()
    archives = site / "archives"
    days = sorted({path.stem for path in archives.glob("*.html") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.stem)}
                  | {today}, reverse=True)
    previous = days[1] if len(days) > 1 else None
    top, deep = watch_sites(site, "../"), watch_sites(site, "../../")
    page = partial(render, snapshot, entries, changes, not offline)
    pages = [(personal, page(True, areas, recent, tools=site_tools(False))),
             (public, page(False, areas, recent, top, site_tools("archives/", previous, prefix="archives/"))),
             (archives / f"{today}.html", page(False, areas, recent, deep, site_tools("./", previous), home="../")),
             (archives / "index.html", listing(days, site_tools(None), deep))]
    for index, day in enumerate(days[1:], start=1):
        path = archives / f"{day}.html"
        older = days[index + 1] if index + 1 < len(days) else None
        pages.append((path, refresh_archive(path.read_text(encoding="utf-8"),
                                            site_tools("./", older, days[index - 1]), deep)))
    for path, text in pages:
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            continue
        write_page(path, text, 0o600 if path == personal else 0o644)
        print(path)
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    site = modes.add_parser("site", help="build both pages; exit status 1 if a part could not be refreshed")
    site.add_argument("--config", type=Path, required=True, help="private settings file")
    site.add_argument("--offline", action="store_true",
                      help="use the bundled snapshot and the last known PR states, without network access")
    args = parser.parse_args(argv)
    try:
        config = args.config.expanduser().resolve()
        return site_job(config, read_settings(config), args.offline)
    except ERRORS as exc:
        parser.exit(1, f"tcw: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
