#!/usr/bin/env python3
"""Algora Claim Guard

Purpose:
- Verify and fix Algora payout compliance:
  1) `/attempt #<issue>` exists on the bounty issue (by a given GitHub user)
  2) `/claim #<issue>` exists in each PR body

Requires:
- `gh` CLI authenticated as the user that will comment/edit PRs

Examples:
  python3 scripts/claim_guard.py check --issue tscircuit/tscircuit#786 --prs tscircuit/core#2024
  python3 scripts/claim_guard.py fix   --issue tscircuit/tscircuit#786 --prs tscircuit/core#2024 tscircuit/docs#494
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from typing import Iterable, List, Tuple


def sh(*cmd: str, input_text: str | None = None) -> str:
    p = subprocess.run(
        list(cmd),
        input=(input_text.encode("utf-8") if input_text is not None else None),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if p.returncode != 0:
        raise RuntimeError(
            f"command failed ({p.returncode}): {' '.join(cmd)}\n{p.stderr.decode('utf-8', 'ignore')}"
        )
    return p.stdout.decode("utf-8")


@dataclass(frozen=True)
class RepoRef:
    owner: str
    repo: str


@dataclass(frozen=True)
class IssueRef:
    repo: RepoRef
    number: int


@dataclass(frozen=True)
class PRRef:
    repo: RepoRef
    number: int


def parse_repo_issue(s: str) -> IssueRef:
    # OWNER/REPO#123
    try:
        repo_part, num_part = s.split("#", 1)
        owner, repo = repo_part.split("/", 1)
        return IssueRef(RepoRef(owner, repo), int(num_part))
    except Exception as e:
        raise ValueError(f"Invalid issue spec: {s} (expected OWNER/REPO#NUM)") from e


def parse_repo_pr(s: str) -> PRRef:
    # OWNER/REPO#123
    try:
        repo_part, num_part = s.split("#", 1)
        owner, repo = repo_part.split("/", 1)
        return PRRef(RepoRef(owner, repo), int(num_part))
    except Exception as e:
        raise ValueError(f"Invalid PR spec: {s} (expected OWNER/REPO#NUM)") from e


def gh_api_json(path: str, jq: str | None = None) -> object:
    cmd = ["gh", "api", path]
    if jq:
        cmd += ["--jq", jq]
        out = sh(*cmd)
        # if jq returns non-json, return as string
        try:
            return json.loads(out)
        except Exception:
            return out
    out = sh(*cmd)
    return json.loads(out)


def get_pr_body(pr: PRRef) -> str:
    return sh(
        "gh",
        "api",
        f"repos/{pr.repo.owner}/{pr.repo.repo}/pulls/{pr.number}",
        "--jq",
        ".body // \"\"",
    )


def get_pr_node_id(pr: PRRef) -> str:
    return sh(
        "gh",
        "api",
        f"repos/{pr.repo.owner}/{pr.repo.repo}/pulls/{pr.number}",
        "--jq",
        ".node_id",
    ).strip()


def update_pr_body_via_graphql(pr_node_id: str, new_body: str) -> None:
    mutation = (
        "mutation($pullRequestId:ID!,$body:String!)"
        "{updatePullRequest(input:{pullRequestId:$pullRequestId,body:$body})"
        "{pullRequest{url}}}"
    )
    # gh graphql supports -f body=... (with real newlines)
    sh(
        "gh",
        "api",
        "graphql",
        "-f",
        f"query={mutation}",
        "-f",
        f"pullRequestId={pr_node_id}",
        "-f",
        f"body={new_body}",
    )


def issue_has_attempt(issue: IssueRef, actor: str, issue_number: int) -> bool:
    # paginate comments and search for actor + '/attempt #<issue>'
    out = sh(
        "gh",
        "api",
        f"repos/{issue.repo.owner}/{issue.repo.repo}/issues/{issue.number}/comments",
        "--paginate",
    )
    comments = json.loads(out)
    needle = f"/attempt #{issue_number}"
    for c in comments:
        if c.get("user", {}).get("login") != actor:
            continue
        body = c.get("body") or ""
        if needle in body:
            return True
    return False


def add_attempt_comment(issue: IssueRef, issue_number: int, prs: List[PRRef]) -> None:
    pr_lines = "\n".join([f"  - {p.repo.owner}/{p.repo.repo}#{p.number}" for p in prs])
    body = (
        f"/attempt #{issue_number}\n\n"
        f"- Submitted PRs for the bounty work:\n{pr_lines}\n\n"
        f"Will iterate quickly on any review feedback."
    )
    sh(
        "gh",
        "issue",
        "comment",
        str(issue.number),
        "-R",
        f"{issue.repo.owner}/{issue.repo.repo}",
        "-b",
        body,
    )


def ensure_claim_in_pr(pr: PRRef, issue_number: int) -> Tuple[bool, str]:
    body = get_pr_body(pr)
    claim = f"/claim #{issue_number}"
    if claim in body:
        return False, body

    new_body = body.rstrip("\n") + f"\n\n{claim}\n"
    node_id = get_pr_node_id(pr)
    update_pr_body_via_graphql(node_id, new_body)
    return True, new_body


def cmd_check(issue: IssueRef, prs: List[PRRef], actor: str) -> int:
    ok = True
    attempt_ok = issue_has_attempt(issue, actor=actor, issue_number=issue.number)
    if not attempt_ok:
        ok = False
        print(f"[MISSING] /attempt #{issue.number} comment by {actor} on {issue.repo.owner}/{issue.repo.repo}#{issue.number}")
    else:
        print(f"[OK] /attempt #{issue.number} present (by {actor})")

    for pr in prs:
        body = get_pr_body(pr)
        claim = f"/claim #{issue.number}"
        if claim in body:
            print(f"[OK] {pr.repo.owner}/{pr.repo.repo}#{pr.number} contains {claim}")
        else:
            ok = False
            print(f"[MISSING] {pr.repo.owner}/{pr.repo.repo}#{pr.number} missing {claim}")

    return 0 if ok else 2


def cmd_fix(issue: IssueRef, prs: List[PRRef], actor: str) -> int:
    changed = False

    if not issue_has_attempt(issue, actor=actor, issue_number=issue.number):
        add_attempt_comment(issue, issue_number=issue.number, prs=prs)
        print(f"[FIXED] added /attempt #{issue.number} comment")
        changed = True
    else:
        print(f"[OK] /attempt #{issue.number} already present")

    for pr in prs:
        did, _ = ensure_claim_in_pr(pr, issue_number=issue.number)
        if did:
            print(f"[FIXED] added /claim #{issue.number} to {pr.repo.owner}/{pr.repo.repo}#{pr.number}")
            changed = True
        else:
            print(f"[OK] {pr.repo.owner}/{pr.repo.repo}#{pr.number} already has /claim #{issue.number}")

    # final check
    rc = cmd_check(issue, prs, actor)
    if rc != 0:
        print("[ERROR] fix attempted but verification still failing")
        return 1

    if changed:
        print("[DONE] all claim requirements satisfied")
    else:
        print("[DONE] nothing to change")
    return 0


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["check", "fix"])
    ap.add_argument("--issue", required=True, help="OWNER/REPO#NUM")
    ap.add_argument("--prs", nargs="+", required=True, help="One or more OWNER/REPO#NUM")
    ap.add_argument("--actor", default="apexlj1130", help="GitHub login expected to author /attempt")
    args = ap.parse_args(argv)

    issue = parse_repo_issue(args.issue)
    prs = [parse_repo_pr(s) for s in args.prs]

    if args.command == "check":
        return cmd_check(issue, prs, actor=args.actor)
    return cmd_fix(issue, prs, actor=args.actor)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
