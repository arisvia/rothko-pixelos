#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Apply the 14 PixelOS-adapted Rothko platform patch series from patches/index.json
using idempotent `git am --3way`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_run(repo: Path, args: list[str], check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=check,
        env=env,
    )


def has_in_progress_am(repo: Path) -> bool:
    git_dir = git_run(repo, ["rev-parse", "--git-dir"]).stdout.strip()
    p = (repo / git_dir) if not Path(git_dir).is_absolute() else Path(git_dir)
    return (p / "rebase-apply").exists()


def is_dirty(repo: Path) -> bool:
    status = git_run(repo, ["status", "--porcelain", "--untracked-files=no"]).stdout.strip()
    return bool(status)


def applied_prefix_count(repo: Path, expected_subjects: list[str]) -> int:
    if not expected_subjects:
        return 0
    log = git_run(repo, ["log", "-n", str(max(20, len(expected_subjects) + 10)), "--format=%s"]).stdout.splitlines()
    # Match prefix because mbox Subject headers may be line-wrapped at ~72 chars
    count = 0
    for subj in expected_subjects:
        prefix = subj[:50]
        if any(line.startswith(prefix) for line in log):
            count += 1
        else:
            break
    return count


def split_mbox_commits(mbox_path: Path) -> list[str]:
    text = mbox_path.read_text(encoding="utf-8", errors="surrogateescape")
    parts = re.split(r"(?m)(?=^From [0-9a-f]{40} )", text)
    return [p for p in parts if p.strip()]


def make_git_env() -> dict[str, str]:
    env = os.environ.copy()
    # Ensure headless CI / self-hosted runners never fail on missing committer identity
    res_name = subprocess.run(["git", "config", "--get", "user.name"], capture_output=True, text=True)
    res_email = subprocess.run(["git", "config", "--get", "user.email"], capture_output=True, text=True)
    if res_name.returncode != 0 or not res_name.stdout.strip():
        env.setdefault("GIT_COMMITTER_NAME", "Rothko PixelOS Builder")
        env.setdefault("GIT_AUTHOR_NAME", "Rothko PixelOS Builder")
    if res_email.returncode != 0 or not res_email.stdout.strip():
        env.setdefault("GIT_COMMITTER_EMAIL", "builder@rothko-pixelos.local")
        env.setdefault("GIT_AUTHOR_EMAIL", "builder@rothko-pixelos.local")
    return env


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True, help="PixelOS Android source root ($SOURCE)")
    parser.add_argument("--patch-index", type=Path, default=Path(__file__).resolve().parents[1] / "patches/index.json")
    parser.add_argument("--check-only", action="store_true", help="Report status without modifying repositories")
    parser.add_argument("--require-applied", action="store_true", help="Fail unless all 14 patch series are already applied")
    args = parser.parse_args()

    source = args.source_root.resolve(strict=True)
    index_path = args.patch_index.resolve(strict=True)
    patches_dir = index_path.parent
    index = json.loads(index_path.read_text())

    env = make_git_env()
    applied_count = 0
    already_count = 0
    pending_count = 0
    errors: list[str] = []

    for entry in index["repositories"]:
        rel_path = entry["path"]
        mbox_path = patches_dir / entry["file"]
        repo = source / rel_path

        if not mbox_path.is_file():
            errors.append(f"{rel_path}: missing patch file {mbox_path}")
            continue
        actual_sha = sha256_file(mbox_path)
        if actual_sha != entry["sha256"]:
            errors.append(f"{rel_path}: patch SHA256 mismatch ({actual_sha} != {entry['sha256']})")
            continue
        if not repo.is_dir():
            errors.append(f"{rel_path}: target repository not found at {repo}")
            continue
        if has_in_progress_am(repo):
            errors.append(f"{rel_path}: unfinished git am in progress; resolve or abort manually")
            continue

        subjects = entry.get("commit_subjects", [])
        prefix_applied = applied_prefix_count(repo, subjects)
        if subjects and prefix_applied == len(subjects):
            print(f"[OK]      {rel_path} (already applied)")
            already_count += 1
            continue

        remaining = len(subjects) - prefix_applied if subjects else entry["local_commits"]

        if args.require_applied:
            errors.append(f"{rel_path}: patch series is NOT fully applied ({prefix_applied}/{len(subjects)})")
            continue

        if is_dirty(repo):
            errors.append(f"{rel_path}: tracked working tree changes present; refusing to apply over dirty tree")
            continue

        if args.check_only:
            print(f"[PENDING] {rel_path} ({remaining} commit(s) remaining from {entry['file']})")
            pending_count += 1
            continue

        if prefix_applied > 0:
            chunks = split_mbox_commits(mbox_path)
            if len(chunks) != len(subjects):
                errors.append(
                    f"{rel_path}: cannot apply incremental suffix (mbox has {len(chunks)} commits, index lists {len(subjects)})"
                )
                continue
            print(f"[APPLY]   {rel_path} ({remaining} new commit(s), {prefix_applied} already applied)...")
            with tempfile.NamedTemporaryFile("w", suffix=".mbox", encoding="utf-8", errors="surrogateescape", delete=False) as tf:
                tf.write("".join(chunks[prefix_applied:]))
                tmp_path = Path(tf.name)
            try:
                res = git_run(repo, ["am", "--3way", str(tmp_path)], check=False, env=env)
            finally:
                tmp_path.unlink(missing_ok=True)
        else:
            print(f"[APPLY]   {rel_path} ({entry['local_commits']} commit(s))...")
            res = git_run(repo, ["am", "--3way", str(mbox_path)], check=False, env=env)

        if res.returncode != 0:
            git_run(repo, ["am", "--abort"], check=False, env=env)
            errors.append(
                f"{rel_path}: git am --3way failed (aborted cleanly).\n"
                f"stdout: {res.stdout.strip()}\nstderr: {res.stderr.strip()}"
            )
            continue
        applied_count += 1
        print(f"[APPLIED] {rel_path}")

    print("")
    print(
        f"Patch summary: {already_count} already applied, {applied_count} newly applied, "
        f"{pending_count} pending, {len(errors)} error(s) "
        f"(skipped: {len(index.get('skipped_series', []))} LineageOS-only repos)."
    )
    if errors:
        print("\nErrors:", file=sys.stderr)
        for err in errors:
            print(" - " + err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
