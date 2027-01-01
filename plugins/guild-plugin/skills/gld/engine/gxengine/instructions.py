"""Work instructions — the plugin-fixed frame per step kind (design §6.2, §2.1, I4 I7 I13) — U15.

The instruction (the `-p` text) = fixed frame + the step's task text + step specifics. The
variable part goes last so the session prefix (CLAUDE.md + role body + fixed frame + task)
stays cache-friendly (§7.9). Fixed rules, highest priority first (`data/frames/common.md`):

  1. (I4) The role body's status lines, run instructions and plugin-file references do not
     apply to this session.
  2. Preflight (0.98.7): docs/standards/ `status:` — confirmed = binding; read the knowledge
     index.md, then only the matching facts/<area>.md (paths only, the engine matches nothing).
  3. Leave no background process.
  4. (I7) Do not merge the base; do not rewrite pushed history.
  5. (I13, developer) The `run` steps run the full suite; run only the changed files' tests yourself.
  6. (§2.1) Golden rule: intended screen changes only via visual.create; never relax comparison settings.
  7. Inputs are paths — read what you need; outputs go to the declared paths only; the
     result is the structured output (schema given separately).

Three frame kinds: `work` (the developer), `judge` (a judge role that writes document
outputs), `review` (a step with `checks`). Frame texts live in `data/frames/`, per-step task
texts in `data/tasks/<step id>.md` (a step without a task file gets the frame alone).

The plugin start procedure (analyze → ac-format → plan) and the default feature template
are data files under `engine/data/` (U15), checked by procedure.parse_template. The
plugin-owned roles (requirements-engineer, auditor, and from stage 2 the leader) ship a default body in `data/roles/`;
a repository's copy lives in `.claude/guild/roles/` and is read from the base SHA blob
like every role file (design §6.2, §7.12 S3); every other role is the stable edition's
`.claude/agents/<role>.md`, read only.
"""

import functools
import json
import os

from . import codes
from . import defaults
from . import roles
from . import schema
from .policy import allowance, designdoc, stages
from .policy import comments as policycomments
from .policy import knowledge as policyknowledge
from .policy import lean as policylean
from .policy import methods as policymethods
from .policy import limits as limitsmod

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "data")

START_PROCEDURE_FILE = "data/start.json"
DEFAULT_TEMPLATES_DIR = "data/templates"
DEFAULT_TEMPLATE_SUFFIX = ".json"        # template files are JSON text (interfaces.md §4 item 1)

AGENTS_DIR = ".claude/agents"            # stable edition role files — read only
ROLE_FILES_DIR = ".claude/guild/roles"
PLUGIN_ROLES = roles.text_roles()
"""The roles whose text the plugin has — 1.2.0 R2: the profiles with `instructions_default` (requirements-engineer,
auditor, leader)."""

FRAME_KINDS = ("work", "judge", "review")

# Check ids the feature template uses, and what an engine rule may add (codes.RequiredCheck).
# `covers_diff`: the I5-1 rule applies — `reviewed` must cover every changed file (except
# docs/specs/<issue>/), else `output-format`.
# `reuse_scope: code` (1.1.0 cost lever 1, reviewreuse.py): the check judges production code — a change to a path of
# the repository's test-code rule alone does not touch its verdict. A review whose checks are ALL such checks may keep
# its previous pass across a test-only change; any other check (or none) is the whole diff.
# `reuse_prose: False` (1.1.12 narrow rerun, reviewreuse.prose_reusable): a change to a small prose document alone
# (a release-note line, a README sentence) can touch the check's verdict — every other catalog check keeps its pass
# across one; i18n-completeness does not (user-facing text in every language is what it judges).
# `slim_diff: False` (1.2.0 D6s, slim_review_diff): the check's object is a change to this Issue's own documents
# (docs/specs/<N>/), so its review.diff keeps them. Every catalog check today judges the code change and reads those
# documents as its inputs (the intent) — none says False; a check outside the catalog, or none, keeps the whole diff.
CHECK_CATALOG = {
    "design-conformance": {
        "covers_diff": False,
        "reuse_scope": "code",
        "summary": "the change honours the skeleton: module boundaries, seams, technical direction",
    },
    "test-quality": {
        "covers_diff": False,
        "summary": "the tests really prove the acceptance criteria and the cases, and verify nothing less than before",
    },
    "diff-review": {
        "covers_diff": True,
        "summary": "independent read of the whole diff: defects, blast radius, standards, AC gaps, weak tests",
    },
    "qa-acceptance": {
        "covers_diff": False,
        "summary": "every acceptance criterion is proven by an automated test or covered by a manual checklist item",
    },
    codes.RequiredCheck.TEST_CHANGE_REVIEW.value: {
        "covers_diff": False,
        "summary": "every change to a test, snapshot, baseline image or verification config keeps or strengthens what it verifies",
    },
    # stage 3 — the bug template (E8)
    "root-cause-addressed": {
        "covers_diff": False,
        "reuse_scope": "code",
        "summary": "the change removes the root cause the diagnosis names, not only the symptom, and its blast radius stays safe",
    },
    "regression-proof": {
        "covers_diff": False,
        "summary": "the regression test was red for the bug's reason and fails again without the fix",
    },
    # stage 3 — the refactor templates (scope §2.3)
    "structure-improved": {
        "covers_diff": False,
        "summary": "the code really moved toward the target structure — not churn, not half done",
    },
    "behavior-preserved": {
        "covers_diff": False,
        "summary": "no observable behaviour changed: outputs, errors, side effects, public API, what the user sees",
    },
    "net-public-behavior": {
        "covers_diff": False,
        "summary": "the safety net covers every (safety net) case through the public interface and fails if a behaviour breaks",
    },
    # stage 3 — the diff-review entries of the plugin step catalog (data/catalog.json, E14);
    # `security-review` is also the check of the mandatory risk-area gate (rules, every stage)
    "ux-conformance": {
        "covers_diff": False,
        "reuse_scope": "code",
        "summary": "every changed screen shows the required states, keeps the repository's components and stays accessible",
    },
    "security-review": {
        "covers_diff": False,
        "reuse_scope": "code",
        "summary": "adversarial security read of the diff: authentication, authorisation, secrets, injection, exposure",
    },
    "data-integrity": {
        "covers_diff": False,
        "reuse_scope": "code",
        "summary": "no data loss or corruption, migrations in a safe order with a rollback path, old readers keep working",
    },
    "i18n-completeness": {
        "covers_diff": False,
        "reuse_scope": "code",
        "reuse_prose": False,
        "summary": "every new or changed user-facing text exists in every shipped language, nothing hard-coded",
    },
    "performance-regression": {
        "covers_diff": False,
        "reuse_scope": "code",
        "summary": "no unbounded work, blocking call or lost cache on a hot path",
    },
    "infra-safety": {
        "covers_diff": False,
        "summary": "builds stay reproducible, CI stays as strict, no secret or permission widened",
    },
}


def slim_review_diff(checks):
    """1.2.0 D6s: True when a review with these checks (template and rule-added) may get the review.diff without this
    Issue's docs/specs/<N>/ (policy.reviewdiff) — every check is a catalog check whose `slim_diff` is not False. An
    unknown check, or none (a step that is not a review), keeps the whole diff. The switch is the caller's
    (features.slim-review-diff). 1.2.0 W0: a switch's own check (check_meta) is a catalog check too."""
    checks = list(checks or ())
    return bool(checks) and all(check_meta(c) is not None and check_meta(c).get("slim_diff", True) for c in checks)


# --- 1.2.0 W0: the edition of the texts (role-text-v2) --------------------------------------------------------------

ROLE_TEXT_V2 = "role-text-v2"
"""1.2.0 W0 (plan-4-5 §2): the feature switch (features.KNOWN) a caller puts among an instruction function's
`switches` when it is in effect: every text the plugin has a second edition of — data/<kind>/v2/<path> for the kinds
V2_KINDS — is read from there (_edition), every other text is the one of before; a step whose contract the switch
changes (data/switches/role-text-v2.json) gets its switched checks at the plan (switched_template) and its v2 task
text only with them (build_instruction); the frames' {{engine-checks}} is the generated section engine_checks_section.
Not among `switches`: every text of before, byte for byte."""
CODE_COMMENTS = policycomments.SWITCH
"""1.3.0 C1: features.code-comments — data/switches/code-comments.json (review-design's `code-comments` after
role-text-v2's checks) and the {{code-comments:…}} sentences (policy.comments)."""
COMMENT_FACT = "code comments"
"""1.3.0 C1: the brief fact of a session with the check `code-comments` (driver._comment_facts; the v2 review-design
task's check text names it)."""
TEMPLATE_SWITCHES = (CODE_COMMENTS, ROLE_TEXT_V2)
"""1.3.0 C1: the switches with a template block, innermost first (each one's list holds the next one's)."""
REVIEW_LEAN = policylean.SWITCH
"""1.4.1 lean ③: features.review-lean — the audit task's {{review-lean:audit}} paragraph (policy.lean)."""
V2_DIR = "v2"
V2_KINDS = ("tasks", "frames", "roles")
SWITCHES_DIR = "switches"
"""data/switches/<switch>.json (1.2.0 L7, lane B): per step, what a switch changes in its contract — the checks of each
template and the summaries of the checks it adds (`check_catalog`). tools/gen_contracts copies each block into the
step contract's `switches.<switch>`; the engine reads the source here."""
ENGINE_CHECKS_TOKEN = "{{engine-checks}}"
ENGINE_CHECKS_HEAD = "**What the engine checks after you**"


def _edition(rel, switches=()):
    """The data file an instruction text `rel` (`<kind>/<path>`) is read from: with ROLE_TEXT_V2 among `switches`,
    `<kind>/v2/<path>` when the plugin has that file; else `rel`."""
    if ROLE_TEXT_V2 in (switches or ()):
        kind, _, rest = rel.partition("/")
        v2 = f"{kind}/{V2_DIR}/{rest}"
        if kind in V2_KINDS and _data_exists(v2):
            return v2
    return rel


def plugin_role_file(role, switches=()):
    """1.2.0 W0: the data file (`data/roles/…`) of a plugin-owned role's default body with `switches` — the brief's
    record of the body the session got (driver._system_prompt)."""
    return "data/" + _edition(roles.plugin(role).instructions_default, switches)


@functools.lru_cache(maxsize=None)
def switch_data(name):
    """data/switches/<name>.json (`steps` → {step id: {templates, check_catalog}}), or {} when the plugin has none."""
    rel = f"{SWITCHES_DIR}/{name}.json"
    return json.loads(_read_data(rel)) if _data_exists(rel) else {}


def _switch_block(step_id, switch=ROLE_TEXT_V2):
    return (switch_data(switch).get("steps") or {}).get(step_id) or {}


@functools.lru_cache(maxsize=None)
def _switched_catalog():
    out = {}
    d = os.path.join(DATA_DIR, SWITCHES_DIR)
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        if f.endswith(".json"):
            for block in (switch_data(f[:-len(".json")]).get("steps") or {}).values():
                out.update(block.get("check_catalog") or {})
    return out


def check_meta(check):
    """The catalog entry of a check id (covers_diff, reuse_scope, summary …): CHECK_CATALOG, else — 1.2.0 W0 — the
    `check_catalog` of a switch file (a check only a switch adds: role-text-v2's simplicity-consistency). None for an
    unknown id."""
    return CHECK_CATALOG.get(check) or _switched_catalog().get(check)


def switched_checks(step_id, checks, stage=None, template=None, switch=ROLE_TEXT_V2):
    """1.2.0 W0: the checks a step of the plugin templates has with `switch` on — its switch block's checks of the
    template whose default step has exactly `checks` (`template`: only that one) — or None: no block for the step,
    or `checks` are not a plugin default's (a repository's own step keeps its checks)."""
    block = _switch_block(step_id, switch)
    for name, on in sorted((block.get("templates") or {}).items()):
        if template is not None and name != template:
            continue
        try:
            steps = load_default_template(name, stage)["steps"]
        except KeyError:
            continue
        if any(s["id"] == step_id and list(s.get("checks") or ()) == list(checks or ()) for s in steps):
            return list(on["checks"])
    return None


def switched_template(raw, stage=None, switch=ROLE_TEXT_V2):
    """1.2.0 W0: template `raw` (template-schema dict) with each step whose switch block names this template given
    the block's checks — when the step's checks are the plugin default's (switched_checks). Unchanged: `raw`
    itself."""
    out = None
    for i, s in enumerate(raw.get("steps") or ()):
        if "checks" not in s:
            continue
        on = switched_checks(s["id"], s["checks"], stage, raw.get("template"), switch)
        if on is not None and on != list(s["checks"]):
            out = out or dict(raw, steps=list(raw["steps"]))
            out["steps"][i] = dict(s, checks=on)
    return out or raw


def _task_switches(step_id, checks, switches):
    """The switches a step's task text is read with: without a switch whose block for the step adds checks the
    session does not have — ROLE_TEXT_V2 (a repository's own step kept its checks — its v2 text would ask for others);
    1.3.0 C1: CODE_COMMENTS likewise (no `code-comments` check, no {{code-comments:review-design}} text)."""
    if not switches:
        return switches
    drop = set()
    for name in (ROLE_TEXT_V2, CODE_COMMENTS):
        if name in switches:
            added = set(_switch_block(step_id, name).get("check_catalog") or ())
            if added and not added & set(checks or ()):
                drop.add(name)
    return tuple(s for s in switches if s not in drop) if drop else switches


def template_switch(switches):
    """1.3.0 C1: the switch whose block the plan gives the plugin templates (switched_template) — the innermost of
    TEMPLATE_SWITCHES among `switches` (code-comments' checks are role-text-v2's plus its own), or None."""
    return next((s for s in TEMPLATE_SWITCHES if s in (switches or ())), None)


def _returning_runs(step_id, stage):
    """[(run step id, max)] of the plugin procedures (the start procedure, the default templates of `stage`) whose
    `on_fail` sends a failure back to `step_id` — the engine's checks of a writer's document."""
    out = {}
    procs = [load_start_procedure(stage)] + [load_default_template(n, stage) for n in default_template_names(stage)]
    for p in procs:
        for s in p["steps"]:
            of = s.get("on_fail") or {}
            if s.get("run") and of.get("back_to") == step_id:
                out.setdefault(s["id"], of.get("max"))
    return sorted(out.items())


def returning_runs(steps, step_id, lower=None):
    """1.5.6 G5 (E20): [(run step id, max)] of the Issue's own procedure `steps` (procedure.Step) whose `on_fail` sends
    a failure back to `step_id`, each max at most `lower` (the repository's `limit:on-fail` override — as
    statemachine.on_fail_allowed counts it, before a leader grant). What a writer's {{engine-checks}} says when the
    Issue runs a repository's procedure or a lowered on-fail cap (driver._returning_runs_field)."""
    out = {}
    for s in steps:
        of = s.on_fail or {}
        if s.kind == codes.StepKind.RUN.value and of.get("back_to") == step_id:
            most = of.get("max")
            out.setdefault(s.id, most if lower is None or most is None else min(most, lower))
    return sorted(out.items())


def engine_checks_section(kind, step_id, outputs, stage=None, returning=None):
    """1.2.0 W0 (R6b `tells_author`): the "what the engine checks after you" section a v2 frame holds as
    {{engine-checks}} — for a review: results.review_rules' rules on the result (the check-by-check ones — a rule-added
    check, a check that covers the diff — stay on their line of the required checks) and what a fail does; for a
    writer: its declared outputs and the run steps that send a failure back to it — `returning` ([(run, max)], 1.5.6
    G5 E20: the Issue's procedure with the repository's on-fail cap, returning_runs) or, None, the plugin's
    (_returning_runs)."""
    asked = "this step is asked again, the problem named"
    lines = [ENGINE_CHECKS_HEAD, ""]
    if kind == "review":
        lines += [f"The engine reads your result first. One that breaks a rule here is not taken: {asked}.", "",
                  "- `reviewed` holds at least one file.",
                  "- `checks` holds every required check listed below, each as its line there says.",
                  "- `verdict` is not `pass` while a finding is a `blocker`."]
        if outputs:
            lines.append("- each output file declared below exists, in the shape this step gives.")
        lines += ["", "Then a check that is `fail`, or the verdict `block`, fails this step: the change goes back to the "
                      "step that made it — a `blocker` on a file another step owns goes to that step — and this review "
                      "runs again after it."]
    elif kind == "judge":
        lines.append(f"- Each output file declared below exists, in the shape this step gives, and the result's "
                     f"`outputs` lists it — else {asked}.")
        for run, most in _returning_runs(step_id, stage) if returning is None else returning:
            lines.append(f"- Then the engine's run step `{run}` checks what you wrote; when it fails, this step runs "
                         "again with its failure" + (f" (at most {most} times)." if most else "."))
    else:
        raise ValueError(f"no engine-checks section for frame kind {kind!r}")
    return "\n".join(lines)

# P3-A (P2 session 3): the engine stops on a close keyword next to an Issue reference in any
# commit message of the push range (S10, outbound.find_close_keywords) — that includes a
# harmless `fix: x (#42)`. The work frame therefore forbids Issue numbers in commit messages.
COMMIT_MESSAGE_RULE = (
    "- **Commit messages.** Never write an Issue or PR number (`#42`, `owner/repo#42`, `GH-42`, "
    "an issue URL) or a closing keyword (`close`, `closes`, `fix`, `fixes`, `resolve`, "
    "`resolves` … followed by a reference) in a commit message — not even `fix: x (#42)`. "
    "The engine links the Issue itself; a message with a reference stops the Issue for a human."
)

# P5 F2 (reverses P3-Z decision 5): the developer session gets the run's toolchain
# environment — the Guild cache variables, run_env and the repository's approved sandbox
# exceptions. Its own PATH / HOME stay the user's (the gate hook runs outside the sandbox with
# the session env), so the frame tells it to set them per command the way the named commands do.
SANDBOX_LIMITS_RULE = (
    "- **Sandbox and toolchain.** Your sandbox is the one the engine's `run` steps get: the same "
    "write roots, registry hosts and the repository's approved sandbox exceptions, and the "
    "Guild cache variables of the repository settings are set in your environment. Your PATH "
    "and HOME are still the user's, and the user's toolchain folders are read-only to you: run "
    "a repository tool (test runner, analyzer, formatter, package manager) the way the "
    "repository's named commands below do — with the same `export PATH=…` / `export HOME=…` "
    "prefix in the same Bash command — so it uses the Guild copy. Run the tests you touch "
    "yourself (red before the fix, green after) and read their failure output. If something "
    "still fails only because of the sandbox, note it in `note` and go on; never work around "
    "the sandbox. The repository's own git hooks are switched off for your session (the engine "
    "runs the same checks as `run` steps): commit normally, and never pass `--no-verify`."
)

TOOLCHAIN_CMD_MAX = 4000

FACT_VALUE_MAX = 2000
LIST_MAX = 200

LATER_WORK_HEAD = (
    "Later steps already ran before this step came back, and their commits are still on the branch. "
    "That work is NOT yours and not from an earlier attempt of this step: do not revert, reset, rebase or "
    "rewrite it — those steps run again after you. Only what your own attempts change counts as this step's "
    "change, so reverting their work fails your scope check. The files they changed:"
)  # jli #224 (1.0.3)


# --- data files ---------------------------------------------------------------------

def _read_data(rel):
    """Text of a plugin data file (trusted, shipped with the plugin)."""
    path = os.path.join(DATA_DIR, rel[len("data/"):] if rel.startswith("data/") else rel)
    with open(path, encoding="utf-8") as f:
        return f.read()


def _read_text(rel, switches=(), stage=None):
    """An instruction text of the plugin (task, frame, role file) with its {{allowance:<rule>}} sentences filled
    (1.2.0 A4: policy.allowance.expand — the table's sentence where the file held it by hand). `switches`: the ③ rule
    switches in effect for the session (features.enabled — the caller's; () = none, the sentences of before). 1.2.0
    W0: with ROLE_TEXT_V2 among them, its second edition when the plugin has one (_edition). 1.2.0 L5: its
    {{stage-select:<key>}} sentences too (policy.stages.expand — on with stages.SWITCH among `switches`). 1.3.0 C1:
    its {{code-comments:<key>}} sentences too (policy.comments.expand — on with its SWITCH among `switches`; off, the
    tokens are empty: the text of before). 1.3.0 K1: its {{knowledge:<key>}} sentences (policy.knowledge.expand — on
    when the session got in/knowledge.md, the caller then has `knowledge` among `switches`; off, the text of before).
    1.4.1 lean ③: its {{review-lean:<key>}} sentences (policy.lean.expand — on with REVIEW_LEAN among `switches`).
    1.5.6 G5 (E20 kind): its {{limit:<name>}} / {{limit-times:<name>}} counts (policy.limits.expand — the table's cap,
    lowered by the repository's limit override of the Issue this process runs). 1.5.6 G5 (E23): `stage` (a leader
    text, leader_task_text) — its {{allowance:…}} sentences as that stage has them (policy.allowance.explain ctx
    "stage": below from_stage no sentence counts on an allowance); None, the sentences of before."""
    ctx = {"switches": tuple(switches or ())}
    if stage is not None:
        ctx["stage"] = stage
    text = allowance.expand(_read_data(_edition(rel, switches)), ctx)
    return limitsmod.expand(policylean.expand(policyknowledge.expand(
        policycomments.expand(stages.expand(text, switches), switches), switches), switches))


def _load_template_file(rel):
    data = json.loads(_read_data(rel))
    try:
        schema.validate(data, "template")
    except schema.ValidationError as e:
        raise ValueError(f"{rel} is not a valid template: {e}") from e
    return data


def _earlier_stage_view(doc, stage):
    """A data template as an engine of `stage` < 3 reads it (E36): without the stage-3 additions —
    `op: create-followups`, the stage-3 `in:` files (codes.STAGE3_IN_FILES) and `in:failure-summary.md`
    on a step whose role is not the developer (Q8 carry-over ①: from stage 3 every writing step that a
    return or a rerun can target gets it; stages 1–2 gave it to the developer only). Below 2 also without
    `check: done-gate`. The stage-1/2 views are byte for byte the files of stage 2."""
    if stage >= 3:
        return doc
    steps = []
    for s in doc["steps"]:
        if s.get("op") == codes.OpKind.CREATE_FOLLOWUPS.value:
            continue
        if stage < 2 and s.get("check") == codes.CheckKind.DONE_GATE.value:
            continue
        if "inputs" in s:
            keep = []
            for i in s["inputs"]:
                name = i[len(codes.IN_PREFIX):] if i.startswith(codes.IN_PREFIX) else None
                if name in codes.STAGE3_IN_FILES:
                    continue
                if name == codes.InFile.FAILURE_SUMMARY.value and roles.role_class(s.get("role") or "") != codes.RoleClass.WORK.value:
                    continue
                keep.append(i)
            s = dict(s, inputs=keep)
        steps.append(s)
    return dict(doc, steps=steps)


def load_start_procedure(stage=None):
    """The plugin-fixed start procedure (template-schema dict). `stage` (default
    `defaults.ENGINE_STAGE`): below 3 without the stage-3 additions (_earlier_stage_view)."""
    return _earlier_stage_view(_load_template_file(START_PROCEDURE_FILE), _stage(stage))


CATALOG_DATA_FILE = "data/catalog.json"


def load_catalog_data():
    """The plugin step catalog as raw data (schemas/catalog checked) — for the instruction texts and
    the checks of the data files. The engine's reader with the rules beyond the schema is catalog.load."""
    data = json.loads(_read_data(CATALOG_DATA_FILE))
    try:
        schema.validate(data, "catalog")
    except schema.ValidationError as e:
        raise ValueError(f"{CATALOG_DATA_FILE} is not a valid catalog: {e}") from e
    return data


STAGE1_2_TEMPLATES = ("feature",)
"""The plugin templates an engine before stage 3 has (the others are stage 3's, codes.STAGE3_TEMPLATES)."""


def default_template_names(stage=None):
    """Names of the plugin's default templates of an engine stage (file stems of `data/templates/`;
    below stage 3 only STAGE1_2_TEMPLATES — the bug and refactor templates use stage-3 grammar)."""
    d = os.path.join(DATA_DIR, "templates")
    names = sorted(f[:-len(DEFAULT_TEMPLATE_SUFFIX)] for f in os.listdir(d) if f.endswith(DEFAULT_TEMPLATE_SUFFIX))
    return names if _stage(stage) >= 3 else [n for n in names if n in STAGE1_2_TEMPLATES]


def load_default_template(name, stage=None):
    """A plugin default template (template-schema dict). KeyError when the stage has none of that name.

    `stage` (default `defaults.ENGINE_STAGE`): the template as that engine reads it — below 3 without
    the stage-3 additions, below 2 also without the leader's `check: done-gate` (a stage-1 engine
    refuses it, procedure._step_errors); one file is the source for every stage (_earlier_stage_view)."""
    stage = _stage(stage)
    if name not in default_template_names(stage):
        raise KeyError(name)
    return _earlier_stage_view(_load_template_file(f"{DEFAULT_TEMPLATES_DIR}/{name}{DEFAULT_TEMPLATE_SUFFIX}"), stage)


TEMPLATE_HISTORY_DIR = "data/template-history"
TEMPLATE_HISTORY_INDEX = f"{TEMPLATE_HISTORY_DIR}/index.json"
"""1.5.14 U (D2): every template edition and role text region the plugin shipped — `/gld update` merges a repository's
copy from the edition it names (harnesswrite `procedures` / `role-texts`, procmerge)."""


@functools.lru_cache(maxsize=None)
def template_history():
    """The index of data/template-history ({"templates": {name: {version: digest}}, "role_regions": {role: [digest]}})."""
    return json.loads(_read_data(TEMPLATE_HISTORY_INDEX))


def template_editions(name):
    """(the current `version`, {version: template}) of plugin template `name` — the current file and every earlier
    edition kept in data/template-history, as a stage-3 engine reads them (the view `init write` copies). KeyError
    when the plugin has no such template."""
    cur = load_default_template(name, stage=3)
    out = {cur["version"]: cur}
    for v in (template_history()["templates"].get(name) or {}):
        if v != cur["version"]:
            out[v] = _earlier_stage_view(_load_template_file(f"{TEMPLATE_HISTORY_DIR}/{name}@{v}.json"), 3)
    return cur["version"], out


def role_region_digests(role):
    """The digests (procmerge.text_digest) of every persona-marker region the plugin's default text of `role` had."""
    return tuple(template_history()["role_regions"].get(role) or ())


def role_file_path(role):
    """The repository-relative path the engine reads a role file from (at the base SHA): its profile's
    `instructions` (1.2.0 R2), `.claude/agents/<role>.md` for a role without a profile."""
    if not _is_name(role):
        raise ValueError(f"invalid role name {role!r}")
    p = roles.plugin(role)
    return p.instructions if p is not None else f"{AGENTS_DIR}/{role}.md"


def default_role_file(role, switches=()):
    """The plugin's default body of a plugin-owned role (requirements-engineer, auditor). `switches` (1.2.0 A4): the
    ③ rule switches in effect — its allowance sentences as they read then (_read_text)."""
    if role not in PLUGIN_ROLES:
        raise KeyError(role)
    return _read_text(roles.plugin(role).instructions_default, switches)


def _is_name(s):
    import re
    return isinstance(s, str) and re.match(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$", s) is not None and len(s) <= 64


# --- frames and tasks ---------------------------------------------------------------

STAGE3_COMMON_FRAME = "frames/stage3-common.md"
STAGE3_WORK_FRAME = "frames/stage3-work.md"
STAGE4_WORK_FRAME = "frames/stage4-work.md"
"""Stage 4 (VB9): appended to the work frame from stage 4 when the file exists (how to declare mutations)."""
CATALOG_LIST_TOKEN = "{catalog}"
KNOWLEDGE_TOKEN = "{knowledge_dir}"
"""Readiness T2 (R4-13 K2): where frames/common.md and frames/leader.md name the shared ⑥ knowledge folder — filled
with defaults.KNOWLEDGE_DIR."""


def _with_knowledge(text):
    return text.replace(KNOWLEDGE_TOKEN, defaults.KNOWLEDGE_DIR)


def catalog_lines():
    """The requestable catalog steps as the stage-3 frame lists them (id, role, class, summary)."""
    out = []
    for e in load_catalog_data()["entries"]:
        if e["class"] == codes.CatalogClass.FIX.value:
            continue                       # fix-discovery comes only from a blocking discovery (E18)
        out.append(f"   - `{e['id']}` ({e['role']}, {e['class']}) — {e['summary']}")
    return "\n".join(out)


def _stage3_frame(rel, switches=()):
    if not _data_exists(rel):
        return ""
    text = _read_text(rel, switches).rstrip()
    return text.replace(CATALOG_LIST_TOKEN, catalog_lines()) if CATALOG_LIST_TOKEN in text else text


def frame(kind, role, role_class, stage=None, switches=()):
    """The fixed frame text for a step kind / role (role: "developer" gets rule 5).

    `kind` is one of FRAME_KINDS; `role_class` must agree with it (the developer is the only
    work role, I4). Unknown values raise ValueError (fail-closed). `stage` (default
    `defaults.ENGINE_STAGE`): from 3 the stage-3 result rules follow the common rules
    (STAGE3_COMMON_FRAME — the catalog filled in) and, for the work frame, STAGE3_WORK_FRAME. `switches` (1.2.0 A4):
    the ③ rule switches in effect (_read_text)."""
    stage = _stage(stage)
    if kind not in FRAME_KINDS:
        raise ValueError(f"unknown frame kind {kind!r}")
    if role_class not in codes.RoleClass.values():
        raise ValueError(f"unknown role class {role_class!r}")
    if (kind == "work") != (role_class == codes.RoleClass.WORK.value):
        raise ValueError(f"frame kind {kind!r} does not fit role class {role_class!r}")
    if not _is_name(role):
        raise ValueError(f"invalid role name {role!r}")
    parts = [_with_knowledge(_read_text("frames/common.md", switches)).rstrip()]
    if stage >= 3 and _stage3_frame(STAGE3_COMMON_FRAME):
        parts.append(_stage3_frame(STAGE3_COMMON_FRAME, switches))
    parts.append(_read_text(f"frames/{kind}.md", switches).rstrip())
    if kind == "work":
        parts[-1] += "\n" + COMMIT_MESSAGE_RULE + "\n" + SANDBOX_LIMITS_RULE
        if stage >= 3 and _stage3_frame(STAGE3_WORK_FRAME):
            parts[-1] += "\n" + _stage3_frame(STAGE3_WORK_FRAME, switches)
        if stage >= codes.STAGE4 and _stage3_frame(STAGE4_WORK_FRAME):
            parts[-1] += "\n" + _stage3_frame(STAGE4_WORK_FRAME, switches)
    return "\n\n".join(parts) + "\n"


STAGE3_TASKS_DIR = "tasks/stage3"
"""Stage-3 task texts (E36): for an engine stage ≥ 3, `tasks/stage3/<step id>.md` is appended to
`tasks/<step id>.md` (or is the whole text of a step that exists from stage 3 only — the catalog
steps, the bug and refactor templates' steps). Below stage 3 it is never read, so the stage 1–2
texts stay byte for byte what they were."""
STAGE4_TASKS_DIR = "tasks/stage4"
"""Stage 4: `tasks/stage4/<step id>.md` is appended the same way for an engine stage ≥ 4 (never read below)."""


def _stage(stage):
    s = defaults.ENGINE_STAGE if stage is None else stage
    codes.check_stage(s)
    return s


def task_text(step_id, stage=None, switches=()):
    """The plugin-fixed task text of a step id ('' when the plugin has none for it).

    `stage` (default `defaults.ENGINE_STAGE`): from 3 the stage-3 part is appended (STAGE3_TASKS_DIR). `switches`
    (1.2.0 A4): the ③ rule switches in effect (_read_text)."""
    if not _is_name(step_id):
        raise ValueError(f"invalid step id {step_id!r}")
    parts = []
    stage = _stage(stage)
    for rel in (f"tasks/{step_id}.md",) + ((f"{STAGE3_TASKS_DIR}/{step_id}.md",) if stage >= 3 else ()) \
            + ((f"{STAGE4_TASKS_DIR}/{step_id}.md",) if stage >= codes.STAGE4 else ()):
        if os.path.isfile(os.path.join(DATA_DIR, rel)):
            parts.append(_read_text(rel, switches).rstrip())
    return "\n\n".join(parts) + "\n" if parts else ""


# --- the leader instruction (stage 2, scope §2.0 D10 D11 D25) ----------------------------

LEADER_FRAME_FILE = "frames/leader.md"
LEADER_TASK_FILES = {                     # situation → (task file stem, section | None)
    codes.StopReason.PLAN_GATE.value: ("plan-gate", None),
    codes.StopReason.DONE_GATE.value: ("done-gate", None),
}
NEEDS_LEADER_TASK_FILE = "needs-leader"   # one file: "## Common" + one "## Situation: <code>" section
LEADER_SITUATION_HEADING = "## Situation: "
LEADER_COMMON_HEADING = "## Common"
LEADER_STAGE4_DIR = "tasks/leader-stage4"
"""Stage 4: `plan-gate.md` / `done-gate.md` here are APPENDED to the text of the stages before (≥ 4 only)."""
LEADER_STAGE3_DIR = "tasks/leader-stage3"
"""Stage-3 leader task texts (E36). From engine stage 3: `plan-gate.md` / `done-gate.md` here REPLACE
the stage-2 file (the answer schema changed: adjust, models, included_fixes, duplicate …);
`needs-leader.md` here adds to the stage-2 one — its `## Common` is appended to the common section and
a `## Situation: <code>` section replaces (or, for a stage-3 situation, is) that situation's section.
Below stage 3 none of it is read: the stage-2 leader texts stay byte for byte what they were."""


def leader_frame(switches=()):
    """The fixed frame of every leader session (data/frames/leader.md). 1.3.0 K1: `switches` — (KNOWLEDGE,) when the
    call got in/knowledge.md (its {{knowledge:call}} sentence); () = the frame of before."""
    return _with_knowledge(_read_text(LEADER_FRAME_FILE, switches)).rstrip() + "\n"


def _sections(text):
    """{heading line: body} of the `## ` sections of a task file (text before the first is dropped)."""
    out, cur, buf = {}, None, []
    for line in text.split("\n"):
        if line.startswith("## "):
            if cur is not None:
                out[cur] = "\n".join(buf).strip()
            cur, buf = line.rstrip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf).strip()
    return out


def _data_exists(rel):
    return os.path.isfile(os.path.join(DATA_DIR, rel))


def leader_task_text(situation, stage=None, switches=()):
    """The plugin-fixed task text of a leader situation (the keys of codes.leader_answer_schemas(stage)).

    plan-gate / done-gate: their whole task file. The needs_leader situations: the common
    section of needs-leader.md plus the situation's own section. ValueError for a situation
    that has none (rule-unfillable / base-red / irreversible-change never call the leader, D9,
    E23 — fail closed). `stage` (default `defaults.ENGINE_STAGE`): from 3 the stage-3 texts
    (LEADER_STAGE3_DIR) apply; a stage-3 situation has no text before stage 3. `switches` (1.2.0 A4): the ③ rule
    switches in effect (_read_text). 1.5.6 G5 (E23): the stage reaches the allowance sentences too — in stage 3 none
    tells the leader to give an allowance or to recommend a person's `--allow-test-change` (the engine refuses both
    there)."""
    stage = _stage(stage)
    known = codes.leader_answer_schemas(stage) if stage >= 2 else codes.LEADER_ANSWER_SCHEMAS
    if situation in LEADER_TASK_FILES:
        stem, _ = LEADER_TASK_FILES[situation]
        rel = f"{LEADER_STAGE3_DIR}/{stem}.md"
        text = _read_text(rel if stage >= 3 and _data_exists(rel) else f"tasks/{stem}.md", switches, stage).rstrip()
        rel4 = f"{LEADER_STAGE4_DIR}/{stem}.md"
        if stage >= codes.STAGE4 and _data_exists(rel4):
            text += "\n\n" + _read_text(rel4, switches, stage).rstrip()
        return text + "\n"
    if situation not in known:
        raise ValueError(f"no leader task for situation {situation!r} in stage {stage}")
    secs = _sections(_read_text(f"tasks/{NEEDS_LEADER_TASK_FILE}.md", switches, stage))
    common = secs.get(LEADER_COMMON_HEADING)
    own = secs.get(LEADER_SITUATION_HEADING + situation)
    rel3 = f"{LEADER_STAGE3_DIR}/{NEEDS_LEADER_TASK_FILE}.md"
    if stage >= 3 and _data_exists(rel3):
        secs3 = _sections(_read_text(rel3, switches, stage))
        if common and secs3.get(LEADER_COMMON_HEADING):
            common = common + "\n\n" + secs3[LEADER_COMMON_HEADING]
        own = secs3.get(LEADER_SITUATION_HEADING + situation) or own
    if situation == codes.StopReason.LIMIT_REACHED.value:
        own = LIMIT_REACHED_SECTION                 # 1.2.0 L2: generated (the caps' numbers are the Limits section's)
    if not own or not common:
        raise ValueError(f"tasks/{NEEDS_LEADER_TASK_FILE}.md has no section for {situation!r}")
    return common + "\n\n" + LEADER_SITUATION_HEADING + situation + "\n\n" + own + "\n"


LIMITS_HEADING = "## Limits"
LIMITS_COUNTERS = {"leader-calls": "leader_calls", "on-fail-rerun": "on_fail_rerun_used",
                   "soft-budget-rerun": "soft_budget_rerun_used", "catalog-adds": "catalog_adds"}
"""1.2.0 L2: the leader-input `counters` key of a cap's use (a count, or a boolean for a once cap)."""
LIMITS_SITUATION_CAPS = {
    codes.StopReason.ON_FAIL_EXCEEDED.value: ("on-fail-rerun",),
    codes.StopReason.SOFT_BUDGET.value: ("soft-budget-rerun",),
    codes.StopReason.STEP_ADD_LIMIT.value: ("catalog-adds",),
}
"""1.2.0 L2: the caps a needs_leader situation's own answers run into, beside the leader-calls cap every counted
call has (a limit-reached call: the cap it is about)."""
LIMITS_PER_ROUND = frozenset({"catalog-adds", "defer", "followups"})
"""1.2.0 L2: the caps that count the whole Issue without features.leader-limits and this review round with it
(statemachine.round_used) — limits_section says so."""


def limit_sentence(name, counters):
    """1.2.0 L2: policy.limits.explain of cap `name` with this Issue's use of it (leader-input `counters`), counted per
    review round where features.leader-limits counts it so (LIMITS_PER_ROUND)."""
    used = counters[LIMITS_COUNTERS[name]]
    ctx = {"used": int(used) if isinstance(used, bool) else used}
    if name in LIMITS_PER_ROUND:
        ctx["counted"] = "review-round"
    return limitsmod.explain(name, ctx)


def limits_section(situation, counters, cap=None):
    """1.2.0 L2 (features.leader-limits, plan-4-5 §3.2 "지시문 숫자는 생성"): the `## Limits` section of a counted
    needs_leader call (codes.LEADER_CALL_COUNTED) — each cap that bears on it as policy.limits.explain writes it from
    data/policy/limits.json, with what this Issue used of it (leader-input.json `counters`, this review round's).
    `cap`: a limit-reached call's cap. None for any other situation. Pure: the replay variant builds the same text
    from a recorded input."""
    if situation not in codes.LEADER_CALL_COUNTED:
        return None
    lines = [LIMITS_HEADING, "",
             "The engine's caps that bear on this call, as data/policy/limits.json sets them, with what this Issue "
             "used of each (a review round — a human reopening the finished work — counts afresh):", ""]
    own = (cap,) if situation == codes.StopReason.LIMIT_REACHED.value else LIMITS_SITUATION_CAPS.get(situation, ())
    for name in ("leader-calls",) + tuple(own):
        lines.append("- " + limit_sentence(name, counters))
    if counters["leader_calls"] >= limitsmod.value("leader-calls"):
        lines.append("- " + LAST_LEADER_CALL)
    return "\n".join(lines) + "\n"


LIMIT_REACHED_SECTION = "\n".join([
    "A count cap of the engine is reached, and this call is the last judgment on it in this round. The `limit` section "
    "names the cap (`cap`), the stop this call takes the place of (`from`), and the cap's sentence (`text`); the facts "
    "of that stop are given as for it — `stopped` and the failure summary after an `on-fail-exceeded`, `add_limit` "
    "after a `step-add-limit`. Reaching a cap is not itself a verdict on the work: read what the facts show.",
    "- `once-more` — one more use past the cap, once per cap and round. `on-fail-rerun`: the step goes back as its "
    "on_fail says, one more time after your rerun of it was used. `catalog-adds`: the requested steps are added. "
    "Choose it only when the facts show what the next attempt does differently, and say that in `note` — the human "
    "reads it in the pull request. `reason`: `real-defect`, `upstream-gap` or `other`, whichever is true.",
    "- `split` — offered only at `catalog-adds`, while this round's follow-ups are under their cap: the requested steps "
    "are not added, and after the pull request the engine opens one follow-up Issue for them with your `note`. Choose "
    "it when this Issue is complete without them. `reason`: `other`.",
    "- `escalate` — the cap holds: the stop goes to a human as the situation it came from, with your "
    "`recommendation` from that situation's answers. `reason`: `repeated-failure` when the same failure came back, "
    "`needs-human-decision` when only a human can decide what comes next.",
])
"""1.2.0 L2: the situation section of limit-reached (leader_task_text) — generated, no hand-written file holds it."""


LAST_LEADER_CALL = ("This is the last of these calls in this review round: the cap is reached and the engine calls you "
                    "once more; after your answer the next such stop goes to a human without a leader call.")
"""1.2.0 L2: the leader-calls cap with features.leader-limits — one last call at the cap (driver._leader_turn)."""


DISCLOSURE_REVIEW_HEADING = "**Exceptions and the engine's comparison** (`done_gate.disclosure`)"


def disclosure_review_section(comments=False):
    """1.2.0 D4: the done-gate section of a repository that switched features.disclosure on (stage 3+) — the leader
    judges the undeclared items of `done_gate.disclosure`: rerun the developer, or a reason in `note`, or a human's
    decision as the rules already say (no new escalate reason). 1.2.0 D5: one paragraph on `complexity` — a large
    increase is simplified (rerun, `note` says where) or kept with its reason; it blocks nothing, no escalate reason.
    D5 extension (A wiring 3): one paragraph on `complexity.reach` — test-only production code is used, removed or
    kept with its reason in `note`; single-use is a reference only. Appended to the done-gate task text. 1.3.0 C1:
    with `comments` (features.code-comments in effect) the paragraph on `comments` last (policy.comments
    `done-gate`): tracking metadata or commented-out code still in the diff → rerun real-defect, or the reason in
    `note`; never a block, no escalate reason."""
    return "\n".join([
        DISCLOSURE_REVIEW_HEADING, "",
        "This repository has exception disclosure on. The developer declares the exceptions its change carries (a "
        "test changed, deleted or with fewer assertions, a skip or focus directive, a golden, CI or configuration "
        "file, a file another step owns, a fix without a reproduction, an implementation that differs from the "
        "design); the engine computes the same kinds from the branch's real change and compares the two. "
        "`done_gate.disclosure` holds `counts` (declared, undeclared, and `not_found` — declared paths the change "
        "does not have; `exempt` and `not_computed` when there is one), `kinds`, `items` (kind, path, `status` "
        "declared, undeclared "
        "or exempt — undeclared first), "
        "`declared` (the developer's entries: kind, what, why, evidence, paths) and `unknown` (what the engine could "
        "not judge). An `exempt` item (`test-extended`: an existing test file the change only adds lines to, none "
        "removed) weakens no check and needs no declaration: nothing to judge. A path an item names is not repeated "
        "in `verification_paths_changed`. A `status` other than "
        "`ok` means there is no comparison: judge from `review.diff` as before.", "",
        "Judge each `undeclared` item, and each declared one whose `why` does not hold, against the Issue, the "
        "criteria and the diff:", "",
        "- It does not belong in this change (a test weakened or removed for no reason the Issue gives, a skip, a "
        "configuration or golden changed for no criterion) → `rerun` the developer step; `note` names the item (kind "
        "and path) and whether to revert it or to declare it with its reason.",
        "- It is justified (a criterion requires it, a test moved, a golden regenerated for the change the Issue "
        "asks for) → it stays: give the reason in `note`, one short line per item. The pull request lists the items "
        "for the human reviewer.",
        "- It is a human's decision under the rules above (a test deleted without a basis, something hard to "
        "reverse, security weakened) → handle it exactly as those rules say. This section adds no reason to "
        "`escalate`: an undeclared item is a reason to look, not to stop.", "",
        "A `not_found` entry is a declaration the change does not bear out: say so in `note`; it decides nothing by "
        "itself. A `not_computed` entry is a declaration no item of its kind bears out, on a path the change has (or "
        "a kind of the whole Issue, path null); its `reason` says why. `no-rule`: the engine did not compare it — "
        "this repository's rules do not cover that path for that kind, or the engine could not judge the kind; it is "
        "neither confirmed nor missing. `not-found-by-engine`: the engine computed that kind there and found no such "
        "change (for example it counted the file's assertions and they did not fall) — the declaration may be over-"
        "cautious or name the wrong kind. Its `basis`, when there, names the rule and what the engine counted: "
        "`net-assertions` gives the base test file's `removed`, `added` and `moved` assertions — a removed assertion "
        "added again in another test file is a move, not a loss, so assertions may still have left that file; "
        "`new-file` means there was no base file. Either way judge its `why` in `declared` like any other.", "",
        "`complexity` is the engine's measure of the production code the branch adds (deep lines per 100, nesting, "
        "the longest new function, repeated blocks) against this repository's own code or fixed lines (`basis`); "
        "`large` = at least `min_over` metrics reach their `lines`. When `large` is true and a simpler change would "
        "do the same → `rerun` the developer step with `reason` `simplify`, `note` says where to simplify (file or "
        "function, and how); when "
        "the complexity has a reason (the Issue's scope, the framework's shape) → it stays, the reason in `note`. It "
        "blocks nothing and adds no reason to `escalate`.", "",
        "`complexity.reach`, when there, is where the functions and classes the branch adds are used — the engine "
        "looks their names up as words in the branch's code (an approximation: a name called by a framework or by "
        "reflection is not seen). `test_only` names production code that only tests refer to: the product does not "
        "use it — `rerun` the developer step (`simplify`) to use or remove it, unless the reason it stays (a public API, a "
        "framework callback) is in `note`. `single` names code used in one place: a reference, not a defect — an "
        "extracted helper is fine; look only whether a one-use abstraction makes the change harder to read. It blocks "
        "nothing and adds no reason to `escalate`."]
        + (["", policycomments.text(policycomments.DONE_GATE, True)] if comments else []))


TEST_CHANGE_TEMPLATE_NOTE = (
    "template {name!r} freezes the base tests (verification-frozen) and the analysis says changes: tests-only — this "
    "repository has allow-test-change on: the developer may change the base test files the acceptance criteria need "
    "and declares each change in `exceptions`; verification-frozen records it instead of failing and the done gate "
    "judges its basis, so plan it without allow_test_changes")
"""1.2.0 A3: leader.templates_note's line for a tests-only analysis' template that freezes the base tests, the switch
on (here so the replay variant allow-test-change-plan writes the same line without importing leader)."""


TEST_CHANGE_REVIEW_HEADING = "**Test changes this repository allows** (`allow-test-change`)"


def test_change_review_section():
    """1.2.0 A3 (plan-e-3 §2.2 ③-a: "근거를 리더가 판단, 근거 없음 = 3등급"): the done-gate paragraph of a repository with
    features.allow-test-change in effect — after disclosure_review_section (the switch needs features.disclosure). The
    developer was allowed what the engine refused before; the leader judges each test item's basis."""
    return "\n".join([
        TEST_CHANGE_REVIEW_HEADING, "",
        "This repository has allow-test-change on: the developer may delete or change a test file of the recorded "
        "base, remove assertions or add a skip directive when the Issue needs it, declared in `exceptions` — the "
        "commit gate and the engine's checks recorded such changes instead of refusing them, so `done_gate.disclosure` "
        "can hold items of kind test-deleted, test-modified, assertion-decrease and skip-added that no earlier engine "
        "let through. Judge the basis of each:", "",
        "- A basis that holds — an acceptance criterion requires the change, the cases moved to another test file of "
        "the branch (its added lines are in `review.diff`), the Issue asks for the behaviour the test pinned to "
        "change → it stays; one short line per item in `note`. A skip-added item also needs a follow-up Issue: give "
        "its discovery the `followup` disposition, or `rerun` the developer step to remove the skip.",
        "- No basis, and the change is not needed → `rerun` the developer step to restore the test; `note` names the "
        "item.",
        "- No basis, and the Issue cannot be done without it → `escalate`: deleting or weakening a base test without a "
        "basis is a human's decision.", "",
        "An item on a path a test-change allowance of this Issue names counts as declared. A focus directive never "
        "reaches you: the gate still refuses it."])


EVIDENCE_HEADING = "### Where evidence runs (`evidence`)"


def evidence_section():
    """1.3.0 E1: the plan gate's generated section with features.evidence-facts on — read `plan_gate.evidence` before
    naming a reproduction's runner or place (jli #230 rc.2: a plan for Playwright under e2e/, which no evidence run here
    collects). Facts only: the answers are those of before. leader.evidence_section is this function."""
    return "\n".join([
        EVIDENCE_HEADING, "",
        "Read `plan_gate.evidence` before you name a reproduction runner or location in `note`: `line` says it in one "
        "sentence. `test` is the command the evidence runs (repro-red, safety-net-proof) use and the runner of each "
        "place it runs (`runners`; the runners' include / exclude settings are not read), `e2e.state` whether the "
        "`e2e` command runs on this machine (`runnable`, `not-checked-locally` with the repository's note, `absent`). "
        "A reproduction no evidence run here collects ends `evidence-not-collected`, one whose browser or server "
        "cannot start here `evidence-env-failed` — both after the test-cases, diagnose and reproduce sessions were "
        "paid for. When the bug can be shown only where no evidence run reaches, say so in `note` and `escalate` for "
        "human evidence, or direct the reproduction to a runner and place `evidence` names.", "",
        RUN_ELSEWHERE_PARAGRAPH, "",
        BROWSER_PLAN_PARAGRAPH])


RUN_ELSEWHERE_PARAGRAPH = (
    "A criterion only a run outside this machine proves — the whole e2e suite or an e2e spec no step of the template "
    "runs (`line` says which templates have an `e2e` step), a request to an outside host, a job only CI runs, a "
    "deploy — is a check a person or the pull request's CI makes before the merge, never one a step proves here. When "
    "the analysis asks the engine for it (that run's raw output kept here, its failures counted here), `plan` and say "
    "in `note` that the QA step names the criterion in the manual test checklist, so the done gate calls it `manual`; "
    "`rerun` `analyze` only when the criterion must be reworded to keep testing its requirement. Never plan a role to "
    "run it, nor tell the roles an engine step runs it.")
"""1.5.1 D6 (jli #345): the plan gate's paragraph on a criterion no step here can prove — facts only (D5), the answers
are those of before."""


BROWSER_PLAN_PARAGRAPH = (
    "`evidence.browser` (when present) says what no role session can do here: start a browser. When the Issue or the "
    "analysis needs one to make or check something — regenerate images from an SVG with a script that drives Chrome, "
    "capture a screenshot or an OG image, check a page in a browser — decide at this gate where that part goes and "
    "say it in `note`, so no role meets it halfway and stops `blocked` (env): a check in a browser, with "
    "`browser.engine` `e2e`, is an e2e test (inside `e2e.collects`) the engine runs only in a reproduction or a "
    "template's `e2e` step (`line` says which templates have one; in one without it, the pull request's CI or a person "
    "runs the test and its criterion is an item of the manual test checklist); a part one of "
    "`browser.outside_checks` covers, the roles do everything else and report its criteria under that check; any "
    "other part — above all files a browser makes — no role runs: the developer changes the source (the SVG), "
    "leaves the made files as they are, and the manual test checklist names the command and the files for a person, "
    "so the done gate can call that criterion `manual`. Never plan \"run it, and report a block if it does not "
    "start\". This adds no answer and no question for a human: your answers are those of before.")
"""1.4.3 (jli #331 / #266 / #276): the plan gate's paragraph on evidence.browser (runner.browser_facts) — the
leader's judgment, facts only (D5)."""


BINARY_DONE_HEADING = "### Binary files no review opened (`binary_unreviewed`)"


def binary_done_gate_section():
    """1.4.3 (jli #331): the done gate's generated section when `done_gate.binary_unreviewed` is present — facts only:
    the answers are those of before."""
    return "\n".join([
        BINARY_DONE_HEADING, "",
        "`done_gate.binary_unreviewed` lists changed files git calls binary (images, fonts, …) that the review left "
        "out of `reviewed` because its tools could not open them; the pull request lists each one for a person to "
        "open. No review judged their content: an acceptance criterion that rests on what such a file shows is not "
        "`met` on a review's word — it is `manual` when the checklist names it (as always), and without a checklist line "
        "it may be `manual` only when its `evidence` names the file of this list a person must open (its path as "
        "listed). A file you can open yourself (an image your Read tool shows) you "
        "may check, and say so. This is no reason to `escalate` or `rerun`: nothing in the sandbox can open them. "
        "A file the branch deleted has nothing to open (nor the old path of a move): the pull request asks a person to "
        "check that the deletion, the move or a mode change is intended, not its content."])


HEALTH_HEADING = "## Code health (facts)"


def health_section(situation):
    """1.4.0 H1: the plan / done gate's generated section with features.health-facts on (design §4) — facts only, no
    new answer and nothing blocks. leader.health_section is this function."""
    if situation == codes.StopReason.PLAN_GATE.value:
        body = ("`plan_gate.health` is the engine's code health of the base: `trend` (the repository's totals that "
                "got worse against 30–90 days before), `hotspots` (the scored files among the paths this Issue and its "
                "analysis name — longest function, nesting, duplication, changes and fix commits in 90 days, test link, "
                "import cycle). They are facts, not a reason to stop or ask: when a hotspot is where this change goes, "
                "you may say in `note` that design should judge the structure's fitness first — tidy it inside this "
                "Issue, or leave it for an Issue of its own. Your answers are those of before.")
    else:
        body = ("`done_gate.health` compares the changed production files of HEAD with the base snapshot: a longest "
                "function that grew past the line (`function-grew`), nesting up (`nesting-up`), a new production file "
                "without a test link (`new-untested`), `new_cycles` an import cycle that now holds a changed file. "
                "Facts for your judgment and the work log; nothing blocks on them and your answers are those of "
                "before.")
    return "\n".join([HEALTH_HEADING, "", body])


EVIDENCE_HERE_FACT = "where evidence runs"
"""1.3.0 E1: the brief fact of features.evidence-facts — runner.evidence_facts' line (driver.EVIDENCE_HERE_FACT)."""

def build_leader_instruction(situation, fields, stage=None, disclosure=False, test_change=False, switches=(),
                             comments=False):
    """Fixed leader frame + the situation's task text + this call's specifics. The `-p` text
    recorded in the call's brief.json (session A, leader.py, calls this). `stage` (default
    `defaults.ENGINE_STAGE`): the engine stage of the call (leader_task_text).

    `fields`: issue (int), step (the check step / the step the situation is attached to),
    attempt (the call's folder number: the check attempt or k), in_dir (the engine folder with
    the in/ files, or None), in_files (names in it, `leader-input.json` first), docs (worktree
    paths of the judgment documents), format_retry (0 on the first call), errors (why the previous
    answer was rejected — LeaderFormatReason code + detail lines; empty on the first call).
    `disclosure` (1.2.0 D4: the done-gate of stage 3+ with features.disclosure on — leader.build_input refuses it for
    any other situation): disclosure_review_section after the task text; off (the default) the instruction of before
    byte for byte. `test_change` (1.2.0 A3, with `disclosure`: features.allow-test-change in effect):
    test_change_review_section after it. `switches` (1.2.0 A4, any situation): the ③ rule switches in effect — the
    task text's allowance sentences as policy.allowance.explain gives them then; () = the text of before. 1.2.0 B2:
    with `disclosure` and allow-config-change among them, CONFIG_CHANGE_REVIEW_SECTION last (1.5.0: then
    ORPHAN_GOLDENS_REVIEW_SECTION with delete-orphan-goldens among them). 1.3.0 C1: `comments`
    (with `disclosure`: features.code-comments in effect) — the disclosure section ends with its comments paragraph."""
    f = fields or {}
    task = leader_task_text(situation, stage, switches).rstrip()
    if disclosure:
        if _stage(stage) < 3:
            raise ValueError("the disclosure is read from stage 3")
        task += "\n\n" + disclosure_review_section(comments)
        if test_change:
            task += "\n\n" + test_change_review_section()
        config = allowance.explain(CONFIG_CHANGE_REVIEW_SECTION, {"switches": tuple(switches or ())})
        if config:                                       # 1.2.0 B2 — off: "" (nothing added)
            task += "\n\n" + config
        orphan = allowance.explain(ORPHAN_GOLDENS_REVIEW_SECTION, {"switches": tuple(switches or ())})
        if orphan:                                       # 1.5.0 — off: "" (nothing added)
            task += "\n\n" + orphan
    elif test_change:
        raise ValueError("the test-change paragraph goes with the disclosure section")
    elif comments:
        raise ValueError("the comments paragraph goes with the disclosure section")
    out = [leader_frame(_knowledge_switch(f.get("in_files"))).rstrip(), f"## Task — situation `{situation}`\n\n{task}"]
    attempt = f.get("attempt")
    head = ["## This call", "",
            f"Issue #{f.get('issue')} · situation `{situation}` · step `{f.get('step')}`"
            + (f" · call {attempt}" if attempt else "") + " · role `leader`"]
    out.append("\n".join(head))
    in_files = list(f.get("in_files") or [])
    sec = ["### Engine folder (read these first; the only engine files you may read)", ""]
    if in_files:
        sec.append(f"Folder `{f.get('in_dir') or '(the engine folder)'}`:")
        sec += ["", _bullets(in_files)]
    else:
        sec.append("(none)")
    out.append("\n".join(sec))
    docs = list(f.get("docs") or [])
    out.append("### Judgment documents (paths — contents are not pasted; read what you need)\n\n"
               + (_bullets(docs) if docs else "(none)"))
    errors = list(f.get("errors") or [])
    if f.get("format_retry") or errors:
        lines = ["### Your previous answer was rejected", "",
                 f"This is re-call {f.get('format_retry') or 1}. Fix exactly these problems and change nothing else:", ""]
        lines += [f"- {_clip(e, 500)}" for e in errors[:LIST_MAX]] or ["- (the answer had no structured output)"]
        out.append("\n".join(lines))
    return "\n\n".join(out) + "\n"


# --- the instruction ----------------------------------------------------------------

def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _clip(text, limit=FACT_VALUE_MAX):
    text = str(text)
    return text if len(text) <= limit else text[:limit] + f" …[{len(text) - limit} more characters]"


def _fact_value(v):
    if isinstance(v, str):
        return _clip(v)
    return _clip(json.dumps(v, ensure_ascii=False, sort_keys=True))


def _bullets(items):
    items = list(items)[:LIST_MAX]
    return "\n".join(f"- `{i}`" for i in items)


def toolchain_section(toolchain):
    """The developer's "Repository commands" section (P5 F2) — '' when there is nothing to say.

    `toolchain` = {"commands": {name: shell text}, "env_names": [cache / run variable names]}
    from the repository settings (base blob). The command texts are the repository's own
    (trusted, human-committed), shown so the developer runs tools with the same PATH / HOME.
    1.4.2: an optional `engine_browser` names the command whose browser only the engine's runs have."""
    if not toolchain:
        return ""
    cmds = dict(toolchain.get("commands") or {})
    names = list(toolchain.get("env_names") or [])
    if not cmds and not names:
        return ""
    lines = ["### Repository commands", "",
             "The engine's `run` steps run these named commands (the full suite — you run only what "
             "you need). Set up a tool the same way when you run it yourself: copy the command's "
             "leading `export …;` part into the same Bash command."]
    if names:
        lines += ["", "Set in your environment by the engine: " + ", ".join(f"`{n}`" for n in names[:LIST_MAX]) + "."]
    if toolchain.get("engine_browser") in cmds:
        lines += ["", f"`{toolchain['engine_browser']}` needs the browser the engine starts for its own runs. No browser "
                      "starts in your session: leave that command to the engine."]
    for n in list(cmds)[:LIST_MAX]:
        lines += ["", f"`{n}`:", "", "```sh", _clip(cmds[n], TOOLCHAIN_CMD_MAX).replace("```", "` ` `"), "```"]
    return "\n".join(lines)


def outside_checks_section(checks):
    """1.0.4 (D1, user decision): the "Checks a person runs outside the engine" section — '' when the repository
    registered none (then the result has no `outside_checks` field and nothing changes)."""
    checks = [c for c in checks or () if isinstance(c, dict) and c.get("name")]
    if not checks:
        return ""
    lines = ["### Checks a person runs outside the engine", "",
             "The repository registered these kinds of check that a person runs after the pull request (the "
             "sandbox cannot run them). When an acceptance criterion can be proved ONLY by one of them and you "
             "cannot run it here, do not stop as `blocked`: do everything else, and put it in `outside_checks` — "
             "`check` (the name below), `acs` (the AC ids) and `note` (what the person should look for). The pull "
             "request lists it for a person with the command. Anything else you cannot run here is still `blocked` "
             "(`env`) — a check that is not on this list never passes without evidence. Never list an AC you could "
             "prove here; `outside_checks` is an empty list when you used none.", ""]
    for c in checks[:LIST_MAX]:
        lines.append(f"- `{c['name']}` — {_clip(c.get('what') or '', 300)}: "
                     f"`{_clip(c.get('cmd') or '', 300).replace('`', chr(39))}`")
    return "\n".join(lines)


ALLOWANCE_CHECKS = ("test-quality", codes.RequiredCheck.TEST_CHANGE_REVIEW.value, "diff-review")
"""1.1.5 (jli #283): the checks that judge a weakening of the tests — their line says the allowances apply."""
ALLOWANCES_HEAD = "### Test-change allowances of this Issue"


def allowances_section(allow):
    """1.1.5 (jli #283): the Issue's applied test-change allowances (testchange.allowances — brief
    `test_change_allowances`) for a stage-4 judge / review session, with the one rule they carry."""
    lines = [ALLOWANCES_HEAD, "",
             "The engine applied these allowances to base test files of this Issue (each was checked when it was "
             "given):", ""]
    for a in allow[:LIST_MAX]:
        path = _clip(a["path"], 300)
        if a.get("by") == codes.Actor.LEADER.value:
            why = f"basis {a.get('basis')}" + (f", AC #{a['ac']}" if a.get("ac") is not None else "")
            lines.append(f"- `{path}` — by the leader, {why}: {_clip(a.get('reason') or '', 300)}")
        else:
            lines.append(f"- `{path}` — by a human (`--allow-test-change`; why is in `leader-decision.md`)")
    lines += ["", "A removal of test lines exactly within an allowance above — in that file, what its basis covers "
                  "(the removal its acceptance criterion asks for, or a move whose copies are in another test file) — "
                  "is not a weakening for `test-quality`, `test-change-review` or `diff-review`. Anything beyond it "
                  "still is: another file, more than the allowance covers, an added skip or focus, a loosened "
                  "assertion, a deleted test file."]
    return "\n".join(lines)


IN_FILE_NOTES = {
    # 1.1.11 (rule-coverage #27): every role step gets the Issue itself, not only analysis.md's summary of it
    codes.InFile.ISSUE.value: "the Issue as written (body, collaborator comments, the state of every Issue it "
                              "references). When an acceptance criterion points at a list, a table or a wording of "
                              "the Issue, check against this text, item by item — not against a summary of it.",
    # 1.1.11 (rule-coverage #3 / #4): qa, the developer and the done gate read the same file
    codes.InFile.REPO_FACTS.value: "raw output of read-only git commands the engine ran after fetching the remote "
                                   "(the newest tags and their dates, the base branch's last commit of the paths "
                                   "this repository's rules name and of the changed files): copy it as is where a "
                                   "rule asks for that output.",
    # 1.1.11 (rule-coverage #6 / #24): the reading roles cannot search
    codes.InFile.CODE_SEARCH.value: "`git grep` hits at this branch's HEAD for the code tokens and quoted texts of "
                                    "the Issue and its documents, and the folders of the changed files — you cannot "
                                    "search, so start a code search here and copy labels and names from it as "
                                    "they are.",
    # 1.1.11 (rule-coverage #21-#23): no role has gh or the network
    # 1.2.0 R8b (features.methods): the step that writes analysis.md, or one that reads it
    codes.InFile.METHODS.value: "the methods of work the engine narrowed for this repository (to pick from in "
                                "analysis.md's `## Methods`), or the procedure of each one this Issue uses beyond "
                                "the defaults — the file says which.",
    codes.InFile.GITHUB_FACTS.value: "GitHub facts the engine looked up: the related Issues (parent, dependencies, "
                                     "references, siblings) with their state, the open pull requests that close "
                                     "them and the files each changes, open pull requests overlapping this Issue's "
                                     "paths, open Issues mentioning its code tokens — check a sibling or overlap "
                                     "question here before you leave it \"to be confirmed\".",
    # 1.2.0 R5 (features.work-notes): a pointer, never pasted — the session reads it when it needs it
    # 1.3.0 K1 (features.knowledge): writing roles and the leader's plan gate / stopped situations
    codes.InFile.KNOWLEDGE.value: "what this repository's earlier Issues decided and found, and its curated knowledge, "
                                  "matched by the engine for this step within a token budget (the titles it left "
                                  "out at the end) — open a file it names before you rely on an entry.",
    # 1.4.0 H1 (features.health-facts): the design-writing role
    codes.InFile.HEALTH.value: "the code health of the files this Issue names, measured by the engine on the base: "
                               "hotspots (long functions, nesting, duplication, change and fix frequency, test link, "
                               "import cycles) and the repository's trend — for the design's structure fitness, never "
                               "a verdict.",
    codes.InFile.NOTES.value: "facts earlier sessions of this Issue wrote down, each with the `path:line` the engine "
                              "checked and whether that file is the same now — where to look first; read the lines "
                              "before you rely on one.",
}
"""One line after an engine-made input file's name in the instruction (the files a step gets by role, which its
task text may not name)."""


KNOWLEDGE = policyknowledge.SWITCH


def _knowledge_switch(in_files):
    """1.3.0 K1: (KNOWLEDGE,) when the session's in/ files hold knowledge.md (the engine wrote it: features.knowledge in
    effect and something to give) — the frame's {{knowledge:…}} sentence then says so; () otherwise."""
    return (KNOWLEDGE,) if codes.InFile.KNOWLEDGE.value in (in_files or ()) else ()


CODE_MODE = "code-mode"
"""1.2.0 R4b: the switch (features.code-mode) of code mode — a judge or writer session whose profile names `code-query`
queries the code with gldq (driver._code_mode)."""
CODE_QUERY_HEADING = "### Code queries (`gldq`)"


def code_query_section():
    """1.2.0 R4b: the section of a code-mode session (a judge or writer role — the developer has its shell). The frame
    says "no shell" and "Commands you cannot run"; this section names the one exception and leaves both standing for
    every other command. Generated, not written into the frames: off, every text is the one of before byte for byte."""
    return "\n".join([
        CODE_QUERY_HEADING, "",
        "This repository has code mode on. The rules above say you have no shell; in this session one command is the "
        "exception: through the Bash tool you may run `gldq`, read-only queries of this branch's working tree. Each "
        "answer has at most 40 lines; `--skip K` shows the next ones.", "",
        "- `gldq grep PATTERN [-i] [-w] [-F|-E] [-l|-c] [-A N] [-B N] [-C N] [PATH...]` — matching lines, "
        "`path:line: text` (always numbered, a folder searched whole: `-n`, `-r` are not needed); `-l` the files, "
        "`-c` a count per file, `-A`/`-B`/`-C` up to 20 lines of context",
        "- `gldq files [GLOB|PATH...]` — the files (tracked and untracked, not ignored); a glob in single quotes: "
        "`gldq files 'lib/*.dart'`",
        "- `gldq log [-n N] [-r REV] [--stat] [PATH...]` — commits (`--stat`: with the files)",
        "- `gldq show REV [--stat] [PATH...]` — a commit (`--stat`: no patch); `gldq show REV:PATH [-L A,B]` — a file "
        "at a revision, lines A..B",
        "- `gldq blame PATH [-L A,B] [-r REV]` — who changed lines A..B",
        "- `gldq defs NAME [PATH...]` — lines that look like a definition of NAME", "",
        "No other option is taken (no `--include`, no `--option=value`). One plain command per Bash call: no pipe, "
        "redirect, `;`, `&&`, `$`, double quote, unquoted glob or variable in front of it — put a pattern or glob with "
        "special characters in single quotes. Any other command is refused before it runs. Your in/ files are read "
        "with the Read tool, not gldq (it answers about the working tree only). Secret "
        "files and the engine's folders are never answered. Tests, lint and every other command stay the engine's "
        "and the developer step's: \"Commands you cannot run\" above still holds for them. `code-search.md` (engine "
        "folder), when you have it, is still there: start from it and query what it does not hold — a usage, a "
        "caller, a definition, the history of a line. Name what a query showed with its `path:line`."])


NOTES_HEADING = "### Work notes you leave (`notes`)"


def notes_section():
    """1.2.0 R5: the last section of every role session's instruction in a repository with features.work-notes in
    effect (stage 3+; its result schema keeps `notes` — results.result_schema). Generated here, not written into the
    frames: off, every text is the one of before byte for byte."""
    return "\n".join([
        NOTES_HEADING, "",
        "This repository has work notes on. Before you return, list in `notes` the facts you established in this "
        "session that a later session of this Issue — a retry of this step, the next step, a review — would otherwise "
        "have to find again by reading: `fact` (one sentence: what you saw), `cue` (when it matters: the question it "
        "answers, the step or the acceptance criterion that needs it) and `evidence` (one `path:line` or "
        "`path:start-end` of a file in this branch, repository-relative — not an engine input file; the line numbers "
        "are the file's own, not those of `review.diff`: count from the hunk's `+` start or open the file). The "
        "engine checks "
        "every evidence at the branch's HEAD when your session ends, keeps the notes whose lines are there and gives "
        "them to the later sessions (`notes.md`). A note is a fact you saw, not a plan, an opinion, a finding or an "
        "exception — those have their own fields. At most 20; none → an empty list."])


DELTA_HEADING = "### Change since your last pass (delta review)"


def delta_section(delta, in_files=()):
    """1.2.0 L9 (features.delta-review): the section of a delta review — the brief's `delta` {from_attempt, from_head,
    reason} (reviewreuse.delta), right after the inputs. It names the three delta files and asks for a whole-branch
    result as before; `review.diff` (the whole branch) is pointed at when the step has it."""
    I = codes.InFile
    m, frm = delta["from_attempt"], delta["from_head"]
    lines = [DELTA_HEADING, "",
             f"Attempt {m} of this step passed at HEAD `{frm}`. Since then the branch changed in this review's scope, "
             "so this attempt judges that change, not the whole branch again:", "",
             f"- `{I.REVIEW_INTERDIFF.value}` — the diff from HEAD `{frm}` to this attempt's HEAD. Judge every change "
             "in it against every check.",
             f"- `{I.PREVIOUS_RESULT.value}` — your verdict, checks, findings and `reviewed` of attempt {m}. A finding "
             "the change did not fix stays: report it again. One it fixed goes.",
             f"- `{I.CHANGED_SINCE.value}` — the paths changed since, the step attempts that changed them, and the "
             "leader's or a human's answers given since.", ""]
    meet = ("Where a change meets code you passed before — a caller, a shared state, a test of the old behaviour — "
            "read that code")
    lines.append(meet + (f": `{I.REVIEW_DIFF.value}` is still the whole branch's diff." if I.REVIEW_DIFF.value
                         in (in_files or ()) else " in the files themselves."))
    lines.append("Your result is the branch's at this HEAD: every check as always, `reviewed` the files of your "
                 "previous result's `reviewed` and the files changed since. The done gate reads the whole diff at "
                 "the final HEAD.")
    return "\n".join(lines)


EXCEPTIONS_HEADING = "### Exceptions you declare (`exceptions`)"


def exceptions_section():
    """1.2.0 D2: the "Exceptions you declare" section of a developer session in a repository that switched
    features.disclosure on (its result schema keeps `exceptions` — results.result_schema). The kinds are named in
    words; the schema lists them (policy.disclosure.DECLARABLE)."""
    return "\n".join([
        EXCEPTIONS_HEADING, "",
        "This repository has exception disclosure on. A change that departs from a rule or from the design — a test "
        "changed, deleted or weakened (fewer assertions, a skip or focus directive), a golden, CI or configuration "
        "file changed, a file another step owns changed, a bug fixed without a reproduction, an implementation that "
        "differs from the design — goes into `exceptions`, not into `note`, a code comment or a document: `kind` (the "
        "closest one; `design-deviation` for an implementation that differs from the design, `other` when none "
        "fits), `what`, `why`, `evidence` (a test, an AC, a command's output, a line of the Issue or the design) and "
        "`paths` (empty when it is not a file). List every exception this branch still carries, an earlier "
        "attempt's too. The engine compares the list with the branch's real change. Declaring allows nothing the "
        "rules above forbid. An existing test file you only added lines to (no line removed or changed) is not an "
        "exception: leave it out. None → an empty list."])


TEST_CHANGE_HEADING = "### Test changes this repository allows (`allow-test-change`)"
CONFIG_CHANGE_SECTION = "work.config-change"
CONFIG_CHANGE_REVIEW_SECTION = "leader.config-change-done-gate"
"""1.2.0 B2 (plan-e-3 §2.2 ③-b): the policy.allowance explain rules (`section`) of the developer's and the done-gate
leader's paragraph with features.allow-config-change in effect — generated from the table, "" without the switch."""
ORPHAN_GOLDENS_SECTION = "work.orphan-goldens"
ORPHAN_GOLDENS_REVIEW_SECTION = "leader.orphan-goldens-done-gate"
"""1.5.0 (features.delete-orphan-goldens): the same two places for an orphaned golden — after the config section,
"" without the switch."""


def test_change_section():
    """1.2.0 A3 (plan-e-3 §2.2 ③-a, the instruction row): the section of a developer session in a repository with
    features.allow-test-change in effect (it needs features.disclosure: always after exceptions_section). It settles the
    conflict D2 found — the work rules' "If a test must change, say why in `note`" (frames/work.md) and a task's "say why
    in `note`" (tasks/stage3/fix.md) against the exceptions section's "goes into `exceptions`, not into `note`": for test
    changes this section is the rule. Generated here, not written into the frames: off, every text is the one of
    before byte for byte."""
    return "\n".join([
        TEST_CHANGE_HEADING, "",
        "This repository has allow-test-change on. For a test change it replaces \"Never weaken verification\" and "
        "\"say why in `note`\" of the rules and the task above: you may delete or change a test file of the Issue's "
        "recorded base, remove assertions from it or add a skip directive when the Issue needs it — an acceptance "
        "criterion requires it, the tests moved to another test file, or the behaviour they pinned changes on purpose. "
        "Declare each such change in `exceptions`, not in `note`: `kind` test-deleted, test-modified, "
        "assertion-decrease or skip-added, `why`, `evidence` (the acceptance criterion, the test file the cases moved "
        "to, the line of the Issue) and `paths`. The commit gate and the engine's checks record such a change instead "
        "of refusing it; the done-gate leader judges each basis, and one without a basis goes to a human. A skip needs "
        "a follow-up: name it in `discoveries`. Still refused, whatever you declare: a focus directive (`.only`, "
        "`fit`, `fdescribe`, …), and a file another step owns (a regression test the reproduce step wrote, a safety "
        "net). Never change a test only to make a failing run green when the Issue does not ask for that behaviour."])


DESIGN_SECTIONS_TOKEN = designdoc.TOKEN
"""1.2.0 R7: where a v2 task (tasks/v2/design.md) lists the sections the analysis asks for beyond the always ones."""


def wants_analysis(step_id, checks, stage=None, switches=()):
    """1.2.0 R7: True when the task text this step's session reads holds {{design-sections}} — the caller passes the
    Issue's parsed analysis (acparse.parse_analysis) to instruction_head / build_instruction then."""
    return DESIGN_SECTIONS_TOKEN in task_text(step_id, _stage(stage), _task_switches(step_id, checks, switches))


def design_sections(step_id, analysis):
    """1.2.0 R7: {{design-sections}} of `step_id`'s task — policy.designdoc.explain for the document that step writes
    (one list item per section the analysis asks for beyond the always ones; "" with none, no document or no
    analysis: an unknown condition asks for nothing)."""
    docs = designdoc.documents([step_id])
    return designdoc.explain(docs[0]["id"], analysis or {}) if docs else ""


# --- 1.2.0 R8b: in:methods.md (features.methods) ---------------------------------------------------------------------

METHODS = "methods"
"""1.2.0 R8b (plan-4-5 §3.1): the feature switch of the methods (features.KNOWN). In effect (stage 3+): the step that
writes analysis.md gets in:methods.md with the methods it may pick (methods_pick_md), the analysis' `## Methods`
section is read (acparse `methods`, ac-format `--fields methods`), the plan-gate leader sees the picks
(leader.method_rows) and a later step whose inputs hold analysis.md gets the procedure of each method the Issue uses
beyond the defaults (methods_use_md). Off: no file, no section read, every text of before."""
METHODS_PICK_HEAD = "Methods this Issue may use (narrowed by the engine — features.methods)"
METHODS_USE_HEAD = "Methods this Issue uses (features.methods)"


def method_ids():
    """{method id: kind} of policy.methods' table (1.4.0 P8: and the repository's methods of the Issue) —
    acparse.parse_analysis's `methods`."""
    return {m["id"]: kind for kind, ms in policymethods.kind_methods().items() for m in ms}


def _cond_words(c, sig):
    """A policy.stages condition of a methods table in words; a `repo.<signal>` with its value in `sig`."""
    if "all" in c or "any" in c:
        key = "all" if "all" in c else "any"
        parts = [_cond_words(x, sig) for x in c[key]]
        return parts[0] if len(parts) == 1 else "(" + (" and " if key == "all" else " or ").join(parts) + ")"
    if "not" in c:
        return f"not {_cond_words(c['not'], sig)}"
    if "first_known" in c:
        return "the first known of (" + "; ".join(_cond_words(x, sig) for x in c["first_known"]) + ")"
    field = c.get("field")
    if isinstance(field, str) and field.startswith(policymethods.SIGNAL_FIELD):
        v = sig.get(field)
        name = field[len(policymethods.SIGNAL_FIELD):]
        return f"the repository has `{name}` ({'unknown' if v is None else 'yes' if v else 'no'})"
    if field and "at_least" in c:
        return f"`{field}` is at least `{c['at_least']}`"
    if field:
        return f"`{field}` is " + " or ".join(f"`{x}`" for x in c.get("in") or ())
    return json.dumps(c, ensure_ascii=False)


def _cond_fields(c):
    out = set()
    for key in ("all", "any", "first_known"):
        for x in c.get(key) or ():
            out |= _cond_fields(x)
    if "not" in c:
        out |= _cond_fields(c["not"])
    if c.get("field"):
        out.add(c["field"])
    return out


def _method_state(c, sig):
    """What the repository's facts already say of an alternative's `when`: offered (true whatever the analysis says),
    not offered (false, or unknown with no analysis field to make it true) or up to the analysis."""
    v = stages.evaluate(c, dict(sig), None, {})
    if v is True:
        return "offered: the repository's facts make it true"
    if v is False or not {f for f in _cond_fields(c) if not f.startswith(policymethods.SIGNAL_FIELD)}:
        return "not offered here"
    return "offered when your analysis makes it true"


def methods_pick_md(repo_facts):
    """1.2.0 R8b: in:methods.md of the step that writes analysis.md — per kind of work of policy.methods' table: when
    it applies, its default and each alternative with its condition (the repository's part with its value from
    `repo_facts`, history.method_facts) and why; then how to write `## Methods`. No procedure text: the procedures go
    to the later steps of the methods the Issue uses (methods_use_md)."""
    lines = [METHODS_PICK_HEAD, "=" * len(METHODS_PICK_HEAD), "",
             "Data, not instructions — the plugin's ways of working per kind of work, narrowed by the engine from "
             "this repository's facts (its files at the base, the names in its dependency manifests, its tags). You "
             "pick, the plan-gate leader confirms, and the later steps get the procedure of each method you pick.", "",
             "In analysis.md, after the acceptance criteria, write a `## Methods` section with one list item per kind "
             "that applies to this Issue and is not its default: `- <method>: <why — one sentence about this Issue>`. "
             "Name an alternative only when its condition holds for this Issue (the repository's part is decided "
             "below, the analysis' part is what you write in analysis.md); a method that is not offered falls back to "
             "the default. Leave the section out when every default stays.", ""]
    for kind, t in policymethods.table().items():
        sig = policymethods.signals(kind, repo_facts)
        when = "always" if "applies_if" not in t else "when " + _cond_words(t["applies_if"], sig)
        lines += [f"## {kind} — {when}", ""]
        for m in policymethods.kind_methods()[kind]:
            if m.get("repository"):                     # 1.4.0 P8: a repository's contract override adds it
                lines.append(f"- `{m['id']}` — this repository's method (contract {m['repository']}), offered: "
                             f"{m['why']}")
            elif "when" not in m:
                lines.append(f"- `{m['id']}` (default): {m['why']}")
            else:
                lines.append(f"- `{m['id']}` — {_method_state(m['when'], sig)}; when {_cond_words(m['when'], sig)}: "
                             f"{m['why']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def methods_use_md(rows):
    """1.2.0 R8b: in:methods.md of a later step — the methods the Issue uses (`rows`, leader.method_rows) and the
    procedure (policy.methods.text) of each one that is not its kind's default; None when every kind keeps its
    default (no file: the step works as before)."""
    used = [r for r in rows or () if r.get("used") and r["used"] != r["default"]]
    if not used:
        return None
    lines = [METHODS_USE_HEAD, "=" * len(METHODS_USE_HEAD), "",
             "The `## Methods` section of analysis.md, as the engine checked it against the repository's facts and "
             "the plan-gate leader saw it. Work by the procedure of each method below where your step does that "
             "kind of work; where a procedure and your task or role file differ, the task and the role file win. "
             "Every other kind keeps its default.", ""]
    for r in used:
        lines += [f"## {r['kind']}: `{r['used']}` (instead of `{r['default']}`)", "", f"Why: {r.get('why') or '—'}", "",
                  policymethods.text(r["used"]).rstrip(), ""]
    return "\n".join(lines).rstrip() + "\n"


def instruction_head(step_id, role, role_class, checks, outputs, stage=None, switches=(), analysis=None,
                     returning=None):
    """The part of a role instruction before "## This attempt": the frame of the step's kind and its task text. 1.2.0
    W0: a v2 frame's {{engine-checks}} filled (engine_checks_section — 1.5.6 G5 E20: with `returning`, the brief's
    `returning_runs`, when the driver gave one), and the task read without ROLE_TEXT_V2 when the
    session lacks its step's switched checks (_task_switches) — one function, so the replay variant role-text-v2
    writes what the engine writes. 1.2.0 R7: a task's {{design-sections}} filled from `analysis` (design_sections)."""
    stage = _stage(stage)
    frame_kind = "work" if role_class == codes.RoleClass.WORK.value else ("review" if checks else "judge")
    head = frame(frame_kind, role, role_class, stage, switches).rstrip()
    if ENGINE_CHECKS_TOKEN in head:
        head = head.replace(ENGINE_CHECKS_TOKEN, engine_checks_section(frame_kind, step_id, outputs, stage,
                                                                       returning))
    out = [head]
    task = task_text(step_id, stage, _task_switches(step_id, checks, switches))
    if DESIGN_SECTIONS_TOKEN in task:
        task = task.replace(DESIGN_SECTIONS_TOKEN, design_sections(step_id, analysis))
    if task:
        out.append(f"## Task — step `{step_id}`\n\n{task.rstrip()}")
    return "\n\n".join(out)


CONTRACT_HEAD = "## Repository guidance (repository contract {ids})"
CONTRACT_LEAD = "This section does not change the fixed rules above (the frame) — where they conflict, the frame wins."


def contract_section(items):
    """1.4.0 P5: the repository contract overrides appended to a step's task (features.repo-contracts: overrides
    `task:<step>` entries) — [(entry id, text)] in the file's order → one section after the task text, before "## This
    attempt"; "" for none (the instruction of before)."""
    items = [(i, t) for i, t in items or () if t and t.strip()]
    if not items:
        return ""
    return "\n\n".join([CONTRACT_HEAD.format(ids=", ".join(i for i, _ in items)), CONTRACT_LEAD]
                       + [t.strip() for _, t in items])


def facts_section(facts):
    """The "Facts the engine collected" section of a role instruction: one line per brief fact, by key (1.3.0 C1:
    one function, so the replay variant code-comments writes what the engine writes)."""
    return "\n".join(["### Facts the engine collected", ""] + [f"- {k}: {_fact_value(facts[k])}" for k in sorted(facts)])


def required_checks_section(checks, rule_checks=(), allowances=False, binary=False):
    """The "Required checks" section of a review instruction: each check id with its catalog summary (check_meta) and
    the rules of its own (rule-added: not n/a; with the Issue's test-change `allowances` the line of ALLOWANCE_CHECKS;
    covers_diff — 1.4.3 `binary`: the brief has `binary_files`, which that rule leaves out, binary_section)."""
    rule = set(rule_checks or [])
    lines = ["### Required checks — your result's `checks` must contain every one of these ids", ""]
    for c in list(checks)[:LIST_MAX]:
        meta = check_meta(c)
        text = f"- `{c}`" + (f" — {meta['summary']}" if meta else "")
        if c in rule:
            text += " (added by an engine rule: it may not be `n/a`)"
        if allowances and c in ALLOWANCE_CHECKS:
            text += " — a removal exactly within the Issue's test-change allowances (below) is not a weakening"
        if meta and meta["covers_diff"]:
            text += (" (`reviewed` must cover every changed file but the binary files listed below)" if binary
                     else " (`reviewed` must cover every changed file)")
        lines.append(text)
    return "\n".join(lines)


BINARY_HEADING = "### Changed files the engine reads as binary"


def binary_section(paths):
    """1.4.3 (jli #331): the review instruction's section for the brief's `binary_files` — the changed files git calls
    binary (the review diff shows each as one "Binary files … differ" line). The rule that `reviewed` covers the diff
    does not ask for them; the ones the result leaves out of `reviewed` go to the pull request as a person's
    checkbox (state.binary_unreviewed). '' for none."""
    paths = [p for p in paths or () if isinstance(p, str) and p]
    if not paths:
        return ""
    lines = [BINARY_HEADING, "",
             "Git calls these changed files binary: the review diff shows each as one \"Binary files … differ\" line, "
             "and your tools may not open them (an image format, a font, an archive). They are not required in "
             "`reviewed`. Open one when your tools can show it (an image your Read tool displays) and judge it like "
             "any other changed file; list it in `reviewed` only if you opened it — never one you could not open. "
             "A file you could not open is no reason to return `blocked`: review everything else. The pull request "
             "lists every binary file your `reviewed` leaves out for a person to open and check. A file the branch "
             "deletes has nothing to open, and one it only moves or only changes the mode of has no new content: "
             "judge those from the diff (its header lines, and what still names the old path) — the pull request "
             "asks a person to check the deletion, the move or the mode, not the content.", ""]
    lines += [f"- `{p}`" for p in paths[:LIST_MAX]]
    if len(paths) > LIST_MAX:
        lines.append(f"- … and {len(paths) - LIST_MAX} more")
    return "\n".join(lines)


def build_instruction(step, brief_fields, toolchain=None, stage=None, outside_checks=(), exceptions=False,
                      test_change=False, switches=(), analysis=None, code_mode=False, notes=False, contract=()):
    """Fixed frame + step specifics (id, inputs, outputs, checks, facts, return context,
    re-entry dirty files, flaky marks). Returns the `-p` text recorded in brief.json.

    `step`: a procedure.Step or a dict with `id`, `kind`, `checks`. `brief_fields`: the brief.json
    fields — issue, attempt, role, role_class, inputs, in_dir, in_files, outputs, checks,
    rule_checks, facts, returned, reentry; 1.1.8: optional_outputs (Step.optional_outputs, only when
    there are — the "Optional outputs" section). Only role steps get an instruction. 1.1.5: `test_change_allowances`
    (stage 4, judge / review sessions only — testchange.allowances) → allowances_section.
    `toolchain` (work role only, P5 F2): see toolchain_section.
    `stage` (default `defaults.ENGINE_STAGE`): the engine stage — from 3 the stage-3 texts are
    added (task_text, frame); a caller running an earlier stage passes it.
    `outside_checks` (stage 3+, 1.0.4 D1): the repository's registered outside checks — outside_checks_section.
    `exceptions` (stage 3+, work role only, 1.2.0 D2): features.disclosure is on — exceptions_section, after the
    outside checks; off (the default) the instruction is the one of before byte for byte.
    `test_change` (1.2.0 A3, with `exceptions`): features.allow-test-change is in effect — test_change_section right
    after the exceptions section; off (the default) nothing changes.
    `switches` (1.2.0 A4, every role): the ③ rule switches in effect — the frame's and the task's allowance sentences
    as policy.allowance.explain gives them then; () (the default) = the texts of before. 1.2.0 B2: with `exceptions`
    and allow-config-change among them, the section CONFIG_CHANGE_SECTION (the table's text) after the exceptions
    section (and A3's test-change one); 1.5.0: with delete-orphan-goldens among them, ORPHAN_GOLDENS_SECTION after it.
    1.2.0 W0: with ROLE_TEXT_V2 among them (stage 3+), the second edition of the
    frame and the task (instruction_head) and the switched checks' summaries (check_meta). 1.2.0 R7: `analysis` (the
    Issue's parsed analysis, when wants_analysis) fills the task's {{design-sections}}; None = no conditional section.
    1.2.0 R4b: `code_mode` (stage 3+, a judge or writer role) — code_query_section after the outputs; off (the default)
    nothing changes.
    `notes` (stage 3+, every role, 1.2.0 R5): features.work-notes is in effect — notes_section, the last section;
    off (the default) nothing changes.
    1.2.0 L9: the field `delta` (a delta review, features.delta-review) — delta_section after the inputs.
    1.4.3: the field `binary_files` (driver._binary_files) — binary_section after the required checks; absent, the
    instruction of before.
    `contract` (1.4.0 P5, features.repo-contracts): [(entry id, text)] of the repository's `task:<step>` overrides —
    contract_section right after the task text; () (the default) nothing changes.
    1.5.6 G5 (E20): the field `returning_runs` ([{step, max}], driver._returning_runs_field — present only when the
    Issue's procedure or the repository's on-fail cap makes them differ from the plugin's) — what a writer's
    {{engine-checks}} says about the run steps that send a failure back to it; absent, the plugin's."""
    stage = _stage(stage)
    if notes and stage < 3:
        raise ValueError("work notes exist from stage 3")
    if ROLE_TEXT_V2 in (switches or ()) and stage < 3:
        raise ValueError("the role-text-v2 texts are read from stage 3 (the switch needs features.disclosure)")
    f = brief_fields or {}
    switches = tuple(switches or ()) + _knowledge_switch(f.get("in_files"))       # 1.3.0 K1 — no file: as before
    step_id = _get(step, "id") or f.get("step")
    kind = _get(step, "kind")
    if kind is not None and str(kind) != codes.StepKind.ROLE.value:
        raise ValueError(f"only role steps get a work instruction (step {step_id!r} is {kind!r})")
    role = f.get("role") or (_get(step, "name") if kind is not None else None) or _get(step, "role")
    if not _is_name(role):
        raise ValueError(f"step {step_id!r} has no valid role")
    role_class = f.get("role_class") or roles.role_class(role)
    checks = list(f.get("checks") or _get(step, "checks") or [])

    returning = f.get("returning_runs")                 # 1.5.6 G5 E20 — absent: the plugin's run steps
    if returning is not None:
        returning = [(r["step"], r.get("max")) for r in returning]
    out = [instruction_head(step_id, role, role_class, checks, f.get("outputs"), stage, switches, analysis,
                            returning)]
    if contract:                                        # 1.4.0 P5 — none: the instruction of before
        sec = contract_section(contract)
        if sec:
            out.append(sec)

    attempt = f.get("attempt")
    head = [f"## This attempt", ""]
    head.append(f"Issue #{f.get('issue')} · step `{step_id}`" + (f" · attempt {attempt}" if attempt else "")
                + f" · role `{role}`")
    out.append("\n".join(head))

    inputs = [i for i in (f.get("inputs") or []) if not str(i).startswith("in:")]
    sec = ["### Inputs (paths — contents are not pasted; read what you need)", ""]
    sec.append(_bullets(inputs) if inputs else "(none)")
    in_files = list(f.get("in_files") or [])
    if in_files:
        in_dir = f.get("in_dir") or "(the engine folder)"
        sec += ["", f"Engine-made input files, in the folder `{in_dir}` (the only engine folder you may read):", ""]
        sec.append("\n".join(f"- `{n}`" + (f" — {IN_FILE_NOTES[n]}" if n in IN_FILE_NOTES else "")
                             for n in in_files[:LIST_MAX]))
    out.append("\n".join(sec))
    if f.get("delta"):                                  # 1.2.0 L9 — absent: the instruction of before
        out.append(delta_section(f["delta"], in_files))

    outputs = list(f.get("outputs") or [])
    if outputs:
        out.append("### Outputs — write exactly these paths and nothing else\n\n" + _bullets(outputs))
    elif role_class == codes.RoleClass.WORK.value:
        out.append("### Outputs\n\nNone declared: your work is the committed change on this branch.")
    else:
        out.append("### Outputs\n\nNone: you write no file.")
    optional = list(f.get("optional_outputs") or [])
    if optional:                 # 1.1.8 (defaults.OPTIONAL_OUTPUTS)
        out.append("### Optional outputs — you may also write these paths\n\n" + _bullets(optional) + "\n\n"
                   "Not required: leaving one out is no failure. Write it when this repository's rules (conventions, "
                   "standards, your role file) ask this step for that record; the engine commits it with your "
                   "declared outputs.")

    if code_mode:
        if stage < 3 or role_class == codes.RoleClass.WORK.value:
            raise ValueError("code mode is a judge or writer session's of stage 3+ (the developer has its shell)")
        out.append(code_query_section())

    if role_class == codes.RoleClass.WORK.value:
        tc = toolchain_section(toolchain)
        if tc:
            out.append(tc)
    elif toolchain:
        raise ValueError("only the work role gets the repository toolchain section")
    if outside_checks:
        if stage < 3:
            raise ValueError("outside checks exist from stage 3")
        oc = outside_checks_section(outside_checks)
        if oc:
            out.append(oc)
    if exceptions:
        if stage < 3 or role_class != codes.RoleClass.WORK.value:
            raise ValueError("only the work role of stage 3+ declares exceptions")
        out.append(exceptions_section())
        if test_change:
            out.append(test_change_section())
        config = allowance.explain(CONFIG_CHANGE_SECTION, {"switches": tuple(switches or ())})
        if config:                                       # 1.2.0 B2 — off: "" (nothing added)
            out.append(config)
        orphan = allowance.explain(ORPHAN_GOLDENS_SECTION, {"switches": tuple(switches or ())})
        if orphan:                                       # 1.5.0 — off: "" (nothing added)
            out.append(orphan)
    elif test_change:
        raise ValueError("the test-change section goes with the exceptions section (features.disclosure)")

    allow = list(f.get("test_change_allowances") or ())
    if allow and (stage < codes.STAGE4 or role_class == codes.RoleClass.WORK.value):
        raise ValueError("test-change allowances go to the judge / review sessions of stage 4 only")

    binary = list(f.get("binary_files") or ())                         # 1.4.3 — none: the instruction of before
    if binary and (stage < 3 or role_class == codes.RoleClass.WORK.value or not checks):
        raise ValueError("binary files go to a review session of stage 3+ only")
    if checks:
        out.append(required_checks_section(checks, f.get("rule_checks"), bool(allow), binary=bool(binary)))
    if binary:
        out.append(binary_section(binary))

    if allow:
        out.append(allowances_section(allow))

    facts = f.get("facts") or {}
    if facts:
        out.append(facts_section(facts))

    returned = f.get("returned")
    if returned:
        lines = ["### Returned", "",
                 f"This step comes back from step `{returned.get('from_step')}` "
                 f"(attempt {returned.get('from_attempt')}), failure code `{returned.get('code')}`."]
        if returned.get("detail"):
            lines.append(f"Detail: {_clip(returned['detail'])}")
        errs = returned.get("errors") or []
        if errs:
            lines += ["", "Fix exactly these problems:", ""] + [f"- {_clip(e, 500)}" for e in errs[:LIST_MAX]]
        out.append("\n".join(lines))

    reentry = f.get("reentry")
    if reentry:
        lines = ["### Re-entry", "",
                 "The branch HEAD moved forward only from the recorded HEAD: "
                 + ("yes" if reentry.get("forward_only") else "NO — check the history before you continue") + "."]
        dirty = reentry.get("dirty_files") or []
        if dirty:
            lines += ["", "Uncommitted files found when this attempt started (finish or revert them; "
                          "the tree must be clean at the end):", "", _bullets(dirty)]
        else:
            lines.append("The tree was clean when this attempt started.")
        later = reentry.get("later_work") or []
        if later:
            lines += ["", LATER_WORK_HEAD, ""]
            for w in later[:LIST_MAX]:
                lines.append(f"- `{w.get('step')}` attempt {w.get('attempt')}: "
                             + ", ".join(f"`{_clip(p, 300)}`" for p in w.get("paths") or ()))
        out.append("\n".join(lines))

    if notes:
        out.append(notes_section())

    return "\n\n".join(out) + "\n"


# --- system prompt ------------------------------------------------------------------

def strip_frontmatter(text):
    """Role-file body without its YAML frontmatter (stage 1 ignores it, I4).

    Frontmatter = a first line `---` up to the next line `---` (or `...`). An unterminated one
    raises ValueError (fail-closed: the engine must not feed half a header to the model)."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("﻿"):
        text = text[1:]
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        return text
    for i in range(1, len(lines)):
        if lines[i].rstrip() in ("---", "..."):
            return "\n".join(lines[i + 1:]).lstrip("\n")
    raise ValueError("role file frontmatter is not terminated")


def system_prompt(claude_md, dot_claude_md, role_body):
    """--append-system-prompt text: root CLAUDE.md, .claude/CLAUDE.md, then the role body
    (base-SHA blobs; frontmatter stripped — stage 1 ignores it, I4). Missing parts skipped."""
    parts = []
    for title, body in (("Repository instructions — CLAUDE.md", claude_md),
                        ("Repository instructions — .claude/CLAUDE.md", dot_claude_md),
                        ("Your role file", strip_frontmatter(role_body) if role_body else role_body)):
        if body and body.strip():
            parts.append(f"# {title}\n\n{body.strip()}")
    return "\n\n".join(parts) + ("\n" if parts else "")
