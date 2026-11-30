"""Epic graph — pure functions (1.1.0 E2, design/guild/24-redesign/readiness/v110/epic.md §4.4–§4.5).

An epic is a parent Issue (`guild:children`) whose children (`guild:child`) say `Parent Issue: #P` in their body
(0.98.7's key, the same one). A child's dependencies are the `#N` of the FIRST dependency line of its body. Nothing
here reads GitHub, files or the clock; the epic supervisor (E4) and `epic check` (E8) bring the facts.

The dependency line, as the real children of one-man-company and word_app write it (11-29 reading, tests fixtures
epic/):

    Depends on: #1601, #1603, #1604
    Depends on: #521, #522, #524 · **#513**(셀렉터 저장 모델), **#516**(업로드 단계 실저장 — …)
    Depends on: #519, #520. #154 의존 없음(셀렉터 미사용).
    - 선행: #520(실행 모델), #524(성공 판정 정의). #528(후보 id·커밋 계약)과 키 정합 확인.
    - **Depends on #207** (슬라이스 A — …). A 머지 후 착수.

  - The label is `Depends on` (any case, `:` optional) or `선행:` (one-man-company's #158 / #159 children), after an
    optional list mark and `**`. `선행 메모:` is not one (a note).
  - The list ends at the first sentence end (`. ` or `。` outside parentheses): what follows is prose about other
    Issues ("#154 의존 없음" = NOT a dependency, "#528 … 키 정합 확인" = a check, "선택적으로 #534" = optional).
    Inside the list every `#N` counts, bold and parenthesised ones too (conservative: a number read wrongly only
    makes the child wait longer, it never starts it early).
  - `none` / `없음` / `—` → no dependency. The child itself and its parent are dropped. `owner/repo#N` is another
    repository's Issue — not read.
"""

import hashlib
import json
import re

from . import codes, defaults, sprintdag

PARENT_RE = re.compile(r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?Parent Issue:(?:\*\*)?[ \t]*#([1-9][0-9]*)(?![0-9])",
                       re.MULTILINE)
"""The `Parent Issue: #P` line `plan` / `design` write into a child (a list mark or bold around the label is read
too — word_app #1033 writes `- Parent Issue: #1032`)."""

_DEP_LINE = re.compile(r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?[ \t]*(?:(?i:depends[ \t]+on)\b(?:\*\*)?[ \t]*:?|선행[ \t]*:)"
                       r"(?P<rest>.*)$", re.MULTILINE)
_REF = re.compile(r"(?<![A-Za-z0-9_/.-])#([1-9][0-9]*)(?![0-9])")
_NONE = re.compile(r"\A(?:none|n/a|없음|[—–-])(?:\W|\Z)", re.IGNORECASE)
_OPEN, _CLOSE = "(（[", ")）]"


class EpicGraphError(ValueError):
    """The children cannot be put in an order (a cycle of their dependencies, two different bodies for one number) —
    the epic stops `epic-unreadable` (§4.9) and the message names the numbers."""


class Child:
    """One child of the epic. issue (int); depends (tuple, the dependency line's numbers in body order, the child
    and its parent dropped); siblings / outside (sorted tuples): the dependencies that are children of the same parent
    / everything else (another epic's child, a plain Issue, an epic)."""

    __slots__ = ("issue", "depends", "siblings", "outside")

    def __init__(self, issue, depends=(), siblings=(), outside=()):
        self.issue, self.depends = issue, tuple(depends)
        self.siblings, self.outside = tuple(sorted(siblings)), tuple(sorted(outside))

    def __eq__(self, other):
        return isinstance(other, Child) and all(getattr(self, k) == getattr(other, k) for k in self.__slots__)

    __hash__ = None

    def __repr__(self):
        return f"Child({self.issue}, siblings={self.siblings}, outside={self.outside})"


class Decision:
    """decide(): where a child starts — `choice` (sprintdag.BaseChoice) — or why it does not — `block`
    (codes.MemberBlock value) with `cause` (the dependency's number, or None) and `note` (one line for the log and
    the parent's summary)."""

    __slots__ = ("choice", "block", "cause", "note")

    def __init__(self, choice=None, block=None, cause=None, note=None):
        if (choice is None) == (block is None):
            raise ValueError("a decision is a choice or a block")
        if block is not None and block not in codes.MemberBlock.values():
            raise ValueError(f"unknown block {block!r}")
        self.choice, self.block, self.cause, self.note = choice, block, cause, note

    def __repr__(self):
        if self.choice is not None:
            return f"Decision(branch={self.choice.branch!r}, stacked_on={self.choice.stacked_on}, draft={self.choice.draft})"
        return f"Decision(block={self.block!r}, cause={self.cause})"


# --- one body -------------------------------------------------------------------------------------------

def parent_of(body):
    """The number of the first `Parent Issue: #P` line, or None."""
    m = PARENT_RE.search(body if isinstance(body, str) else "")
    return int(m.group(1)) if m else None


def _first_sentence(text):
    """`text` up to the first sentence end outside parentheses: `.` / `。` followed by a space or the end."""
    depth = 0
    for i, ch in enumerate(text):
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth = max(0, depth - 1)
        elif depth == 0 and (ch == "。" or (ch == "." and (i + 1 == len(text) or text[i + 1].isspace()))):
            return text[:i]
    return text


def dependency_line(body):
    """The text after the label of the first dependency line (see the module docstring), or None without one."""
    m = _DEP_LINE.search(body if isinstance(body, str) else "")
    return m.group("rest") if m else None


def depends_of(body, issue=None, parent=None):
    """[N] of the first dependency line in order, once each; `issue` (the child) and `parent` dropped."""
    rest = dependency_line(body)
    if rest is None:
        return []
    text = _first_sentence(rest.replace("**", "").replace("__", "")).strip()
    if _NONE.match(text):
        return []
    out = []
    for m in _REF.finditer(text):
        n = int(m.group(1))
        if n not in out and n not in (issue, parent):
            out.append(n)
    return out


# --- the children of one parent -------------------------------------------------------------------------

def _is_child_label(names):
    want = (defaults.LABEL_PREFIX + defaults.CHILD_LABEL_NAME).lower()
    return any(isinstance(n, str) and n.strip().lower() == want for n in names)


def _label_names(labels):
    return [x.get("name") if isinstance(x, dict) else x for x in (labels or ())]


def children_of(parent, items):
    """[Child] of `parent`, by number. `items` = GitHub Issues ({"number", "body", "labels"?, "pull_request"?} —
    the REST list of `labels=guild:child&state=all`, every page): a pull request, an item whose labels (when given)
    lack `guild:child`, and a body whose `Parent Issue:` is another number are not children. One number twice with
    different bodies → EpicGraphError (pages that moved while read)."""
    bodies = {}
    for it in items:
        if it.get("pull_request") is not None:
            continue
        if "labels" in it and not _is_child_label(_label_names(it.get("labels"))):
            continue
        n, body = it.get("number"), it.get("body") or ""
        if isinstance(n, bool) or not isinstance(n, int) or n < 1 or parent_of(body) != parent or n == parent:
            continue
        if n in bodies and bodies[n] != body:
            raise EpicGraphError(f"child #{n} was read twice with different bodies")
        bodies[n] = body
    found = set(bodies)
    out = []
    for n in sorted(bodies):
        deps = depends_of(bodies[n], issue=n, parent=parent)
        out.append(Child(n, deps, [d for d in deps if d in found], [d for d in deps if d not in found]))
    return out


def order(children):
    """[issue] in the order the children run: topological by the sibling dependencies, the lower number first among
    the ready ones (0.98.7: number order). A cycle → EpicGraphError naming the Issues on it."""
    left = {c.issue: set(c.siblings) for c in children}
    out = []
    while left:
        ready = [n for n, deps in left.items() if not deps & left.keys()]
        if not ready:
            raise EpicGraphError("the children's dependencies contain a cycle: "
                                 + ", ".join(f"#{n}" for n in _on_cycles(left)))
        out.append(min(ready))
        del left[out[-1]]
    return out


def _on_cycles(left):
    """The Issues of `left` ({issue: deps}, every one waiting) that are on a cycle or between two: the ones nothing
    else waits on are taken away until none is."""
    left = {n: deps & left.keys() for n, deps in left.items()}
    while True:
        waited_on = set().union(*left.values()) if left else set()
        gone = [n for n in left if n not in waited_on]
        if not gone:
            return sorted(left)
        for n in gone:
            del left[n]


def children_hash(children):
    """12 hex characters over every child's number, sibling and outside dependencies — epic.json keeps it so the next
    run can say "the children changed" (§4.4, never a refusal: an epic grows)."""
    rows = sorted([c.issue, list(c.siblings), list(c.outside)] for c in children)
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()[:defaults.EPIC_HASH_LEN]


def roster_numbers(comment_body):
    """{N} of the parent's roster comment (defaults.EPIC_ROSTER_MARKER), or None when the comment is not one. Only
    shown: its tables differ from epic to epic (one-man-company), so they are no input."""
    text = comment_body if isinstance(comment_body, str) else ""
    if defaults.EPIC_ROSTER_MARKER not in text:
        return None
    return {int(m.group(1)) for m in _REF.finditer(text)}


def roster_warning(children, roster, parent=None):
    """One line when the roster comment (roster_numbers) and the children found differ, None when they agree or
    there is no roster. A roster names more than children — dependencies, the parent — so a number counts as "in the
    roster, no child" only when it is none of those."""
    if roster is None:
        return None
    found = {c.issue for c in children}
    named = set().union(*(set(c.depends) for c in children)) | {parent}
    missing, extra = sorted(found - roster), sorted(roster - found - named)
    if not missing and not extra:
        return None
    parts = ([f"not in it: {', '.join(f'#{n}' for n in missing)}"] if missing else []) + \
            ([f"in it but no child: {', '.join(f'#{n}' for n in extra)}"] if extra else [])
    return ("the children found differ from the parent's roster comment (" + "; ".join(parts)
            + ") — the engine follows the children found (guild:child + Parent Issue:)")


# --- one child's start -----------------------------------------------------------------------------------

def stack_chain(issue, chain):
    """[D1, D2, …]: the unmerged siblings `issue` is stacked on, nearest first. `chain` = {issue: the unmerged
    sibling it is stacked on, or None (its base is the default branch)} — the facts layer drops a link once that
    sibling is merged. An issue missing from `chain` is a code error (KeyError: never a guessed default), a loop an
    EpicGraphError."""
    out, at = [], chain[issue]
    while at is not None:
        if at == issue or at in out:
            raise EpicGraphError(f"the stack under #{issue} loops: {', '.join(f'#{n}' for n in [issue] + out + [at])}")
        out.append(at)
        at = chain[at]
    return out


def _outside_block(child, outside_facts):
    """dep-not-planned / dep-not-done for the first outside dependency (by number) that is not closed as completed.
    `outside_facts` = {N: (state "OPEN" | "CLOSED" | None — not an Issue here, state_reason)} for every outside one."""
    for n in child.outside:
        state, reason = outside_facts[n]
        if state == "CLOSED" and reason == "COMPLETED":
            continue
        if state == "CLOSED" and reason == "NOT_PLANNED":
            return Decision(block=codes.MemberBlock.DEP_NOT_PLANNED.value, cause=n,
                            note=f"#{child.issue} depends on #{n} (outside the epic), closed as not planned")
        what = "is open" if state == "OPEN" else "is not an Issue of this repository" if state is None else \
            "is closed without completion"
        return Decision(block=codes.MemberBlock.DEP_NOT_DONE.value, cause=n,
                        note=f"#{child.issue} waits for #{n} (outside the epic), which {what} — no stack on it")
    return None


def decide(child, outside_facts, verdicts, chain, default_branch, stack_reason,
           max_depth=defaults.EPIC_STACK_MAX_DEPTH):
    """Decision for one child (epic.md §4.5 steps 5–6), first rule that fits:
      1. an outside dependency not closed as completed → dep-not-done (dep-not-planned when closed as not planned),
         cause = it; nothing stacks on an outside dependency.
      2. a sibling's sprintdag.member_state verdict (`verdicts` = {sibling: DepVerdict}) blocked → that block, the
         lowest such number the cause.
      3. no sibling to stack on (all merged / none) → the default branch.
      4. U = the siblings with a stack verdict. One → it. Several → the one whose stack chain (stack_chain) holds all
         the others; none such → dep-unmerged.
      5. the depth (the chosen sibling's chain + itself + this child) above `max_depth` → dep-unmerged.
      6. sprintdag.base_for with `stack_reason` (sprintdag.effective_stack_reason): gld/<D> (draft for a squash-only
         repository), or dep-unmerged when stacking is not allowed."""
    got = _outside_block(child, outside_facts)
    if got is not None:
        return got
    stack = []
    for s in child.siblings:
        v = verdicts[s]
        if v.base == codes.DepBase.BLOCKED.value:
            return Decision(block=v.block, cause=s, note=f"#{child.issue} depends on #{s}: {v.block}")
        if v.base == codes.DepBase.STACK.value:
            stack.append(s)
    if not stack:
        return Decision(choice=sprintdag.BaseChoice(default_branch))
    tops = [d for d in stack if set(stack) - {d} <= set(stack_chain(d, chain))]
    if len(tops) != 1:
        return Decision(block=codes.MemberBlock.DEP_UNMERGED.value, cause=None,
                        note=f"#{child.issue} depends on {', '.join(f'#{n}' for n in stack)}, all unmerged and not in "
                             "one stack — it waits until they are merged (or stacked on one another)")
    top = tops[0]
    depth = len(stack_chain(top, chain)) + 2
    if depth > max_depth:
        return Decision(block=codes.MemberBlock.DEP_UNMERGED.value, cause=top,
                        note=f"#{child.issue} on #{top} would be PR {depth} of one stack (at most {max_depth}) — it waits "
                             "until a PR below is merged")
    got = sprintdag.base_for(verdicts[top], default_branch, top, stack_reason)
    if isinstance(got, str):
        return Decision(block=got, cause=top, note=f"#{child.issue} would stack on #{top}, and this repository does "
                                                   "not stack (merge commits not allowed, no squash-sync)")
    return Decision(choice=got)
