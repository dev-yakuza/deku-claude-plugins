"""1.5.11 S — a person's own stack: `/gld dev <N> --base <PR>` (the user's request of 12-31; ops/v1511-s-report.md §1).

The engine starts Issue N on the head branch of an open pull request P of the SAME repository instead of the default
branch: the Issue worktree is cut from that branch as origin has it, and the engine's pull request targets it (a draft
in a repository that allows no merge commit — the epic's rule, U1). What a sprint or an epic decides for its members
(gld/<D> of a sibling) a person decides here by naming the pull request.

Only a pull request number is taken — never a bare branch name: the pull request is what says the branch is someone's
work under review (open, not a fork's, its own base), and what moves later (new commits, merged, closed) is read from it.

`plan` (at the start, before anything is made or paid) refuses (Refusal) when:
  - P is no pull request of this repository (GitHub answers 404) or GitHub does not answer (fail-closed);
  - P is merged (its work is in its base: start without --base) or closed without a merge;
  - P's head is in another repository (a fork: the engine pushes and opens its pull request in this repository only)
    or is the default branch or the Issue's own gld/<N>;
  - P's base is not the default branch and is not the head of exactly one open pull request of this repository whose
    own chain reaches the default branch (a stack under P is followed, a loop refused);
  - the stack would be deeper than defaults.EPIC_STACK_MAX_DEPTH pull requests (P's chain + P + the Issue's own);
  - GitHub does not say whether merge commits are allowed (sprinttracker.merge_settings — no stack then, as an epic).

`look` (every step of a running Issue, driver._base_pr_watch) reads P again: open → nothing; merged into the default
branch, or into the branch P targeted at the start (the head of the pull request under it) → the Issue goes on (its
pull request, when it does not exist yet, targets that branch); closed without a merge, or merged into any other
branch → the stop `base-pr-closed` for a person (level 3, never the leader).
"""

import re

from . import codes, defaults, github, sprintdag, sprinttracker

OPEN, MERGED, CLOSED = "open", "merged", "closed"


class Refusal(Exception):
    """`--base` cannot start this Issue (exit 4, nothing made)."""


def number(value):
    """A pull request number from `123` or `#123` → int; ValueError otherwise."""
    text = value.strip() if isinstance(value, str) else ""
    text = text[1:] if text.startswith("#") else text
    if not text.isdigit() or text != str(int(text)) or int(text) < 1:
        raise ValueError(f"not a pull request number: {value!r}")
    return int(text)


_CLOSES = re.compile(r"(?i)(?<![\w/])(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)\b")


def closes(body):
    """The Issues of this repository a pull request body closes (GitHub's keywords, `#N` only — another repository's
    `owner/repo#N` is not this one's), sorted."""
    return sorted({int(m) for m in _CLOSES.findall(body)}) if isinstance(body, str) else []


def _row(row, n):
    """{number, state open|merged|closed, head, head_sha, head_repo, base, base_repo, draft, merged_at, merge_sha} of a
    `pulls/<n>` answer; GhError on anything unexpected."""
    if not isinstance(row, dict) or row.get("number") != n or row.get("state") not in ("open", "closed"):
        raise github.GhError(f"pull request #{n}: unexpected answer")
    head = row.get("head") if isinstance(row.get("head"), dict) else {}
    base = row.get("base") if isinstance(row.get("base"), dict) else {}
    hrepo = head.get("repo") if isinstance(head.get("repo"), dict) else {}
    brepo = base.get("repo") if isinstance(base.get("repo"), dict) else {}
    if not isinstance(head.get("ref"), str) or not head["ref"] or not isinstance(base.get("ref"), str) \
            or not base["ref"]:
        raise github.GhError(f"pull request #{n}: no head or base branch in the answer")
    merged = row.get("merged_at") if isinstance(row.get("merged_at"), str) and row.get("merged_at") else None
    state = OPEN if row["state"] == "open" else MERGED if merged or row.get("merged") is True else CLOSED
    sha = head.get("sha") if isinstance(head.get("sha"), str) else None
    msha = row.get("merge_commit_sha") if isinstance(row.get("merge_commit_sha"), str) else None
    return {"number": n, "state": state, "head": head["ref"], "head_sha": sha,
            "head_repo": hrepo.get("full_name") if isinstance(hrepo.get("full_name"), str) else None,
            "base": base["ref"], "base_repo": brepo.get("full_name") if isinstance(brepo.get("full_name"), str) else None,
            "draft": row.get("draft") is True, "merged_at": merged, "merge_sha": msha, "closes": closes(row.get("body"))}


def read(gh, n):
    """_row of pull request `n` (GET pulls/<n>). GhError (`not_found` on a 404) when GitHub does not say."""
    github._number(n)
    return _row(gh.api("GET", gh.path("pulls", n)), n)


def _open_heads(gh, branch):
    """The open pull requests of this repository whose head is `branch` ([_row-like {number, base}])."""
    rows = gh.api("GET", gh.path("pulls?head=" + github._q(gh.owner + ":" + branch) + "&state=open"))
    if not isinstance(rows, list):
        raise github.GhError("pulls list: not a list")
    out = []
    for r in rows:
        if not isinstance(r, dict) or r.get("state") != "open":
            continue
        head, base = r.get("head") or {}, r.get("base") or {}
        repo = (head.get("repo") or {}).get("full_name") if isinstance(head.get("repo"), dict) else None
        if head.get("ref") == branch and isinstance(r.get("number"), int) and isinstance(base.get("ref"), str) \
                and (repo or "").lower() == gh.repo.lower():
            out.append({"number": r["number"], "base": base["ref"]})
    return out


def _same(a, b):
    return isinstance(a, str) and isinstance(b, str) and a.lower() == b.lower()


def plan(gh, repo, issue, n, default_branch, max_depth=defaults.EPIC_STACK_MAX_DEPTH):
    """The start of Issue `issue` on pull request `n` (see the module docstring): {number, branch, head_sha, base,
    chain (the pull requests under it, nearest first), depth (pull requests in the stack with the Issue's own),
    draft, stack_reason}. Refusal otherwise."""
    try:
        pr = read(gh, n)
    except github.GhError as e:
        if getattr(e, "not_found", False):
            raise Refusal(f"#{n} is not a pull request of {repo} — --base takes the number of an open pull request "
                          "of this repository") from None
        raise Refusal(f"cannot read pull request #{n}: {e}"[:600]) from None
    if pr["state"] == MERGED:
        raise Refusal(f"pull request #{n} is already merged into {pr['base']} — its work is there: start #{issue} "
                      "without --base")
    if pr["state"] == CLOSED:
        raise Refusal(f"pull request #{n} is closed without a merge — nothing to stack on")
    if not _same(pr["head_repo"], repo):
        raise Refusal(f"pull request #{n} comes from another repository ({pr['head_repo'] or 'a deleted fork'}) — the "
                      f"engine pushes and opens its pull request in {repo} only, so it stacks on a branch of {repo}")
    own = f"gld/{issue}"
    if pr["head"] in (default_branch, own):
        raise Refusal(f"pull request #{n}'s head is {pr['head']} — neither the default branch nor #{issue}'s own "
                      "branch can be its base")
    chain, base, seen = [], pr["base"], {pr["head"]}
    while base != default_branch:
        if base in seen:
            raise Refusal(f"the pull requests under #{n} loop at {base}")
        if len(chain) + 3 > max_depth:               # one more pull request under it: the stack's depth then
            raise Refusal(f"#{issue} on pull request #{n} would be pull request {len(chain) + 3} or more of one stack "
                          f"(at most {max_depth}) — merge a pull request below first")
        try:
            under = _open_heads(gh, base)
        except github.GhError as e:
            raise Refusal(f"cannot read the pull requests of {base}: {e}"[:600]) from None
        if len(under) != 1:
            raise Refusal(f"pull request #{(chain or [n])[-1]} targets {base}, which is neither {default_branch} nor "
                          + ("the head of an open pull request" if not under else
                             f"the head of one open pull request ({len(under)})")
                          + f" of {repo} — --base stacks only on a chain that reaches {default_branch}")
        seen.add(base)
        chain.append(under[0]["number"])
        base = under[0]["base"]
    depth = len(chain) + 2
    if depth > max_depth:
        raise Refusal(f"#{issue} on pull request #{n} would be pull request {depth} of one stack (at most {max_depth}) "
                      "— merge a pull request below first")
    reason = sprintdag.effective_stack_reason(codes.StackReason.SQUASH_SYNC.value, sprinttracker.merge_settings(gh))
    if reason is None:
        raise Refusal("GitHub did not say whether this repository allows merge commits — no stack (the epic's rule)")
    return {"number": n, "branch": pr["head"], "head_sha": pr["head_sha"], "base": pr["base"], "chain": chain,
            "depth": depth, "draft": reason in codes.DRAFT_STACK_REASONS, "stack_reason": reason,
            "closes": pr["closes"]}


def look(gh, n, default_branch, base=None):
    """(verdict, row) of pull request `n` now: OPEN, MERGED (into the default branch, or into `base` — the branch it
    targeted when the Issue started, the head of the pull request under it), CLOSED (closed without a merge, or merged
    into any other branch — row["base"] says which). GhError when GitHub does not say."""
    row = read(gh, n)
    if row["state"] == MERGED and row["base"] not in (default_branch, base):
        return CLOSED, row
    return row["state"], row


def record(p, sha, default_branch):
    """state.json `base_pr` of a start (`p` = plan(), `sha` = the head commit fetched from origin)."""
    return {"number": p["number"], "branch": p["branch"], "sha": sha, "base": p["base"], "chain": list(p["chain"]),
            "depth": p["depth"], "default": default_branch, "merged_at": None, "merged_into": None,
            "closes": list(p.get("closes") or [])}


def stack_of(state, branch_prefix="gld/"):
    """The PR body's stack block value of a `--base` Issue ({issue: D or None, pr, branch, tracker: None, draft,
    sync}) or None."""
    bp = (state or {}).get("base_pr")
    if not isinstance(bp, dict):
        return None
    b = bp.get("branch") or ""
    num = b[len(branch_prefix):] if b.startswith(branch_prefix) else ""
    return {"issue": int(num) if num.isdigit() else None, "pr": bp.get("number"), "branch": b, "tracker": None,
            "draft": bool(state.get("draft")), "sync": state.get("issue"), "merged_into": bp.get("merged_into"),
            "default": bp.get("default")}
