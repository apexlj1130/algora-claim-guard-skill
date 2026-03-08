# Algora / GitHub Claim Rules (field notes)

## Required (common)

- On the bounty issue: comment `/attempt #<issue>` when you start.
- On the PR(s): include `/claim #<issue>` in the PR body.

## Common gotchas

- Multi-repo bounties: one bounty issue, multiple PRs across repos.
  - You still `/attempt` on the bounty issue.
  - Every PR must contain `/claim` for that bounty issue.

- PR bodies with literal `\\n` (bad newlines): use GitHub GraphQL `updatePullRequest` to rewrite the body.

## Optional requirements (project-specific)

Some projects require additional artifacts (e.g., demo video for UI changes). Always read the bounty issue bot comment for extra constraints.
