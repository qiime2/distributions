#!/usr/bin/env python

"""Collect the facts behind the weekly (cron) distro trials into one bundle.

This is the deterministic half of the weekly trial report: it gathers what
happened, and the ``weekly-trial-report`` skill (.claude/skills/) reasons
about it. Nothing here diagnoses anything or writes to GitHub.

For the cron date (a Sunday; default the most recent one, UTC), per
distro/platform:

1. Cron: the scheduled ``cron-prepare-linux`` / ``cron-prepare-osx`` run and
   its per-distro jobs. Distro jobs are chained with ``needs:``, so a distro
   can be skipped because an earlier one failed; that is recorded, not
   guessed at.
2. Trial: the ``Prepare-{platform}-{epoch}/{distro}/{date}`` PR and its
   ``ci-distro-trial-*`` run, every attempt of it (failed jobs are rerun
   automatically by ``rerun.yml``), and a classification:

   - ``passed``                  succeeded on the first attempt
   - ``flake``                   failed in some attempt, succeeded later
   - ``failure``                 a job failed again after a retry
   - ``failure-not-retried``     failed once, no retry happened
   - ``failure-inconsistent``    failed every attempt, but in different jobs
   - ``cancelled`` / ``in-progress`` / ``no-pr`` / ``no-trial-run`` /
     ``skipped-in-cron``

   Failed jobs get their failing steps and a trimmed log excerpt.
3. Comparison A (git, needs full history on dev): the passed resolved env at
   HEAD vs. the passed env from the last *weekly* (cron) success for this
   distro/platform, walking back as far as needed, with every intermediate
   commit and which packages it changed. Also the seed env diff over the same
   range.
4. Comparison B: the env the failing trial resolved (the build-metapackage
   artifact) vs. the passed env at HEAD. Packages that differ there but not
   in the seed are transitive drift.

A GitHub token is read from GH_TOKEN (or GITHUB_TOKEN); it is intentionally
NOT an action input, since inputs are echoed to the log.
"""
import datetime as dt
import io
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from alp.common import ActionAdapter

API = "https://api.github.com"
CRON_WORKFLOWS = {
    # workflow file -> {second job-name segment: platform label}
    "cron-prepare-linux.yaml": {None: "linux-64"},
    "cron-prepare-osx.yaml": {"osx-intel": "osx-64", "osx-arm": "osx-arm64"},
}
TRIAL_WORKFLOWS = {"ci-distro-trial-linux", "ci-distro-trial-osx"}
SEED_FILES = {
    "linux-64": "seed-environment-conda-linux.yml",
    "osx-64": "seed-environment-conda-osx.yml",
    "osx-arm64": "seed-environment-conda-osx.yml",
}
PLATFORMS = ["linux-64", "osx-64", "osx-arm64"]   # report order
FAILED = {"failure", "timed_out", "startup_failure"}
# per-attempt job listings 502 at per_page=100 (the step payload is large)
PER_PAGE = 30
LOG_EXCERPT_LINES = 120
FLAKE_EXCERPT_LINES = 40

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z ?")
ENV_LINE = re.compile(r"^-\s+([A-Za-z0-9_.\-]+)=([^=\s]+)(?:=(\S+))?\s*$")


# --------------------------------------------------------------------------
# GitHub API

def _token():
    return os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")


def _open(url, accept="application/vnd.github+json", tries=5):
    """GET with retries on 5xx / network errors (the Actions API 502s
    regularly). Authorization is unredirected so it is not forwarded to the
    blob storage that log and artifact downloads redirect to."""
    for attempt in range(1, tries + 1):
        request = urllib.request.Request(url)
        request.add_header("Accept", accept)
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        token = _token()
        if token:
            request.add_unredirected_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read(), response.headers
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == tries:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == tries:
                raise
        time.sleep(5 * attempt)


def gh_get(path, params=None):
    url = path if path.startswith("http") else f"{API}{path}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    body, _ = _open(url)
    return json.loads(body)


def gh_paginate(path, key, params=None, limit=None):
    params = dict(params or {}, per_page=PER_PAGE)
    items, page = [], 1
    while True:
        data = gh_get(path, dict(params, page=page))
        batch = data[key] if key else data
        items.extend(batch)
        if len(batch) < PER_PAGE or (limit and len(items) >= limit):
            return items
        page += 1


# --------------------------------------------------------------------------
# helpers

def resolve_date(date):
    if date:
        return dt.date.fromisoformat(date)
    today = dt.datetime.now(dt.timezone.utc).date()
    # Monday is 0 ... Sunday is 6
    return today - dt.timedelta(days=(today.weekday() + 1) % 7)


def read_data_yaml(path="data.yaml"):
    """Only the scalars we need; avoids a PyYAML dependency."""
    with open(path) as fh:
        text = fh.read()
    epoch = re.search(r'^active_epoch:\s*"?([^"\s]+)"?', text, re.M).group(1)
    distros = re.search(r"^distros:\s*\[([^\]]*)\]", text, re.M).group(1)
    return epoch, [d.strip() for d in distros.split(",") if d.strip()]


def parse_env(text):
    """{name: version[=build]} from a conda env file's top-level deps."""
    packages, in_deps = {}, False
    for line in text.splitlines():
        if line.startswith("dependencies:"):
            in_deps = True
            continue
        if in_deps and line and not line.startswith(("-", " ", "#")):
            in_deps = False
        if not in_deps:
            continue
        m = ENV_LINE.match(line.strip() if line.startswith("-") else "")
        if m:
            name, version, build = m.groups()
            packages[name] = f"{version}={build}" if build else version
    return packages


def diff_envs(old, new):
    changed = {
        name: {"from": old[name], "to": new[name]}
        for name in sorted(old.keys() & new.keys()) if old[name] != new[name]
    }
    return {
        "added": {n: new[n] for n in sorted(new.keys() - old.keys())},
        "removed": {n: old[n] for n in sorted(old.keys() - new.keys())},
        "changed": changed,
    }


def strip_builds(packages):
    return {k: v.split("=")[0] for k, v in packages.items()}


def git(*args):
    return subprocess.check_output(["git", *args], text=True)


def git_show(ref, path):
    try:
        return git("show", f"{ref}:{path}")
    except subprocess.CalledProcessError:
        return None


def supported_platforms(epoch, distro, ref):
    """Platforms with a passed env for the distro at ``ref``, in report order.

    Same rule as the detect-platforms action, so the report follows the
    repo: a new distro or platform shows up once its passed env exists.
    """
    listing = git("ls-tree", "--name-only", ref, f"{epoch}/{distro}/passed/")
    names = {os.path.basename(n) for n in listing.split()}
    return [p for p in PLATFORMS
            if f"rachis-{distro}-{p}-conda.yml" in names]


def clean_log(raw):
    return [ANSI.sub("", TIMESTAMP.sub("", line)) for line in raw.splitlines()]


def excerpt(lines, limit):
    """Pick the informative part of a failed job's log.

    Preference order: pytest FAILURES/ERRORS blocks + short test summary;
    solver errors; otherwise context before the first ##[error]. Always ends
    with the ##[error] lines. Truncated to ``limit`` lines.
    """
    picked = []

    def window(start, stop):
        picked.extend(lines[max(0, start):min(len(lines), stop)])
        picked.append("[...]")

    joined = "\n".join(lines)
    fail_hdr = [i for i, l in enumerate(lines)
                if re.match(r"^=+ (FAILURES|ERRORS) =+$", l.strip())]
    summary = [i for i, l in enumerate(lines)
               if "short test summary info" in l]
    if fail_hdr or summary:
        for i in fail_hdr[:1]:
            window(i, i + limit // 2)
        for i in summary[:1]:
            end = i + 1
            while end < len(lines) and not re.match(r"^=+ .* in [\d.]+s", lines[end].strip()):
                end += 1
            window(i, end + 1)
    elif re.search(r"Unsatisfiable|Could not solve|conflict", joined, re.I):
        i = next(i for i, l in enumerate(lines)
                 if re.search(r"Unsatisfiable|Could not solve|conflict", l, re.I))
        window(i - 10, i + limit // 2)
    else:
        err = next((i for i, l in enumerate(lines) if "##[error]" in l), len(lines))
        window(err - limit // 2, err)
    picked += [l for l in lines if "##[error]" in l]
    if len(picked) > limit:
        picked = picked[:limit - 1] + ["[... truncated]"]
    return "\n".join(picked)


def job_log_excerpt(job_id, limit):
    try:
        raw, _ = _open(f"{API}/repos/{REPO}/actions/jobs/{job_id}/logs",
                       accept="application/vnd.github+json")
    except urllib.error.HTTPError as e:
        return f"(log unavailable: HTTP {e.code})"
    return excerpt(clean_log(raw.decode("utf-8", "replace")), limit)


def split_job_name(name):
    """'trial / test-metapackage / q2-diversity (linux-64)' ->
    ('test-metapackage', 'q2-diversity')"""
    parts = [p.strip() for p in name.split(" / ")]
    stage = parts[1] if len(parts) > 1 else parts[0]
    target = re.sub(r"\s*\(.*\)$", "", parts[2]) if len(parts) > 2 else None
    return stage, target


# --------------------------------------------------------------------------
# cron

def find_cron_run(workflow, date):
    runs = gh_get(f"/repos/{REPO}/actions/workflows/{workflow}/runs",
                  {"event": "schedule", "created": date.isoformat(),
                   "per_page": PER_PAGE})["workflow_runs"]
    return max(runs, key=lambda r: r["created_at"]) if runs else None


def attempt_jobs(run_id, attempt):
    return gh_paginate(f"/repos/{REPO}/actions/runs/{run_id}/attempts/{attempt}/jobs", "jobs")


def cron_entries(workflow, platform_map, run, distros):
    """{(distro, platform): {...}} from the final attempt of a cron run."""
    jobs = attempt_jobs(run["id"], run["run_attempt"])
    entries, failed_distros, other = {}, [], []
    for job in jobs:
        parts = [p.strip() for p in job["name"].split(" / ")]
        distro = parts[0]
        if distro not in distros:
            if job["conclusion"] in FAILED:
                other.append({"name": job["name"], "url": job["html_url"],
                              "conclusion": job["conclusion"]})
            continue
        if len(parts) == 1:
            # the whole distro's reusable workflow never ran
            platforms = [p for p in platform_map.values()]
            for platform in platforms:
                entries.setdefault((distro, platform), {
                    "skipped": True, "jobs": {}})
            continue
        key = None if None in platform_map else parts[1]
        if key not in platform_map:
            continue
        platform = platform_map[key]
        entry = entries.setdefault((distro, platform), {"skipped": False, "jobs": {}})
        if len(parts) == 2:
            # platform-level job skipped by an `if:` (e.g. qiime2 osx-arm):
            # intentionally not prepared this week
            entry["intentional"] = True
            continue
        entry["jobs"][parts[-1]] = {"conclusion": job["conclusion"],
                                    "url": job["html_url"]}
        if job["conclusion"] in FAILED:
            failed_distros.append(distro)
    # an osx distro skipped wholesale may only cover some platforms; keep
    # both and let the reader rule out ones not in its seed/passed dirs
    result = {}
    for k, v in entries.items():
        if v.get("intentional") and not v["jobs"]:
            continue
        if v["skipped"]:
            v["failed_distros_in_same_run"] = sorted(set(failed_distros))
        result[k] = v
    return result, other


# --------------------------------------------------------------------------
# trial

def classify(run, attempts):
    if run["status"] != "completed":
        return "in-progress"
    if run["conclusion"] == "cancelled":
        return "cancelled"
    earlier = [a["failed_jobs"] for a in attempts[:-1]]
    final = attempts[-1]["failed_jobs"]
    if run["conclusion"] == "success":
        return "flake" if any(earlier) else "passed"
    final_names = {j["name"] for j in final}
    earlier_names = {j["name"] for jobs in earlier for j in jobs}
    if final_names & earlier_names:
        return "failure"
    if len(attempts) == 1:
        return "failure-not-retried"
    return "failure-inconsistent"


def analyse_trial(run):
    attempts = []
    for n in range(1, run["run_attempt"] + 1):
        meta = gh_get(f"/repos/{REPO}/actions/runs/{run['id']}/attempts/{n}")
        jobs = attempt_jobs(run["id"], n)
        failed = [
            {"id": j["id"], "name": j["name"], "url": j["html_url"],
             "conclusion": j["conclusion"],
             "stage": split_job_name(j["name"])[0],
             "target": split_job_name(j["name"])[1],
             "failed_steps": [s["name"] for s in j.get("steps", [])
                              if s["conclusion"] in FAILED]}
            for j in jobs
            if j["conclusion"] in FAILED and "rerun" not in j["name"]
        ]
        stages = {}
        for j in jobs:
            stage = split_job_name(j["name"])[0]
            stages.setdefault(stage, set()).add(j["conclusion"])
        attempts.append({
            "attempt": n,
            "triggered_by": (meta.get("triggering_actor") or {}).get("login"),
            "conclusion": meta.get("conclusion"),
            "failed_jobs": failed,
            "stage_conclusions": {k: sorted(str(c) for c in v)
                                  for k, v in stages.items()},
        })

    status = classify(run, attempts)
    if status.startswith("failure"):
        for job in attempts[-1]["failed_jobs"]:
            job["log_excerpt"] = job_log_excerpt(job["id"], LOG_EXCERPT_LINES)
        # one earlier excerpt per distinct job, to show whether it failed
        # the same way each time
        final_names = {j["name"] for j in attempts[-1]["failed_jobs"]}
        seen = set()
        for a in reversed(attempts[:-1]):
            for job in a["failed_jobs"]:
                if job["name"] not in seen and job["name"] in final_names:
                    seen.add(job["name"])
                    job["log_excerpt"] = job_log_excerpt(job["id"], FLAKE_EXCERPT_LINES)
    elif status == "flake":
        for a in attempts[:-1]:
            for job in a["failed_jobs"]:
                job["log_excerpt"] = job_log_excerpt(job["id"], FLAKE_EXCERPT_LINES)
    return status, attempts


def solved_env_artifact(run, platform):
    name = f"(Environment File) Metapackage solved environment-{platform}"
    artifacts = gh_paginate(f"/repos/{REPO}/actions/runs/{run['id']}/artifacts",
                            "artifacts")
    matches = [a for a in artifacts if a["name"] == name and not a["expired"]]
    if not matches:
        return None, None
    art = max(matches, key=lambda a: a["created_at"])
    raw, _ = _open(art["archive_download_url"])
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        member = next(n for n in zf.namelist() if n.endswith((".yml", ".yaml")))
        return zf.read(member).decode(), art


# --------------------------------------------------------------------------
# comparison A

def comparison_a(epoch, distro, platform, date, as_of):
    path = f"{epoch}/{distro}/passed/rachis-{distro}-{platform}-conda.yml"
    seed = f"{epoch}/{distro}/passed/{SEED_FILES[platform]}"
    head = git_show(as_of, path)
    if head is None:
        return {"error": f"{path} does not exist at {as_of}"}
    log = [l.split("\t", 2) for l in
           git("log", "--format=%H\t%cs\t%s", as_of, "--", path).splitlines()]
    weekly = re.compile(
        rf"^Update conda environments \(Prepare-{re.escape(platform)}-"
        rf"{re.escape(epoch)}/{re.escape(distro)}/(\d{{4}}-\d{{2}}-\d{{2}})\)")
    baseline = None
    for sha, _, subject in log:
        m = weekly.match(subject)
        if m and dt.date.fromisoformat(m.group(1)) < date:
            baseline = {"sha": sha, "cron_date": m.group(1), "subject": subject}
            break
    result = {"passed_env_path": path, "seed_env_path": seed}
    if baseline is None:
        oldest = log[-1]
        result["baseline"] = {"sha": oldest[0], "cron_date": None,
                              "subject": oldest[2]}
        result["note"] = ("no weekly (cron) success in this epoch; baseline "
                          "is the file's first commit")
        result["weeks_since_last_weekly_success"] = None
    else:
        result["baseline"] = baseline
        days = (date - dt.date.fromisoformat(baseline["cron_date"])).days
        result["weeks_since_last_weekly_success"] = days // 7

    base_sha = result["baseline"]["sha"]
    base_env = parse_env(git_show(base_sha, path) or "")
    result["passed_env_diff"] = diff_envs(base_env, parse_env(head))

    # attribute each change to the commit that made it (oldest first)
    commits = []
    shas = [l[0] for l in log]
    newer = list(reversed(shas[:shas.index(base_sha)]))
    for sha in newer:
        before = parse_env(git_show(f"{sha}^", path) or "")
        after = parse_env(git_show(sha, path) or "")
        subject = git("log", "-1", "--format=%s", sha).strip()
        commits.append({
            "sha": sha,
            "date": git("log", "-1", "--format=%cs", sha).strip(),
            "subject": subject,
            "url": f"https://github.com/{REPO}/commit/{sha}",
            "changes": diff_envs(before, after),
        })
    result["commits_since_baseline"] = commits

    seed_diff = git("diff", f"{base_sha}..{as_of}", "--", seed)
    result["seed_env_diff"] = "\n".join(
        l for l in seed_diff.splitlines()
        if not re.match(r"^[+-]# modified:", l))
    return result


# --------------------------------------------------------------------------
# main

REPO = os.environ.get("GITHUB_REPOSITORY", "qiime2/distributions")


def main(output, date="", ref="HEAD"):
    date = resolve_date(date)
    epoch, distros = read_data_yaml()
    report = {"date": date.isoformat(), "epoch": epoch, "repo": REPO,
              "ref": git("rev-parse", ref).strip(),
              "cron_runs": {}, "other_cron_failures": [], "trials": []}

    entries = {}
    for workflow, platform_map in CRON_WORKFLOWS.items():
        run = find_cron_run(workflow, date)
        if run is None:
            report["cron_runs"][workflow] = None
            continue
        report["cron_runs"][workflow] = {
            "id": run["id"], "url": run["html_url"], "status": run["status"],
            "conclusion": run["conclusion"], "attempts": run["run_attempt"],
            "created_at": run["created_at"]}
        # "current" = dev as the cron saw it, so later merges (e.g. a manual
        # re-run on Monday) don't leak into the comparisons
        as_of = git("rev-list", "-1", f"--before={run['created_at']}",
                    ref).strip()
        report["cron_runs"][workflow]["as_of_sha"] = as_of
        found, other = cron_entries(workflow, platform_map, run, distros)
        report["other_cron_failures"] += other
        for key, value in found.items():
            entries[key] = dict(value, cron_workflow=workflow, as_of_sha=as_of)

    # every PR-triggered run since the cron date, fetched once
    since = gh_paginate(f"/repos/{REPO}/actions/runs", "workflow_runs",
                        {"event": "pull_request",
                         "created": f">={date.isoformat()}"}, limit=600)
    trial_runs = [r for r in since if r["name"] in TRIAL_WORKFLOWS]

    # what the report covers: data.yaml distros, each with the platforms it
    # has a passed env for (as the cron saw dev)
    as_of_any = next((r["as_of_sha"] for r in report["cron_runs"].values()
                      if r), git("rev-parse", ref).strip())
    supported = {d: supported_platforms(epoch, d, as_of_any) for d in distros}
    # a distro skipped wholesale in the osx cron is expanded to every osx
    # platform; drop the ones it doesn't support
    entries = {k: v for k, v in entries.items() if k[1] in supported[k[0]]}

    def order(key):
        return distros.index(key[0]), PLATFORMS.index(key[1])

    for (distro, platform), cron in sorted(entries.items(), key=lambda kv: order(kv[0])):
        branch = f"Prepare-{platform}-{epoch}/{distro}/{date.isoformat()}"
        as_of = cron.pop("as_of_sha")
        entry = {"distro": distro, "platform": platform, "branch": branch,
                 "as_of_sha": as_of, "cron": cron}
        report["trials"].append(entry)

        if cron["skipped"]:
            entry["status"] = "skipped-in-cron"
            entry["comparison_a"] = comparison_a(epoch, distro, platform, date, as_of)
            continue

        owner = REPO.split("/")[0]
        prs = gh_get(f"/repos/{REPO}/pulls",
                     {"head": f"{owner}:{branch}", "state": "all"})
        entry["pr"] = ({"number": prs[0]["number"], "url": prs[0]["html_url"],
                        "state": prs[0]["state"],
                        "merged": prs[0]["merged_at"] is not None}
                       if prs else None)
        if not prs:
            entry["status"] = "no-pr"
            entry["comparison_a"] = comparison_a(epoch, distro, platform, date, as_of)
            continue

        runs = [r for r in trial_runs if r["head_branch"] == branch]
        if not runs:
            entry["status"] = "no-trial-run"
            continue
        run = max(runs, key=lambda r: r["created_at"])
        entry["trial_run"] = {"id": run["id"], "url": run["html_url"],
                              "workflow": run["name"],
                              "attempts": run["run_attempt"],
                              "conclusion": run["conclusion"]}
        status, attempts = analyse_trial(run)
        entry["status"] = status
        entry["attempts"] = attempts

        prefix = f"Prepare-{platform}-{epoch}/{distro}/"
        entry["newer_runs"] = [
            {"branch": r["head_branch"], "url": r["html_url"],
             "status": r["status"], "conclusion": r["conclusion"]}
            for r in trial_runs
            if r["head_branch"].startswith(prefix)
            and r["head_branch"] != branch
            and r["created_at"] > run["created_at"]]

        if status in ("passed", "flake"):
            continue
        entry["comparison_a"] = comparison_a(epoch, distro, platform, date, as_of)
        head_env = parse_env(git_show(as_of, entry["comparison_a"].get(
            "passed_env_path", "")) or "")
        solved, art = solved_env_artifact(run, platform)
        if solved is None:
            entry["comparison_b"] = {
                "available": False,
                "note": ("no solved-environment artifact: the trial did not "
                         "get through build-metapackage (see "
                         "stage_conclusions)")}
        else:
            entry["comparison_b"] = {
                "available": True, "artifact_url": art["url"],
                "diff_vs_passed_head": diff_envs(strip_builds(head_env),
                                                 strip_builds(parse_env(solved)))}

    # one row per supported distro/platform, in data.yaml then platform
    # order, for the report's summary; no cron entry = not scheduled
    by_key = {(t["distro"], t["platform"]): t for t in report["trials"]}
    report["distros"] = []
    for distro in distros:
        if not supported[distro]:
            continue
        rows = []
        for platform in supported[distro]:
            trial = by_key.get((distro, platform))
            row = {"platform": platform,
                   "status": trial["status"] if trial else "not-scheduled"}
            if trial and trial.get("trial_run"):
                row["trial_url"] = trial["trial_run"]["url"]
            rows.append(row)
        report["distros"].append({"distro": distro, "platforms": rows})

    statuses = [t["status"] for t in report["trials"]]
    report["summary"] = {s: statuses.count(s) for s in sorted(set(statuses))}
    has_findings = (any(s != "passed" for s in statuses)
                    or bool(report["other_cron_failures"])
                    or any(v is None for v in report["cron_runs"].values()))

    report["has_findings"] = has_findings

    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    with open(output, "w") as fh:
        json.dump(report, fh, indent=2)
    print(json.dumps(report["summary"], indent=2))
    return {"bundle": output, "has_findings": str(has_findings).lower(),
            "date": date.isoformat()}


if __name__ == "__main__":
    ActionAdapter(main)
