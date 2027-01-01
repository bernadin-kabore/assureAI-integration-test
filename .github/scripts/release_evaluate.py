"""Ask AssureAI whether the image built from this commit may be deployed.

Exits 0 on ALLOW and writes AssureAI's signed DSSE attestation to --out; exits 1 on DENY.
Release evidence (SAST, SCA) comes from CI on the same commit, which AssureAI pulls once that run
finishes. While the only reasons for a DENY are missing evidence, the request is repeated.

Environment: ASSUREAI_URL, ASSUREAI_TOKEN (pipeline credential with release.evaluate), ARTIFACT_NAME,
ARTIFACT_DIGEST, and GitHub's GITHUB_REPOSITORY, GITHUB_SHA, GITHUB_RUN_ID, GITHUB_STEP_SUMMARY.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

WAITING = {"RELEASE_EVIDENCE_MISSING"}
SHA = re.compile(r"^[0-9a-f]{40}$")


def git(*args: str) -> list[str]:
    exe = shutil.which("git")
    if exe is None:
        sys.exit("git not found")
    # Arguments are fixed subcommands and validated commit ids, never shell-interpreted.
    return subprocess.run([exe, *args], check=True, capture_output=True, text=True).stdout.split()  # noqa: S603


def released_commits(sha: str) -> list[str]:
    """The commits this push brings to main: for a merge commit, those of the merged side."""
    if not SHA.match(sha):
        sys.exit(f"not a commit id: {sha!r}")
    parents = git("rev-list", "--parents", "-n", "1", sha)[1:]
    if len(parents) < 2:
        return [sha]
    return [c for c in git("rev-list", f"{parents[0]}..{sha}") if SHA.match(c)] or [sha]


def evaluate(url: str, token: str, body: dict) -> dict:
    if not url.startswith("https://"):
        sys.exit("ASSUREAI_URL must be an https:// URL")
    req = urllib.request.Request(  # noqa: S310 (https only, checked above)
        f"{url.rstrip('/')}/api/v1/releases/evaluate",
        method="POST",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (https only, checked above)
            return json.load(resp)
    except urllib.error.HTTPError as e:
        sys.exit(f"AssureAI answered {e.code}: {e.read().decode(errors='replace')[:500]}")


def summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="where to write the attestation on ALLOW")
    ap.add_argument("--wait-minutes", type=int, default=30)
    ap.add_argument("--interval", type=int, default=30)
    args = ap.parse_args()

    sha = os.environ["GITHUB_SHA"]
    body = {
        "repository": os.environ["GITHUB_REPOSITORY"],
        "artifact_name": os.environ["ARTIFACT_NAME"],
        "artifact_digest": os.environ["ARTIFACT_DIGEST"],
        "source_commit": sha,
        "commits": released_commits(sha),
        "pipeline_id": f"github-actions:{os.environ.get('GITHUB_RUN_ID', '')}",
    }
    print(f"Evaluating {body['artifact_name']}@{body['artifact_digest']} from {sha} ({len(body['commits'])} commits)")
    deadline = time.monotonic() + args.wait_minutes * 60
    while True:
        result = evaluate(os.environ["ASSUREAI_URL"], os.environ["ASSUREAI_TOKEN"], body)
        codes = {r["code"] for r in result.get("reasons", [])}
        if result["decision"] != "DENY" or not codes <= WAITING or time.monotonic() > deadline:
            break
        print(f"Waiting for release evidence: {', '.join(r['message'] for r in result['reasons'])}")
        time.sleep(args.interval)

    changes = ", ".join(f"{c['key']} ({c['risk']})" for c in result.get("changes", [])) or "none"
    lines = [
        f"### AssureAI release decision: {result['decision']}",
        "",
        f"- Artifact: `{body['artifact_name']}@{body['artifact_digest']}`",
        f"- Changes: {changes}",
        f"- Evidence: {json.dumps(result.get('evidence', {}))}",
    ]
    lines += [f"- {r['category']}: {r['message']} (`{r['code']}`)" for r in result.get("reasons", [])]
    print("\n".join(lines))
    summary("\n".join(lines))

    if not result.get("allowed"):
        sys.exit(1)
    if not result.get("attestation"):
        sys.exit("ALLOW without an attestation")
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result["attestation"], f)


if __name__ == "__main__":
    main()
