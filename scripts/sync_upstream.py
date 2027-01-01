#!/usr/bin/env python3
"""Comfy-Cli-Plus upstream sync helper.

Snapshot-syncs Comfy-Org/comfy-cli into this repository as a single commit
authored by the local git user (applies the baseline..upstream/main diff with
`git apply --3way`), so upstream commit authors never enter this repository's
default-branch history (and its contributor list).

Usage:
    python scripts/sync_upstream.py --dry-run
    python scripts/sync_upstream.py
    python scripts/sync_upstream.py --push
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM_MD = ROOT / "UPSTREAM.md"
UPSTREAM_URL = "https://github.com/Comfy-Org/comfy-cli.git"

RE_COMMIT = re.compile(r"^(\| Baseline commit \| `)([0-9a-f]{40})(` \|)$", re.M)
RE_TAG = re.compile(r"^(\| Baseline tag \| `)([^`]*)(` \|)$", re.M)
RE_DATE = re.compile(r"^(\| Baseline date \| )([0-9-]+)( \|)$", re.M)


def git(*args: str, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=capture,
    )
    if check and proc.returncode != 0:
        sys.stderr.write(proc.stderr or "")
        sys.stderr.write(proc.stdout or "")
        raise SystemExit(f"git {' '.join(args)} failed (exit {proc.returncode})")
    return proc


def out(*args: str) -> str:
    return git(*args).stdout.strip()


def fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def read_baseline() -> str:
    if not UPSTREAM_MD.exists():
        fail("UPSTREAM.md not found at repository root")
    match = RE_COMMIT.search(UPSTREAM_MD.read_text(encoding="utf-8"))
    if not match:
        fail("could not find '| Baseline commit | `<40-hex sha>` |' in UPSTREAM.md")
    return match.group(2)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Snapshot-sync upstream comfy-cli into Comfy-Cli-Plus (single squash commit, local author only)."
    )
    parser.add_argument("--dry-run", action="store_true", help="fetch and list incoming upstream commits, then exit")
    parser.add_argument("--push", action="store_true", help="git push origin main after a successful sync")
    args = parser.parse_args()

    # --- preconditions ---------------------------------------------------
    if out("status", "--porcelain"):
        fail("working tree is not clean; commit or discard your changes first")
    branch = out("rev-parse", "--abbrev-ref", "HEAD")
    if branch != "main":
        fail(f"must be on 'main' (current: {branch})")
    remotes = out("remote").splitlines()
    if "upstream" not in remotes:
        fail(f"remote 'upstream' is missing; run: git remote add upstream {UPSTREAM_URL}")
    if "origin" not in remotes:
        fail("remote 'origin' is missing")

    baseline = read_baseline()

    print("Fetching upstream (and tags) ...")
    git("fetch", "upstream", "--tags")

    new = out("rev-parse", "upstream/main")
    if baseline == new:
        print(f"Already in sync: baseline == upstream/main == {new[:12]}")
        return 0

    if git("cat-file", "-e", f"{baseline}^{{commit}}", check=False).returncode != 0:
        fail(f"baseline commit {baseline} is not available locally after fetch; check UPSTREAM.md")

    rev_range = f"{baseline}..{new}"
    count = out("rev-list", "--count", "--no-merges", rev_range)
    print(f"Baseline : {baseline}")
    print(f"Upstream : {new}  ({count} new upstream commits)")
    print("Incoming commits (newest first):")
    for line in out("log", "--no-merges", "--format=%h %s", "-n", "20", rev_range).splitlines():
        print(f"  {line}")
    if int(count or 0) > 20:
        print(f"  ... and {int(count) - 20} more")

    if args.dry_run:
        print("Dry run only; nothing changed.")
        return 0

    # --- apply upstream delta (baseline -> upstream/main) ---------------
    # A plain merge is unusable here: our history is orphaned, so git has no
    # merge base and even `merge --squash --allow-unrelated-histories` turns
    # every upstream change into an add/add conflict. Applying the
    # baseline..upstream diff keeps 3-way merging against the recorded baseline.
    print("Applying upstream delta (baseline..upstream/main) ...")
    diff = subprocess.run(
        ["git", "diff", "--binary", "--full-index", baseline, new],
        cwd=ROOT,
        capture_output=True,
    )
    if diff.returncode != 0:
        sys.stderr.write(diff.stderr.decode("utf-8", "replace"))
        fail("failed to compute the upstream diff")
    apply_proc = subprocess.run(
        ["git", "apply", "--3way", "-"],
        cwd=ROOT,
        input=diff.stdout,
        capture_output=True,
    )
    if apply_proc.returncode != 0:
        sys.stderr.write(apply_proc.stdout.decode("utf-8", "replace"))
        sys.stderr.write(apply_proc.stderr.decode("utf-8", "replace"))
        print(
            "\nPatch stopped (conflicts with local changes?). Resolve markers in the\n"
            "conflicted files, then finish by hand:\n"
            "  1. edit conflicted files, then: git add -A\n"
            f"  2. update UPSTREAM.md baseline to {new} (tag/date too)\n"
            f'  3. git commit -s -m "sync: upstream comfy-cli {baseline[:8]} -> {new[:8]}"\n'
            "To abort before committing: git reset --hard HEAD",
            file=sys.stderr,
        )
        return 1

    # --- update UPSTREAM.md ---------------------------------------------
    text = UPSTREAM_MD.read_text(encoding="utf-8")
    tag = git("describe", "--tags", "--always", new, check=False).stdout.strip() or new[:12]
    date = out("show", "-s", "--format=%cs", new)
    text, n1 = RE_COMMIT.subn(lambda m: f"{m.group(1)}{new}{m.group(3)}", text)
    text, n2 = RE_TAG.subn(lambda m: f"{m.group(1)}{tag}{m.group(3)}", text)
    text, n3 = RE_DATE.subn(lambda m: f"{m.group(1)}{date}{m.group(3)}", text)
    if not (n1 and n2 and n3):
        fail("failed to update UPSTREAM.md fields; update them manually and commit")
    UPSTREAM_MD.write_text(text, encoding="utf-8")

    git("add", "-A")
    subject = f"sync: upstream comfy-cli {baseline[:8]} -> {new[:8]}"
    body = (
        f"Snapshot sync of Comfy-Org/comfy-cli {baseline[:12]}..{new[:12]} ({count} upstream commits).\n"
        "Upstream history is intentionally not merged; see UPSTREAM.md for provenance."
    )
    git("commit", "-s", "-m", subject, "-m", body)
    print(f"Committed: {out('log', '-1', '--format=%h %s')}")

    if args.push:
        print("Pushing origin main ...")
        git("push", "origin", "main", capture=False)
        print("Pushed.")
    else:
        print("Not pushed (re-run with --push or run: git push origin main)")

    authors = sorted(set(out("log", "--format=%an").splitlines()))
    print("Commit authors in history:", ", ".join(authors))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
