"""P2-0 contracts: schema files, examples, enum ↔ schema sync, render fixtures, module boundaries.

These tests keep the parallel sessions (README "Parallel sessions") from drifting apart:
a session that changes a contract changes the schema, codes.py, the examples and the
fixtures together, or these tests fail.
"""

import ast
import copy
import json
import os
import sys
import unittest

from gxengine import codes, defaults, render, roles, tune
from gxengine import schema as S

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ENGINE, "gxengine")
FIX = os.path.join(ENGINE, "tests", "fixtures")


def load(*parts):
    with open(os.path.join(FIX, *parts), encoding="utf-8") as f:
        return json.load(f)


def enum_at(schema, *path):
    node = schema
    for p in path:
        node = node[p]
    return node["enum"]


LEADER_ANSWER_NAMES = ("leader-answer", "leader-answer-plan-gate", "leader-answer-done-gate", "leader-answer-new-comment")
S3_LEADER_ANSWER_NAMES = ("leader-answer-s3", "leader-answer-plan-gate-s3", "leader-answer-done-gate-s3",
                          "leader-answer-step-removal", "leader-answer-pr-review")
S3_RESULT_NAMES = ("result-work-s3", "result-review-s3")
TRIAGE_NAMES = ("triage-opinion", "leader-answer-triage")                            # 1.2.0 TR3
INTEGRATION_NAMES = ("integration-review",)                                          # 1.1.0 E5
TEMPLATE_NAMES = (LEADER_ANSWER_NAMES + S3_LEADER_ANSWER_NAMES + S3_RESULT_NAMES + TRIAGE_NAMES
                  + INTEGRATION_NAMES)                                                # enum templates


def filled(name, fill):
    """An enum template (leader answers, stage-3 results) with its tokens filled."""
    return S.fill_enums(S.load_schema(name), fill)


class SchemaFiles(unittest.TestCase):
    EXPECTED = {"brief", "facts", "log-line", "procedure", "repo-config", "result-review", "result-work", "state", "template",
                "leader-input", "catalog", *TEMPLATE_NAMES,
                # stage 4 (V1)
                "sprint-state", "sprint-log-line", "base-green", "init-decisions", "mutations", "mutation-record",
                # readiness R1
                "incident", "fixed-defects",
                # 1.2.0 TR4
                "triage-meeting",
                # 1.2.0 EV2
                "digest-line",
                # 1.1.0 E4
                "epic-state", "epic-log-line",
                # 1.1.0 E5 (integration-review is an enum template)
                "leader-answer-integration",
                # 1.2.0 S2
                "step-contract",
                # 1.2.0 S3
                "artifacts",
                # 1.2.0 D1
                "disclosure",
                # 1.2.0 M7
                "fitness",
                # 1.2.0 M10a
                "evalset-case", "evalset-result",
                # 1.2.0 E3
                "evolve-proposal",
                # 1.2.0 R1
                "role-profile",
                # 1.2.0 R5
                "work-notes",
                # 1.3.0 D1 (tools/gen_feed_schemas.py)
                "feed-v1-envelope", "feed-v1-snapshot", "feed-v1-issue", "feed-v1-review", "feed-v1-sprint",
                # 1.3.0 L2: the local model's answers
                "llm-issue-story", "llm-run-failure-kind",
                # 1.3.0 L3: the machine settings, a call line, a cache entry
                "llm-config", "llm-call", "llm-cache",
                # 1.3.0 L7
                "llm-stop-class-hint",
                # 1.3.0 L8
                "llm-review-item-kind",
                # 1.3.0 L9
                "llm-sprint-story",
                # 1.3.0 K1
                "knowledge-item", "knowledge-edge", "knowledge-search-result",
                # 1.3.0 E2
                "human-evidence",
                # 1.4.0 P1
                "contract-override",
                # 1.4.0 G1
                "goals-v1", "watch-finding",
                # 1.4.0 F1-4
                "flow-state", "flow-log-line",
                # 1.4.0 H1
                "health-snapshot",
                # 1.5.0 item 1
                "flow-tune-line",
                # 1.5.6 G7
                "flow-aftercare",
                # 1.5.7 B
                "board-cards"}

    def test_every_schema_present_and_keyword_checked(self):
        self.assertEqual(set(S.schema_names()), self.EXPECTED)
        for name in S.schema_names():
            with self.subTest(name=name):
                sch = S.load_schema(name)
                self.assertEqual(sch["$schema"], "https://json-schema.org/draft/2020-12/schema")

    def test_every_example_is_valid(self):
        for name in self.EXPECTED:
            with self.subTest(name=name):
                ex = load("contracts", f"{name}.example.json")
                if name in TEMPLATE_NAMES:      # enum templates: the example carries its fill
                    S.validate(ex["answer"], filled(name, ex["fill"]))
                else:
                    S.validate(ex, name)

    def test_extra_examples_are_valid(self):
        """<schema>.<variant>.example.json (e.g. state.stage2) — every file in contracts/ is checked."""
        names = os.listdir(os.path.join(FIX, "contracts"))
        for f in names:
            with self.subTest(f=f):
                self.assertTrue(f.endswith(".example.json"), f)
                base = f[: -len(".example.json")].split(".")[0]
                self.assertIn(base, self.EXPECTED)
                if "." in f[: -len(".example.json")]:
                    S.validate(load("contracts", f), base)


class Negative(unittest.TestCase):
    """Things the grammar must refuse (§4, §4.3, §6.2)."""

    def proc(self):
        return load("contracts", "procedure.example.json")

    def assertInvalid(self, obj, name):
        self.assertFalse(S.is_valid(obj, name), f"{name} accepted: {json.dumps(obj)[:200]}")

    def test_procedure_refuses_when_loops_variables(self):
        for extra in ({"when": "ui"}, {"loop": 2}, {"vars": {}}, {"model": "opus"}, {"note": "why"}):
            p = self.proc()
            p["steps"][3].update(extra)
            with self.subTest(extra=extra):
                self.assertInvalid(p, "procedure")

    def test_procedure_refuses_command_strings(self):
        p = self.proc()
        p["steps"][1]["run"] = "pnpm test -- --ci"
        self.assertInvalid(p, "procedure")
        p = self.proc()
        p["steps"][3]["outputs"] = ["docs/a.md; rm -rf /"]
        self.assertInvalid(p, "procedure")

    def test_procedure_refuses_two_kinds_and_bad_paths(self):
        p = self.proc()
        p["steps"][3]["run"] = "test"           # role + run
        self.assertInvalid(p, "procedure")
        for bad in ("/etc/passwd", "../x", "a/../../x", "in:secrets.txt"):
            p = self.proc()
            p["steps"][3]["inputs"] = [bad]
            with self.subTest(bad=bad):
                self.assertInvalid(p, "procedure")

    def test_run_steps_have_no_outputs_or_checks(self):
        for key, val in (("outputs", ["x.md"]), ("checks", ["diff-review"])):
            p = self.proc()
            p["steps"][1][key] = val
            with self.subTest(key=key):
                self.assertInvalid(p, "procedure")

    def test_state_core_fields_required(self):
        base = load("contracts", "state.example.json")
        for key in ("format", "issue", "revision", "steps", "last_head"):
            s = copy.deepcopy(base)
            del s[key]
            with self.subTest(key=key):
                self.assertInvalid(s, "state")
        for key in ("id", "status", "latest_attempt"):
            s = copy.deepcopy(base)
            del s["steps"][0][key]
            with self.subTest(step_key=key):
                self.assertInvalid(s, "state")
        s = copy.deepcopy(base)
        s["format"] = 2
        self.assertInvalid(s, "state")

    def test_result_status_is_done_or_blocked_only(self):
        r = load("contracts", "result-work.example.json")
        r["status"] = "DONE_WITH_CONCERNS"
        self.assertInvalid(r, "result-work")

    def test_review_result_requires_review_fields(self):
        work = load("contracts", "result-work.example.json")
        self.assertInvalid(work, "result-review")
        r = load("contracts", "result-review.example.json")
        r["checks"][0]["result"] = "skipped"
        self.assertInvalid(r, "result-review")

    def test_facts_judgment_fields_required(self):
        base = load("contracts", "facts.example.json")
        for key in ("exit_code", "changed_files", "start_head", "start_tree", "end_tree", "outputs", "session"):
            f = copy.deepcopy(base)
            del f[key]
            with self.subTest(key=key):
                self.assertInvalid(f, "facts")

    def test_repo_config_refuses_unknown_plugin_and_bad_names(self):
        c = load("contracts", "repo-config.example.json")
        c["commands"]["lint"] = {"plugin": "rm-rf"}
        self.assertInvalid(c, "repo-config")
        c = load("contracts", "repo-config.example.json")
        c["commands"]["Run Tests"] = {"cmd": "x"}
        self.assertInvalid(c, "repo-config")
        c = load("contracts", "repo-config.example.json")
        c["commands"]["x"] = {"cmd": "x", "plugin": "ac-format"}
        self.assertInvalid(c, "repo-config")

    def test_repo_config_allow_write_is_absolute_or_user_tmp(self):
        """P3-0: sandbox_exceptions.allow_write — absolute path or {user_tmp}, no forbidden component."""
        def cfg(path):
            c = load("contracts", "repo-config.example.json")
            c["sandbox_exceptions"] = {"allow_write": [path]}
            return c
        for ok in (defaults.USER_TMP_TOKEN, "/opt/build-out", "/private/var/folders/ab/cd/T", "/Users/u/work/out"):
            with self.subTest(ok=ok):
                S.validate(cfg(ok), "repo-config")
        bad = ["build/out", "", "/", "~/x", "$HOME/x", "{user_tmp}/x", "{cache}", "/a/../b", "/a/./b", "/a//b",
               "/a b", "/tmp/*", "/a/[x]", "/r/.Git/hooks", "/r/.claude", "/r/pkg/.CLAUDE/x", "/r/CLAUDE.md",
               "/u/.ssh", "/u/.config/gh", "/u/.config/gcloud/x", "/u/Library/Keychains", "/u/.npmrc"]
        bad += [f"/u/{c}" for c in defaults.ALLOW_WRITE_FORBIDDEN_COMPONENTS]
        for b in bad:
            with self.subTest(bad=b):
                self.assertInvalid(cfg(b), "repo-config")

    def test_repo_config_exception_flags_are_booleans(self):
        for flag in ("allow_local_binding", "weaker_network_isolation"):
            c = load("contracts", "repo-config.example.json")
            c["sandbox_exceptions"] = {flag: True}
            S.validate(c, "repo-config")
            c["sandbox_exceptions"] = {flag: "yes"}
            self.assertInvalid(c, "repo-config")

    def test_repo_config_run_env_names_and_values(self):
        """P3-0: run_env — literal values, upper-case names, nothing secret-looking or engine-owned."""
        def cfg(name, value="1"):
            c = load("contracts", "repo-config.example.json")
            c["run_env"] = {name: value}
            return c
        for ok in ("TURBO_TELEMETRY_DISABLED", "CI", "_X1", "NEXT_TELEMETRY_DISABLED", "FLUTTER_SUPPRESS_ANALYTICS"):
            with self.subTest(ok=ok):
                S.validate(cfg(ok), "repo-config")
        bad = ["lower", "1X", "A-B", "", "NPM_TOKEN", "MY_SECRET_X", "API_KEY", "KEYCHAIN", "DB_PASSWORD",
               "PASSWD", "AWS_CREDENTIALS", "GIT_DIR", "SSH_AUTH_SOCK", "CLAUDECODE", "CLAUDE_CONFIG_DIR",
               "LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "GH_HOST", "GITHUB_ACTIONS", "ANTHROPIC_BASE_URL",
               "GOOGLE_X", "GCLOUD_X", "CLOUDSDK_X", "AZURE_X"]
        bad += list(defaults.RUN_ENV_RESERVED)
        for b in bad:
            with self.subTest(bad=b):
                self.assertInvalid(cfg(b), "repo-config")
        for value in ("{cache}/x", "a\nb", "a\x00", "{user_tmp}"):
            with self.subTest(value=value):
                self.assertInvalid(cfg("CI", value), "repo-config")

    def test_run_env_schema_matches_defaults(self):
        """The schema's run_env name rules cover every defaults list (schema ↔ defaults sync)."""
        import fnmatch
        for word in defaults.RUN_ENV_SECRET_WORDS:
            self.assertFalse(S.is_valid({"format": 1, "commands": {"t": {"cmd": "x"}}, "run_env": {f"A_{word}_B": "1"}}, "repo-config"), word)
        for prefix in defaults.RUN_ENV_RESERVED_PREFIXES:
            self.assertFalse(S.is_valid({"format": 1, "commands": {"t": {"cmd": "x"}}, "run_env": {prefix + "X": "1"}}, "repo-config"), prefix)
        # every scrub pattern is refused as a run_env name
        samples = {p.replace("*", "X") for p in defaults.ENV_SCRUB_PATTERNS}
        for name in samples:
            if any(fnmatch.fnmatchcase(name, p) for p in defaults.ENV_SCRUB_PATTERNS):
                self.assertFalse(S.is_valid({"format": 1, "commands": {"t": {"cmd": "x"}}, "run_env": {name: "1"}}, "repo-config"), name)

    def test_log_line_who(self):
        line = load("contracts", "log-line.example.json")
        for who in ("role:developer", "leader", "human", "sprint"):
            line["who"] = who
            self.assertTrue(S.is_valid(line, "log-line"), who)
        line["who"] = "developer"
        self.assertInvalid(line, "log-line")


class EnumSync(unittest.TestCase):
    """codes.py is the one enum module; the schema files must list exactly the same values."""

    def test_step_status(self):
        want = set(codes.StepStatus.values())
        self.assertEqual(set(enum_at(S.load_schema("state"), "$defs", "status")), want)
        self.assertEqual(set(enum_at(S.load_schema("log-line"), "properties", "to")), want)
        self.assertEqual(set(enum_at(S.load_schema("log-line"), "properties", "from")), want)
        facts = S.load_schema("facts")["properties"]["outcome"]["anyOf"][1]["properties"]
        self.assertEqual(set(facts["status"]["enum"]), want)

    def test_stop_reasons(self):
        self.assertEqual(set(enum_at(S.load_schema("state"), "$defs", "stop_reason")), set(codes.StopReason.values()))
        self.assertTrue(codes.STAGE3_LEADER_SITUATIONS <= set(codes.StopReason.values()))
        self.assertTrue(set(codes.ALLOWED_ANSWERS) <= codes.LEADER_SITUATIONS)
        for answers in codes.ALLOWED_ANSWERS.values():
            self.assertTrue(set(answers) <= set(codes.LeaderAnswer.values()))

    def test_failure_codes(self):
        want = set(codes.FailureCode.values())
        brief = S.load_schema("brief")["properties"]["returned"]["anyOf"][1]["properties"]["code"]["enum"]
        self.assertEqual(set(brief) - {None}, want)      # null: stage 3, a rerun answer without a failed attempt
        facts = S.load_schema("facts")["properties"]["outcome"]["anyOf"][1]["properties"]["code"]["enum"]
        self.assertEqual(set(facts) - {None}, want)

    def test_log_events_and_reasons(self):
        log = S.load_schema("log-line")["properties"]
        self.assertEqual(set(log["event"]["enum"]), set(codes.LogEvent.values()))
        self.assertEqual(set(log["trigger"]["enum"]), set(codes.Trigger.values()))
        self.assertEqual(set(log["reason"]["enum"]), set(codes.RECORD_LEADER_REASONS))

    def test_step_kinds_checks_ops(self):
        d = S.load_schema("procedure")["$defs"]
        kinds = {k for k in ("role", "run", "check", "op") if k in d[f"{k}_step"]["required"]}
        self.assertEqual(kinds, set(codes.StepKind.values()))
        branches = [b["$ref"].split("/")[-1] for b in d["step"]["oneOf"]]
        self.assertEqual(branches, [f"{k}_step" for k in ("role", "run", "check", "op")])
        self.assertEqual(set(d["check_step"]["properties"]["check"]["enum"]), set(codes.CheckKind.values()))
        self.assertEqual(set(d["op_step"]["properties"]["op"]["enum"]), set(codes.OpKind.values()))
        in_pat = next(b["pattern"] for b in d["input"]["anyOf"] if "pattern" in b)
        for name in codes.InFile.values():
            self.assertIn(name.replace(".", "\\."), in_pat)

    def test_result_enums(self):
        for name in ("result-work", "result-review", *S3_RESULT_NAMES):
            p = S.load_schema(name)["properties"]
            triggers = codes.Trigger.values() if name in S3_RESULT_NAMES else codes.STAGE2_TRIGGERS
            self.assertEqual(set(p["status"]["enum"]), set(codes.ResultStatus.values()))
            self.assertEqual(set(p["requests"]["items"]["properties"]["op"]["enum"]), set(codes.RequestOp.values()))
            self.assertEqual(list(p["requests"]["items"]["properties"]["trigger"]["enum"]), list(triggers))
            self.assertEqual(set(p["blocked_by"]["properties"]["kind"]["enum"]), set(codes.BlockedKind.values()))
            self.assertEqual(set(p["discoveries"]["items"]["properties"]["kind"]["enum"]), set(codes.DiscoveryKind.values()))
        for name in ("result-review", "result-review-s3"):
            r = S.load_schema(name)["properties"]
            self.assertEqual(set(r["verdict"]["enum"]), set(codes.Verdict.values()))
            self.assertEqual(set(r["checks"]["items"]["properties"]["result"]["enum"]), set(codes.CheckResult.values()))
            self.assertEqual(set(r["findings"]["items"]["properties"]["severity"]["enum"]), set(codes.Severity.values()))
        for name in S3_RESULT_NAMES:
            p = S.load_schema(name)["properties"]
            self.assertEqual(p["irreversible"]["items"]["properties"]["code"]["enum"], codes.IrreversibleCode.values())
        w = S.load_schema("result-work-s3")["properties"]
        self.assertEqual(w["golden_reasons"]["items"]["properties"]["reason"]["enum"], codes.GoldenReason.values())
        from gxengine.policy import disclosure                                   # 1.2.0 D2
        self.assertEqual(w["exceptions"]["items"]["properties"]["kind"]["enum"], list(disclosure.DECLARABLE))

    def test_facts_enums(self):
        f = S.load_schema("facts")["properties"]
        item = f["changed_files"]["items"]["properties"]
        self.assertEqual(set(item["change"]["enum"]), set(codes.FileChange.values()))
        self.assertEqual(set(item["where"]["enum"]), set(codes.ChangeWhere.values()))
        sess = f["session"]["anyOf"][1]["properties"]
        self.assertEqual(set(sess["end"]["enum"]), set(codes.SessionEnd.values()))

    def test_repo_config_enums(self):
        c = S.load_schema("repo-config")
        plugin = c["properties"]["commands"]["additionalProperties"]["oneOf"][1]["properties"]["plugin"]["enum"]
        self.assertEqual(set(plugin), set(codes.PluginCommand.values()))
        kinds = {b["properties"]["kind"]["const"] for b in c["properties"]["path_rules"]["items"]["oneOf"]}
        self.assertEqual(kinds, set(codes.PathRuleKind.values()))
        irr = c["properties"]["path_rules"]["items"]["oneOf"][2]["properties"]
        self.assertEqual(set(irr["level"]["enum"]), set(codes.IrreversibleLevel.values()))
        self.assertEqual(set(irr["category"]["enum"]), set(codes.IrreversibleCategory.values()))
        ver = c["properties"]["path_rules"]["items"]["oneOf"][0]["properties"]
        self.assertEqual(set(ver["category"]["enum"]), set(codes.VerificationCategory.values()))
        lv = c["properties"]["irreversible_levels"]
        self.assertEqual(set(lv["propertyNames"]["enum"]), set(codes.IrreversibleCategory.values()))
        self.assertEqual(set(lv["additionalProperties"]["enum"]), set(codes.IrreversibleLevel.values()))
        self.assertEqual(tuple(c["properties"]["allowed_models"]["items"]["enum"]), defaults.MODEL_LADDER)      # E29
        self.assertEqual(tuple(c["properties"]["allowed_efforts"]["items"]["enum"]), defaults.EFFORT_LADDER)

    def test_mode_and_role_class(self):
        self.assertEqual(set(enum_at(S.load_schema("state"), "properties", "mode")), set(codes.RunMode.values()))
        self.assertEqual(set(enum_at(S.load_schema("brief"), "properties", "role_class")) - {None},
                         set(codes.RoleClass.values()))
        self.assertEqual(roles.role_class("developer"), "work")
        self.assertEqual(roles.role_class("auditor"), "judge")

    # --- stage 2 (V1) ---------------------------------------------------------------

    def test_attempt_kinds_and_in_files(self):
        want = set(codes.AttemptKind.values())
        self.assertEqual(set(enum_at(S.load_schema("brief"), "properties", "kind")), want)
        self.assertEqual(set(enum_at(S.load_schema("facts"), "properties", "kind")), want)
        self.assertEqual(want - {"leader"}, set(codes.StepKind.values()))
        brief_in = S.load_schema("brief")["properties"]["in_files"]["items"]["enum"]
        self.assertEqual(set(brief_in), set(codes.InFile.values()))
        li = S.load_schema("leader-input")["$defs"]
        self.assertEqual(set(li["in_file"]["enum"]), set(codes.InFile.values()) - {codes.InFile.LEADER_INPUT.value},
                         "leader-input.json lists the OTHER in/ files")

    def test_leader_reason_everywhere(self):
        want = set(codes.LeaderReason.values())
        self.assertEqual(len(want), 15, "scope D20; 1.2.0 R6a + simplify")
        for name in LEADER_ANSWER_NAMES + S3_LEADER_ANSWER_NAMES:
            self.assertEqual(set(S.load_schema(name)["properties"]["reason"]["enum"]), want, name)
        record = set(codes.RECORD_LEADER_REASONS)                           # 1.2.0 R6a: + the old names
        self.assertEqual(record, want | set(codes.LEADER_REASON_ALIASES))
        self.assertEqual(set(S.load_schema("state")["$defs"]["leader_reason"]["enum"]), record)
        self.assertEqual(set(S.load_schema("leader-input")["$defs"]["leader_reason"]["enum"]), record)
        old = {"real-defect", "repeated-failure", "other"}
        self.assertTrue(old <= want, "the P2-0 draft codes stay valid (old log lines, resume --reason)")
        self.assertEqual(codes.leader_reason("high-complexity"), "step-too-large")      # an old record reads so
        self.assertTrue(set(codes.LEADER_REASON_ALIASES.values()) <= want)
        self.assertFalse(set(codes.LEADER_REASON_ALIASES) & want, "an old name is no answer any more")

    def test_answers_and_situations(self):
        answers = set(codes.LeaderAnswer.values())
        self.assertEqual(set(S.load_schema("state")["$defs"]["answer"]["enum"]), answers)
        li = S.load_schema("leader-input")["$defs"]
        self.assertEqual(set(li["answer"]["enum"]), answers)
        self.assertEqual(set(li["situation"]["enum"]), set(codes.STAGE3_LEADER_ANSWER_SCHEMAS))
        self.assertEqual(set(li["narrow_reason"]["enum"]), set(codes.NarrowReason.values()))
        leader = S.load_schema("brief")["properties"]["leader"]["anyOf"][1]["properties"]
        self.assertEqual(set(leader["situation"]["enum"]), set(codes.STAGE3_LEADER_ANSWER_SCHEMAS))
        self.assertEqual(set(leader["schema"]["enum"]), set(codes.LEADER_ANSWER_SCHEMAS.values())
                         | set(codes.STAGE3_LEADER_ANSWER_SCHEMAS.values()))
        self.assertEqual(set(leader["allowed_answers"]["items"]["enum"]), answers)
        stop = S.load_schema("state")["properties"]["stop"]["anyOf"][1]["properties"]
        self.assertEqual(set(stop["leader_failed"]["anyOf"][1]["properties"]["code"]["enum"]), codes.LEADER_FAILED_CODES)
        calls = S.load_schema("state")["properties"]["leader_calls"]["items"]["properties"]
        self.assertEqual(set(calls["kind"]["enum"]), {"check", "leader"})
        self.assertEqual(set(calls["failed"]["anyOf"][1]["enum"]), codes.LEADER_FAILED_CODES)
        closed = S.load_schema("state")["properties"]["closed"]["anyOf"][1]["properties"]
        self.assertEqual(set(closed["reason"]["enum"]), set(codes.CloseReason.values()))

    def test_leader_answer_situation_enums(self):
        pg = S.load_schema("leader-answer-plan-gate")["properties"]
        self.assertEqual(set(pg["close"]["properties"]["reason"]["enum"]), set(codes.CloseReason.values()))
        self.assertEqual(set(codes.GH_CLOSE_REASON), set(codes.CloseReason.values()))
        dg = S.load_schema("leader-answer-done-gate")["properties"]
        self.assertEqual(set(dg["ac_verdicts"]["items"]["properties"]["status"]["enum"]), set(codes.AcVerdict.values()))
        self.assertEqual(tuple(dg["discoveries"]["items"]["properties"]["disposition"]["enum"]), codes.STAGE2_DISPOSITIONS)
        self.assertTrue(set(codes.STAGE2_DISPOSITIONS) < set(codes.DiscoveryDisposition.values()))
        nc = S.load_schema("leader-answer-new-comment")["properties"]
        self.assertEqual(set(nc["comments"]["items"]["properties"]["effect"]["enum"]), set(codes.CommentEffect.values()))

    def test_log_line_stage2_events(self):
        events = set(S.load_schema("log-line")["properties"]["event"]["enum"])
        self.assertTrue({"leader-call", "issue-closed"} <= events)

    # --- stage 3 (V1) ---------------------------------------------------------------

    def test_stage3_leader_answer_enums(self):
        pg = S.load_schema("leader-answer-plan-gate-s3")["properties"]["plan"]["properties"]
        self.assertEqual(pg["adjust"]["items"]["properties"]["op"]["enum"], ["add"], "E12: adding only")
        self.assertEqual(pg["adjust"]["items"]["properties"]["trigger"]["enum"], codes.Trigger.values())
        dg = S.load_schema("leader-answer-done-gate-s3")["properties"]
        self.assertEqual(dg["included_fixes"]["items"]["properties"]["verdict"]["enum"], codes.FixVerdict.values())
        pr = S.load_schema("leader-answer-pr-review")["properties"]
        self.assertEqual(pr["reviews"]["items"]["properties"]["effect"]["enum"], codes.ReviewEffect.values())

    def test_stage3_state_enums(self):
        p = S.load_schema("state")["properties"]
        req = p["requests"]["items"]["properties"]
        self.assertEqual(req["trigger"]["enum"], codes.Trigger.values())
        self.assertEqual(req["op"]["enum"], codes.RequestOp.values())
        self.assertEqual(req["outcome"]["enum"], codes.RequestOutcome.values())
        self.assertEqual(req["reason"]["enum"], codes.RequestReason.values() + [None])
        self.assertEqual(set(p["catalog_adds"]["items"]["properties"]["source"]["enum"]),
                         set(codes.ProcedureSource.values()) - {"start"})
        fix = p["included_fixes"]["items"]["properties"]
        self.assertEqual(fix["verdict"]["enum"], codes.FixVerdict.values() + [None])
        self.assertEqual(set(fix["kind"]["enum"]), set(codes.DiscoveryKind.values()))
        fol = p["followups"]["items"]["properties"]
        self.assertEqual(set(fol["kind"]["enum"]), set(defaults.FOLLOWUP_TYPE_LABELS))
        self.assertTrue(set(fol["disposition"]["enum"]) <= set(codes.DiscoveryDisposition.values()))
        mo = p["model_overrides"]["additionalProperties"]["properties"]
        self.assertEqual((tuple(mo["model"]["enum"]), tuple(mo["effort"]["enum"])), (defaults.MODEL_LADDER, defaults.EFFORT_LADDER))
        self.assertEqual(set(mo["layer"]["enum"]), set(codes.ModelLayer.values()) - {"plugin-default"})
        for part in ("detected", "approved"):
            irr = p["irreversible"]["properties"][part]["items"]["properties"]
            self.assertEqual(irr["category"]["enum"], codes.IrreversibleCategory.values())
            self.assertEqual(irr["code"]["enum"], codes.IrreversibleCode.values() + [None])
        self.assertEqual(p["irreversible"]["properties"]["detected"]["items"]["properties"]["level"]["enum"],
                         codes.IrreversibleLevel.values())
        self.assertEqual(set(p["pr_review"]["properties"]["last_seen_ids"]["properties"]), set(codes.PrReviewKind.values()))
        step = S.load_schema("state")["$defs"]["step"]["properties"]
        self.assertEqual(step["return_sources"]["items"]["properties"]["cause"]["enum"], codes.ReturnCause.values())

    def test_stage3_brief_facts_enums(self):
        brief, facts = S.load_schema("brief"), S.load_schema("facts")
        self.assertEqual(brief["$defs"]["return_source"]["properties"]["cause"]["enum"], codes.ReturnCause.values())
        self.assertEqual(brief["properties"]["run"]["anyOf"][1]["properties"]["plugin"]["enum"], codes.PluginCommand.values() + [None])
        esc = brief["properties"]["session"]["anyOf"][1]["properties"]["escalation"]
        self.assertEqual(esc, facts["properties"]["session"]["anyOf"][1]["properties"]["escalation"], "one escalation object (E26)")
        self.assertEqual(esc["anyOf"][1]["properties"]["base"]["properties"]["layer"]["enum"], codes.ModelLayer.values())
        self.assertEqual(facts["$defs"]["evidence"]["properties"]["kind"]["enum"], sorted(codes.EVIDENCE_COMMANDS))
        self.assertEqual(facts["$defs"]["paths_check"]["properties"]["violations"]["items"]["properties"]["change"]["enum"],
                         codes.FileChange.values())
        g = facts["properties"]["golden"]["items"]["properties"]
        self.assertEqual(g["row"]["enum"], codes.GoldenRow.values())
        self.assertEqual(g["reason"]["enum"], codes.GoldenReason.values() + [None])

    def test_stage3_leader_input_and_catalog_enums(self):
        li = S.load_schema("leader-input")
        self.assertEqual(li["$defs"]["trigger"]["enum"], codes.Trigger.values())
        pg = li["properties"]["plan_gate"]["anyOf"][1]["properties"]
        self.assertEqual(pg["analysis"]["properties"]["safety_net"]["enum"], codes.SafetyNet.values())
        self.assertEqual(pg["catalog"]["items"]["properties"]["class"]["enum"], codes.CatalogClass.values())
        req = li["properties"]["done_gate"]["anyOf"][1]["properties"]["requests"]["items"]["properties"]
        self.assertEqual(req["outcome"]["enum"], codes.RequestOutcome.values())
        self.assertEqual(req["reason"]["enum"], codes.RequestReason.values() + [None])
        al = li["properties"]["allowed"]["properties"]
        self.assertEqual(al["narrowed"]["items"]["properties"]["field"]["enum"], sorted(codes.NARROWING_FIELDS.values()))
        self.assertEqual((tuple(al["models"]["items"]["enum"]), tuple(al["efforts"]["items"]["enum"])),
                         (defaults.MODEL_LADDER, defaults.EFFORT_LADDER))
        rid = li["properties"]["pr_review"]["anyOf"][1]["properties"]["new"]["items"]["properties"]["id"]["pattern"]
        self.assertEqual(rid, "^(" + "|".join(codes.PrReviewKind.values()) + "):[1-9][0-9]*$")
        cat = S.load_schema("catalog")["$defs"]
        self.assertEqual(cat["entry"]["properties"]["class"]["enum"], codes.CatalogClass.values())
        self.assertEqual(cat["entry"]["properties"]["on_fail"]["anyOf"][1]["properties"]["back_to"]["const"],
                         codes.CATALOG_DEVELOPER_TOKEN)
        d = S.load_schema("procedure")["$defs"]
        self.assertEqual(cat["relpath"], d["relpath"])
        self.assertEqual(d["path_token"]["enum"], [codes.path_token(k) for k in codes.TEMPLATE_PATH_KINDS])


class Stage2Tables(unittest.TestCase):
    """The stage-2 answer tables in codes.py (scope §2, D3 D4 D9 D14 D17)."""

    def test_stage1_table_unchanged(self):
        """The stage-1 path must not move: ALLOWED_ANSWERS is still the P2-0 table."""
        self.assertEqual(codes.ALLOWED_ANSWERS["plan-gate"], ("plan", "close-as-decided", "escalate"))
        self.assertNotIn("rule-unfillable", codes.ALLOWED_ANSWERS)
        self.assertNotIn("base-red", codes.ALLOWED_ANSWERS)
        self.assertIs(codes.allowed_answers_table(1), codes.ALLOWED_ANSWERS)
        self.assertIs(codes.allowed_answers_table(2), codes.STAGE2_ALLOWED_ANSWERS)
        for bad in (0, True, "2"):
            with self.assertRaises(ValueError):
                codes.allowed_answers_table(bad)
        for reason, row in codes.ALLOWED_ANSWERS.items():
            self.assertTrue(set(row) <= set(codes.STAGE2_ALLOWED_ANSWERS[reason]), reason)

    def test_stage2_table(self):
        t = codes.STAGE2_ALLOWED_ANSWERS
        self.assertEqual(set(t), codes.LEADER_SITUATIONS)
        for row in t.values():
            self.assertTrue(set(row) <= set(codes.LeaderAnswer.values()))
            self.assertIn("escalate", row)
        self.assertIn("rerun", t["plan-gate"])                                   # D3
        self.assertEqual(t["rule-unfillable"], ("escalate",))                    # D9
        leader_base_red = [a for a in t["base-red"] if a not in codes.LEADER_REMOVED_ANSWERS["base-red"]]
        self.assertEqual(leader_base_red, ["escalate"])                          # D9: leader never called
        self.assertEqual(set(codes.LEADER_ANSWER_SCHEMAS), codes.LEADER_SITUATIONS - {"rule-unfillable", "base-red"})
        self.assertTrue(codes.LEADER_CALL_COUNTED <= set(codes.STAGE3_LEADER_ANSWER_SCHEMAS))
        self.assertEqual(len(codes.LEADER_CALL_COUNTED & set(codes.LEADER_ANSWER_SCHEMAS)), 5, "the stage-2 five")
        self.assertFalse(codes.LEADER_CALL_COUNTED & {"plan-gate", "done-gate", "new-collaborator-comment"})  # D14
        self.assertTrue(codes.LEADER_FAILED_CODES <= set(codes.FailureCode.values()))
        for name in codes.LEADER_ANSWER_SCHEMAS.values():
            self.assertIn(name, S.schema_names())

    def test_no_answer_turns_a_failure_into_a_pass(self):
        """§6.3: no situation reached from a failed review / red run offers approve; approve only at done-gate."""
        for reason, row in codes.STAGE2_ALLOWED_ANSWERS.items():
            if reason != "done-gate":
                self.assertNotIn("approve", row, reason)

    def test_narrowing(self):
        self.assertEqual(set(codes.NARROWING), set(codes.NarrowReason.values()))
        self.assertEqual(set(codes.NARROWING_SITUATIONS), set(codes.NarrowReason.values()))
        for reason, removed in codes.NARROWING.items():
            for sit in codes.NARROWING_SITUATIONS[reason]:
                with self.subTest(reason=reason, situation=sit):
                    self.assertTrue(set(removed) <= set(codes.STAGE3_ALLOWED_ANSWERS[sit]))
                    self.assertIn(sit, codes.STAGE3_LEADER_SITUATIONS)
            self.assertEqual(not removed, reason in codes.NARROWING_FIELDS, reason)
        from gxengine import acparse
        plan_reasons = {acparse.PLAN_REASON_TYPE, acparse.PLAN_REASON_SPLIT, acparse.PLAN_REASON_PREREQUISITE,
                        acparse.PLAN_REASON_RISK}
        self.assertTrue(plan_reasons <= set(codes.NarrowReason.values()), "acparse I1 codes are narrow reasons")
        for r in plan_reasons:
            self.assertIn("plan", codes.NARROWING[r])

    def test_d4_conservative_risk_high_leaves_only_escalate(self):
        """Coordinator memo (pending A2): risk = high at plan-gate → needs_human, the leader cannot plan.

        The narrowing leaves only escalate even in the widest case (attended, decision marker,
        no rerun used), so D9 applies: no leader call."""
        row = codes.STAGE2_ALLOWED_ANSWERS["plan-gate"]
        left = [a for a in row if a not in codes.NARROWING[codes.NarrowReason.RISK_HIGH.value]]
        self.assertEqual(left, ["escalate"])

    def test_tokens(self):
        for name in LEADER_ANSWER_NAMES + S3_LEADER_ANSWER_NAMES:
            toks = S.schema_tokens(S.load_schema(name))
            with self.subTest(name=name):
                self.assertTrue(toks <= set(codes.LEADER_SCHEMA_TOKENS), toks)
                self.assertTrue({"{answers}", "{rerun_steps}", "{human_answers}", "{human_rerun_steps}"} <= toks)
        self.assertEqual(S.schema_tokens(S.load_schema("leader-answer-plan-gate")) - S.schema_tokens(S.load_schema("leader-answer")),
                         {"{requirement_rows}", "{templates}"})
        self.assertEqual(S.schema_tokens(S.load_schema("leader-answer-done-gate")) - S.schema_tokens(S.load_schema("leader-answer")),
                         {"{ac_ids}", "{discovery_ids}"})
        self.assertEqual(S.schema_tokens(S.load_schema("leader-answer-new-comment")) - S.schema_tokens(S.load_schema("leader-answer")),
                         {"{comment_ids}"})

    def test_stage2_defaults(self):
        self.assertGreaterEqual(defaults.ENGINE_STAGE, 2, "flipped to 2 by the stage-2 merge (D21, Q6)")
        self.assertEqual(roles.model_effort_table(2)["leader"], ("opus", "high"))           # D10, §7.9
        self.assertEqual(roles.session_budget_table(2)["leader"], 6.0)                      # D10 provisional
        self.assertEqual(roles.role_class("leader"), "judge")                               # D10: judge boundary
        self.assertEqual((defaults.cap("plan-gate-rerun"), defaults.cap("done-gate-rerun")), (2, 2))  # D3, D7
        self.assertEqual(defaults.leader_format_retries("plan-gate"), 2)                    # D12
        self.assertEqual(defaults.leader_format_retries("done-gate"), 1)
        self.assertEqual(defaults.leader_format_retries("blocked"), 1)
        self.assertEqual(defaults.cap("leader-calls"), 5)                                   # D14
        self.assertTrue(defaults.PLAN_DECISION_MARKER.startswith(defaults.MARKER_PREFIX))
        self.assertTrue(defaults.CLOSED_AS_DECIDED_MARKER.startswith(defaults.MARKER_PREFIX))
        self.assertEqual(codes.STAGE2_OPS, codes.STAGE1_OPS)


class Stage3Tables(unittest.TestCase):
    """The stage-3 tables in codes.py / defaults.py (scope §2.0, E2, E17, E19, E22, E26, E35, E36)."""

    def test_engine_stage_and_earlier_tables_unchanged(self):
        """E36: every stage-3 value is picked by a `stage` argument; stages 1 and 2 keep theirs."""
        self.assertGreaterEqual(defaults.ENGINE_STAGE, 3, "flipped to 3 by the stage-3 integration (Q4, E36)")
        self.assertEqual(codes.STAGE1_OPS, {"create-pr"})
        self.assertEqual([sorted(codes.stage_ops(n)) for n in (1, 2, 3)],
                         [["create-pr"], ["create-pr"], ["create-followups", "create-pr"]])
        self.assertIs(codes.allowed_answers_table(3), codes.STAGE3_ALLOWED_ANSWERS)
        self.assertEqual(codes.leader_situations(2), codes.LEADER_SITUATIONS)
        self.assertEqual(codes.leader_situations(3) - codes.LEADER_SITUATIONS,
                         {"step-add-limit", "step-removal-request", "pr-review", "limit-reached"})          # + 1.2.0 L2
        self.assertIs(codes.leader_answer_schemas(2), codes.LEADER_ANSWER_SCHEMAS)
        self.assertIs(codes.leader_answer_schemas(3), codes.STAGE3_LEADER_ANSWER_SCHEMAS)
        self.assertEqual(codes.result_schemas(2), {"work": "result-work", "review": "result-review"})
        self.assertIs(codes.result_schemas(3), codes.STAGE3_RESULT_SCHEMAS)
        self.assertEqual(set(codes.STAGE3_RESULT_SCHEMAS), set(codes.ResultKind.values()))
        with self.assertRaises(ValueError):
            codes.leader_answer_schemas(1)
        for fn in (codes.stage_ops, codes.leader_situations, codes.result_schemas, codes.leader_answer_schemas,
                   roles.model_effort_table, roles.session_budget_table):
            for bad in (0, True, "3", None):
                with self.subTest(fn=fn.__name__, bad=bad), self.assertRaises(ValueError):
                    fn(bad)

    def test_stage3_answer_table(self):
        t = codes.STAGE3_ALLOWED_ANSWERS
        for sit, row in codes.STAGE2_ALLOWED_ANSWERS.items():
            self.assertEqual(t[sit], row if sit != "blocked" else ("rerun", "replan", "close-as-decided", "escalate"), sit)
        self.assertEqual([s for s, r in t.items() if "close-as-decided" in r],
                         ["plan-gate", "blocked", "not-reproduced", "prerequisite-wait"])  # K8-3, readiness E4 (a
        # human's); 1.5.7 P5: the plan gate's row for its wait
        self.assertNotIn("close-as-decided", codes.STAGE2_ALLOWED_ANSWERS["blocked"])
        self.assertEqual(set(t) - set(codes.STAGE2_ALLOWED_ANSWERS),
                         {"step-add-limit", "step-removal-request", "pr-review", "irreversible-change", "not-reproduced",
                          "issue-closed", "limit-reached", "human-evidence", "prerequisite-wait",
                          "base-pr-closed"})  # + 1.2.0 L2, 1.3.0 E2, 1.5.7 P5, 1.5.11 S
        self.assertNotIn("replan", t["done-gate"])                                            # E34
        self.assertEqual([s for s, r in t.items() if "skip" in r], ["step-removal-request"])   # E13
        self.assertEqual([s for s, r in t.items() if "approve" in r], ["done-gate"], "§6.3")
        self.assertEqual(t["irreversible-change"], ("continue", "rerun"))                      # E23
        self.assertNotIn("irreversible-change", codes.STAGE3_LEADER_SITUATIONS)                # TI6
        self.assertNotIn("irreversible-change", codes.STAGE3_LEADER_ANSWER_SCHEMAS)
        self.assertEqual(set(codes.STAGE3_LEADER_ANSWER_SCHEMAS), codes.STAGE3_LEADER_SITUATIONS - {"rule-unfillable", "base-red"})
        for sit in codes.STAGE3_LEADER_ANSWER_SCHEMAS:
            self.assertIn("escalate", t[sit], sit)
        for name in codes.STAGE3_LEADER_ANSWER_SCHEMAS.values():
            self.assertIn(name, S.schema_names())
        self.assertTrue({"step-add-limit", "step-removal-request"} <= codes.LEADER_CALL_COUNTED)   # TX4
        self.assertNotIn("pr-review", codes.LEADER_CALL_COUNTED)
        for sit, gone in codes.RECOMMENDATION_REMOVED_ANSWERS.items():
            self.assertTrue(set(gone) < set(t[sit]))

    def test_new_situations_are_mechanical_before_stage_3(self):
        """A stage-2 engine never produces them; if it did, they would stop for a human (fail-closed)."""
        from gxengine import statemachine
        for sit in codes.STAGE3_LEADER_SITUATIONS - codes.LEADER_SITUATIONS | {"irreversible-change"}:
            for stage in (1, 2):
                self.assertEqual(statemachine.stop_status(sit, stage=stage), "needs_human", sit)

    def test_no_red_to_pass_path(self):
        """Principle 6: no stage-3 answer of either seat dismisses a review or a red run."""
        self.assertNotIn("dismiss", codes.LeaderAnswer.values())
        for sit in ("blocked", "on-fail-exceeded", "output-format-twice", "session-limit", "base-red", "rule-unfillable"):
            self.assertFalse({"continue", "skip", "approve", "plan"} & set(codes.STAGE3_ALLOWED_ANSWERS[sit]), sit)

    def test_narrowing_stage3(self):
        N = codes.NARROWING_SITUATIONS
        self.assertIn("pr-review", N["no-rerun-target"])
        self.assertNotIn("irreversible-change", N["no-rerun-target"])
        self.assertEqual(set(N["plan-not-done"]), {s for s, r in codes.STAGE2_ALLOWED_ANSWERS.items() if "replan" in r})
        self.assertEqual(codes.NARROWING["no-template-for-type"], ("plan",))
        self.assertEqual(codes.NARROWING["template-unusable"], ("plan",))
        self.assertEqual(codes.NARROWING["no-skippable-step"], ("skip",))
        for sit in N["defer-used"]:
            self.assertEqual(codes.STAGE3_LEADER_ANSWER_SCHEMAS[sit], "leader-answer-s3")

    def test_type_templates(self):
        """E1 / E2: every (type, safety_net) cell."""
        want = {("feature", "none"): ("feature",), ("bug", "none"): ("bug",), ("refactor", "none"): ("refactor",),
                ("refactor", "with-refactor"): ("refactor-net",), ("refactor", "only"): ("safety-net",)}
        for ty in codes.AnalysisType.values():
            for net in codes.SafetyNet.values():
                self.assertEqual(codes.templates_for(ty, net), want.get((ty, net), ()), (ty, net))
        self.assertEqual(set(codes.STAGE3_TEMPLATES), {x for row in codes.TYPE_TEMPLATES.values() for x in row})

    def test_path_tokens(self):
        self.assertEqual(codes.path_token(codes.PathRuleKind.TEST_CODE), "{path:test-code}")
        with self.assertRaises(ValueError):
            codes.path_token("verification")

    def test_plugin_commands(self):
        new = set(codes.PluginCommand.values()) - set(codes.STAGE2_PLUGIN_COMMANDS)
        self.assertEqual(new, codes.EVIDENCE_COMMANDS | codes.GIT_FACT_COMMANDS)
        self.assertFalse(codes.EVIDENCE_COMMANDS & codes.GIT_FACT_COMMANDS)

    def test_irreversible(self):
        self.assertEqual(set(codes.IRREVERSIBLE_CODE_CATEGORY), set(codes.IrreversibleCode.values()))
        self.assertEqual(len(codes.IrreversibleCode.values()), 11)
        self.assertEqual(set(codes.IRREVERSIBLE_CODE_CATEGORY.values()), set(codes.IrreversibleCategory.values()))
        self.assertEqual(defaults.IRREVERSIBLE_DEFAULT_LEVEL,
                         {"external-side-effect": "human-decision", "hard-to-revert": "notify", "human-executed": "notify"})
        self.assertEqual(set(defaults.IRREVERSIBLE_LEVEL_ORDER), set(codes.IrreversibleLevel.values()))

    def test_stage3_defaults(self):
        self.assertEqual((defaults.cap("catalog-adds"), defaults.cap("followups"), defaults.FOLLOWUP_CANDIDATES_MAX, defaults.cap("defer")),
                         (3, 5, 30, 1))
        self.assertEqual(defaults.REPRO_RED_RUNS, 2)                          # review-q0 D10
        self.assertIs(defaults.FOLLOWUPS_DRY_RUN_DEFAULT, False)              # A4: the default really creates
        self.assertTrue(defaults.FOLLOWUP_MARKER.startswith(defaults.MARKER_PREFIX))
        self.assertEqual(set(defaults.FOLLOWUP_TYPE_LABELS) - {defaults.DEFERRED_REQUIREMENT_KIND, defaults.REVIEW_FINDING_KIND,
                                                               defaults.LIMIT_SPLIT_KIND},
                         set(codes.DiscoveryKind.values()))
        self.assertTrue(set(defaults.ALLOWED_MODELS) < set(defaults.MODEL_LADDER))
        self.assertTrue(set(defaults.ALLOWED_EFFORTS) < set(defaults.EFFORT_LADDER))

    def test_stage3_role_defaults(self):
        """E17 — and stages 1–2 still refuse the conditional specialists."""
        new = {"product-owner", "security", "dba", "i18n", "performance", "infra"}
        b2, b3 = roles.session_budget_table(2), roles.session_budget_table(3)
        self.assertEqual(b2, roles.session_budget_table(1))
        self.assertFalse(new & set(b2))
        self.assertEqual({r: b3[r] for r in new}, {r: 8.0 for r in new})
        m2, m3 = roles.model_effort_table(2), roles.model_effort_table(3)
        self.assertEqual(m2, roles.model_effort_table(1))
        for k, v in m2.items():
            self.assertEqual(m3[k], v, k)
        for k, (model, effort) in m3.items():
            self.assertIn(model, defaults.ALLOWED_MODELS, k)
            self.assertIn(effort, defaults.ALLOWED_EFFORTS, k)
            self.assertIn(k.split("/")[0], b3, f"{k}: a role with a model has a session budget")
        for key in ("tech-lead/diagnose", "developer/reproduce", "security/review", "dba/data-design", "product-owner"):
            self.assertIn(key, m3)

    def test_stubs(self):
        """catalog / ladder are shells until Q3: every public function exists and is not implemented."""
        import inspect
        from gxengine import catalog, ladder
        want = {catalog: {"load", "requestable_ids", "usable_ids", "developer_step", "first_review_index", "position", "expand",
                          "insert", "evaluate_requests", "skippable_steps"},
                ladder: {"effort_ladder", "model_ladder", "raisable", "base_choice", "raised", "count_return", "may_resume"}}
        for mod, names in want.items():
            have = {n for n, f in vars(mod).items() if inspect.isfunction(f) and f.__module__ == mod.__name__ and not n.startswith("_")}
            self.assertTrue(names <= have, (mod.__name__, names - have))
            for n in names:
                self.assertTrue(getattr(mod, n).__doc__, f"{mod.__name__}.{n} has its contract in the docstring")


class Stage4Tables(unittest.TestCase):
    """The stage-4 contract (scope §2.0, §2.13, review-q0 D1–D7, A13, VB9). Nothing of it changes an earlier stage."""

    def test_sprint_state_enums(self):
        p = S.load_schema("sprint-state")["properties"]
        self.assertEqual(p["state"]["enum"], codes.SprintState.values())
        self.assertEqual(p["halt"]["enum"], codes.SprintHalt.values() + [None])
        self.assertEqual(p["stack_reason"]["enum"], codes.StackReason.values() + [None])
        m = p["members"]["items"]["properties"]
        self.assertEqual(m["outcome"]["enum"], codes.MemberOutcome.values() + [None])
        self.assertEqual(m["block"]["enum"], codes.MemberBlock.values() + [None])
        self.assertEqual(m["kind"]["enum"], codes.MemberKind.values() + [None])
        self.assertEqual(set(m["stop_reason"]["enum"]), set(codes.StopReason.values()) | {None})
        self.assertEqual(m["stop_detail"]["enum"], codes.InfraReason.values() + [None])
        self.assertEqual(p["plan_hash"]["pattern"], "^[0-9a-f]{%d}$" % defaults.SPRINT_PLAN_HASH_LEN)

    def test_sprint_log_enums(self):
        p = S.load_schema("sprint-log-line")["properties"]
        self.assertEqual(p["event"]["enum"], codes.SprintEvent.values())
        for key, e in (("outcome", codes.MemberOutcome), ("block", codes.MemberBlock), ("halt", codes.SprintHalt),
                       ("state", codes.SprintState)):
            self.assertEqual(p[key]["enum"], e.values(), key)

    def test_flow_enums(self):
        """1.4.0 F1-4: flow.json and the flow log name the flow's codes (and the member codes MemberRunner writes)."""
        p = S.load_schema("flow-state")["properties"]
        self.assertEqual(p["state"]["enum"], codes.FlowState.values())
        self.assertEqual(p["halt"]["enum"], codes.FlowHalt.values() + [None])
        self.assertEqual(p["finish"]["enum"], codes.FlowFinish.values() + [None])
        q = p["queue"]["anyOf"][1]["properties"]
        self.assertEqual(q["skipped"]["items"]["properties"]["reason"]["enum"], codes.FlowSkip.values())
        self.assertEqual(q["items"]["items"]["properties"]["rank"]["enum"], codes.FlowRank.values())
        self.assertEqual(q["items"]["items"]["properties"]["action"]["enum"], codes.FlowAction.values())   # 1.5.6 E15
        self.assertEqual(q["items"]["maxItems"], defaults.FLOW_QUEUE_SHOWN)
        m = p["items"]["items"]["properties"]
        self.assertEqual(m["outcome"]["enum"], codes.MemberOutcome.values() + [None])
        self.assertEqual(m["action"]["enum"], codes.FlowAction.values(), "no `evolve` item (F1-11: a log line)")
        self.assertEqual(m["rank"]["enum"], codes.FlowRank.values())
        self.assertEqual(m["stop_detail"]["enum"], codes.InfraReason.values() + [None])
        self.assertEqual(m["block"]["enum"], codes.MemberBlock.values() + [None])
        self.assertEqual(set(m["stop_reason"]["enum"]), set(codes.StopReason.values()) | {None})
        self.assertEqual(set(p["waits"]["properties"]), set(codes.FLOW_WAITING_FOR.values()) | {"window"})
        self.assertEqual(list(p["limits"]["properties"]["source"]["properties"]), tune.knob_names())
        g = S.load_schema("flow-log-line")["properties"]
        self.assertEqual(g["event"]["enum"], codes.FlowEvent.values())
        for key, e in (("outcome", codes.MemberOutcome), ("block", codes.MemberBlock), ("halt", codes.FlowHalt),
                       ("finish", codes.FlowFinish), ("state", codes.FlowState)):
            self.assertEqual(g[key]["enum"], e.values(), key)
        self.assertTrue({e.value for e in (codes.SprintEvent.MEMBER_START, codes.SprintEvent.MEMBER_END,
                                           codes.SprintEvent.MEMBER_BLOCKED, codes.SprintEvent.WAIT,
                                           codes.SprintEvent.WARNING, codes.SprintEvent.BASE_CHECK)}
                        <= set(codes.FlowEvent.values()), "MemberRunner's / Supervisor's events are flow events too")

    def test_init_and_mutation_enums(self):
        a = S.load_schema("init-decisions")["properties"]["answers"]["items"]["properties"]
        self.assertEqual(a["question"]["enum"], codes.InitQuestion.values())
        self.assertEqual(len(codes.InitQuestion.values()), 12, "§2.9: exactly twelve questions (eight + three by A15, "
                                                                "2026-11-26, + pr-title by 1.5.3 C3)")
        rec = S.load_schema("mutation-record")["properties"]
        row = rec["rows"]["items"]["properties"]
        self.assertEqual(row["status"]["enum"], codes.MutationStatus.values())
        for node in (rec["problem"], row["detail"]):
            self.assertEqual(node["enum"], codes.MutationRefusal.values() + [None])
        m = S.load_schema("mutations")["properties"]["mutations"]
        self.assertEqual(m["maxItems"], defaults.MUTATIONS_MAX)
        self.assertEqual(rec["rows"]["maxItems"], defaults.MUTATIONS_MAX)
        li = S.load_schema("leader-input")["properties"]["done_gate"]["anyOf"][1]["properties"]["mutations"]["anyOf"][1]
        self.assertEqual(li["properties"]["problem"]["enum"], codes.MutationRefusal.values() + [None])
        lrow = li["properties"]["rows"]["items"]["properties"]
        self.assertEqual(lrow["status"]["enum"], codes.MutationStatus.values())
        self.assertEqual(set(lrow) | {"run", "again"}, set(row),
                         "the leader gets every field of a row but the runs' log names")
        self.assertEqual(li["required"], ["problem", "control_flaky", "rows"], "VW2 E1: the leader sees a flaky control")
        ctl = rec["control"]["anyOf"][1]
        self.assertEqual((ctl["required"], set(ctl["properties"])),
                         (["exit_code", "timed_out", "log_file"], {"exit_code", "timed_out", "log_file", "again", "flaky"}),
                         "VW2 E1: the second control run is recorded; a record of before it still reads")

    def test_mutations_are_data_never_a_command(self):
        ex = load("contracts", "mutations.example.json")
        for extra in ({"cmd": "rm -rf /"}, {"run": "test"}, {"status": "killed"}):
            bad = copy.deepcopy(ex)
            bad["mutations"][0].update(extra)
            self.assertFalse(S.is_valid(bad, "mutations"), extra)
        for path in ("/etc/passwd", "../x", "a/../b", "a//b", ""):
            bad = copy.deepcopy(ex)
            bad["mutations"][0]["path"] = path
            self.assertFalse(S.is_valid(bad, "mutations"), path)
        bad = copy.deepcopy(ex)
        bad["mutations"] = bad["mutations"] * (defaults.MUTATIONS_MAX + 1)
        self.assertFalse(S.is_valid(bad, "mutations"))

    def test_stop_detail(self):
        stop = S.load_schema("state")["properties"]["stop"]["anyOf"][1]["properties"]
        self.assertEqual(stop["detail"]["enum"], codes.InfraReason.values() + [None])
        self.assertEqual(codes.STOP_DETAILS, set(codes.InfraReason.values()))
        self.assertIn(codes.SPRINT_RERUN_DETAIL, codes.STOP_DETAILS)

    def test_state_core_unchanged_by_stage4(self):
        st = S.load_schema("state")
        for key in ("base_branch", "draft", "sprint", "allowed_test_changes"):
            self.assertIn(key, st["properties"])
            self.assertNotIn(key, st["required"])
        self.assertEqual(st["required"], ["format", "issue", "revision", "steps", "last_head"])

    def test_tables(self):
        self.assertEqual(set(codes.BLOCK_BY_DEP_OUTCOME) | {"done", "closed"}, set(codes.MemberOutcome.values()))
        self.assertTrue(set(codes.BLOCK_BY_DEP_OUTCOME.values()) <= set(codes.MemberBlock.values()))
        self.assertEqual(set(codes.MEMBER_KIND_RANK), set(codes.MemberKind.values()))
        self.assertEqual(codes.BOUNDARY_STOPS, {"canary-failed", "self-check-failed"})     # H11 (init-mismatch: FC decision D)
        self.assertEqual(codes.DRAFT_STACK_REASONS, {"squash-sync", "human-override"})                      # U1
        self.assertEqual((defaults.SPRINT_MARKER_FAILS_MAX, defaults.SPRINT_MARKER_FAILS_MAX_WINDOW), (3, 18))
        self.assertEqual(defaults.SPRINT_REPO_BUSY_MAX_S, defaults.INFRA_WAIT_MAX_S, "H5: no new number")
        for m in (defaults.SPRINT_PLAN_MARKER, defaults.SPRINT_RUN_MARKER, defaults.SPRINT_STACK_MARKER):
            self.assertTrue(m.startswith(defaults.MARKER_PREFIX))
        self.assertEqual(defaults.LABEL_PREFIX + defaults.NEEDS_HUMAN_LABEL_NAME, "guild:needs-human")          # H9

    def test_stop_cause(self):
        """A13: engine / Issue / a human label — and the default is never engine or Issue."""
        for reason in codes.StopReason.values():
            self.assertIn(codes.stop_cause(reason), codes.StopCause.values())
        self.assertEqual(codes.stop_cause(codes.StopReason.ENGINE_ERROR), "engine")
        self.assertEqual(codes.stop_cause("irreversible-change"), "issue")
        for reason in ("done-gate", "blocked", "on-fail-exceeded", "base-red", "plan-gate", "soft-budget"):
            self.assertEqual(codes.stop_cause(reason), "label", reason)
        with self.assertRaises(ValueError):
            codes.stop_cause("no-such-stop")

    def test_earlier_stages_unchanged(self):
        """H23: the stage-4 values touch no stage function of stages 1–3 — and 4 reads stage 3's tables."""
        self.assertIs(codes.allowed_answers_table(4), codes.STAGE3_ALLOWED_ANSWERS)
        self.assertIs(codes.leader_answer_schemas(4), codes.STAGE3_LEADER_ANSWER_SCHEMAS)
        self.assertIs(codes.result_schemas(4), codes.STAGE3_RESULT_SCHEMAS)
        self.assertEqual(codes.stage_ops(4), codes.STAGE3_OPS)
        self.assertEqual(len(codes.StopReason.values()), 40,
                         "no new stop reason but readiness E4's not-reproduced, readiness T1's three, 1.0.4's "
                         "issue-closed (D4), 1.1.0 E4's four epic stops, 1.2.0 L2's limit-reached and 1.3.0 E2's "
                         "human-evidence, 1.5.7 P5's prerequisite-wait, 1.5.11 S's base-pr-closed; init-mismatch "
                         "removed (FC decision D)")
        self.assertNotIn("init-mismatch", codes.StopReason.values())
        t1 = ("unsupported-epic", "open-closing-pr", "done-unconfirmed")
        for reason in t1:              # T1: start refusals of stage >= 4 — never a leader situation, never answered
            self.assertNotIn(reason, codes.STAGE3_LEADER_SITUATIONS)
            self.assertNotIn(reason, codes.STAGE3_ALLOWED_ANSWERS)
            self.assertEqual(codes.stop_cause(reason), "issue", reason)

    def test_leader_input_stage4_sections(self):
        s4 = load("contracts", "leader-input.stage4-done-gate.example.json")
        for key in ("mutations", "commits"):
            o = copy.deepcopy(s4)
            del o["done_gate"][key]
            self.assertFalse(S.is_valid(o, "leader-input"), key)
            o["stage"] = 3
        o = copy.deepcopy(s4)
        o["done_gate"]["mutations"] = None
        self.assertTrue(S.is_valid(o, "leader-input"), "nothing declared")

    def test_repo_config_refuses_the_llm_settings(self):
        """TX4 / H13: one file, one format — the M1 keys are harness.json's."""
        for key, val in (("sprint", {"capacity": 3}), ("language", "ko"), ("gates", {"enabled": False}), ("visual", {})):
            c = load("contracts", "repo-config.example.json")
            c[key] = val
            self.assertFalse(S.is_valid(c, "repo-config"), key)

    def test_stubs(self):
        """The stage-4 modules: every public name of the contract exists and has its docstring."""
        import inspect
        from gxengine import (basecheck, initconfig, issuerefs, memberrun, mutation, sprint, sprintdag, sprinttracker,
                              testchange)
        want = {
            sprintdag: {"parse_table", "stored_plan_hash", "stack_reason_token", "plan_hash", "order", "member_state",
                        "base_for", "effective_stack_reason", "parse_window", "in_window"},
            issuerefs: {"referenced_numbers"},
            sprinttracker: {"read", "write_marker", "merge_settings", "issue_facts", "dep_facts", "remote_state"},
            testchange: {"args_problem", "apply", "allowed"},
            mutation: {"declaration_path", "prove", "load"},
            sprint: {"run", "status", "report", "check", "stop"},
            memberrun: {"engine_sha256", "spawn_member", "judge", "finished"},      # 1.1.0 E3: out of sprint.py
            basecheck: {"check", "run_cli"},
            initconfig: {"run"},
        }
        for mod, names in want.items():
            have = {n for n, f in vars(mod).items() if inspect.isfunction(f) and f.__module__ == mod.__name__ and not n.startswith("_")}
            self.assertTrue(names <= have, (mod.__name__, names - have))
            for n in names:
                self.assertTrue(getattr(mod, n).__doc__, f"{mod.__name__}.{n}")
        green = S.load_schema("base-green")["properties"]["problem"]["enum"]
        self.assertEqual(tuple(green[:-1]), basecheck.PROBLEMS)

    def test_tests_of_shells(self):
        """The data classes of the shells work and refuse what the contract refuses."""
        from gxengine import basecheck, sprintdag
        self.assertEqual(sprintdag.Member(101, 100, "goal"), sprintdag.Member(101, 100, "goal"))
        for bad in ((0,), (True,), ("1",), (1, 0), (1, None, "epic")):
            with self.assertRaises(sprintdag.SprintTableError):
                sprintdag.Member(*bad)
        with self.assertRaises(ValueError):
            sprintdag.DepVerdict("blocked")
        with self.assertRaises(ValueError):
            sprintdag.DepVerdict("default", block="upstream")
        with self.assertRaises(ValueError):
            sprintdag.DepVerdict("stack")
        with self.assertRaises(ValueError):
            basecheck.BaseCheckResult(True, red=["test"])
        with self.assertRaises(ValueError):
            basecheck.BaseCheckResult(False, problem="other")


class Stage3Grammar(unittest.TestCase):
    """The stage-3 grammar parts frozen here; the earlier stages keep refusing them."""

    def proc(self, **step):
        p = load("contracts", "procedure.example.json")
        p["steps"][3].update(step)
        return p

    def test_path_token_is_a_whole_item(self):
        for key in ("inputs", "outputs"):
            for ok in ("{path:test-code}", "{path:safety-net}"):
                self.assertTrue(S.is_valid(self.proc(**{key: [ok]}), "procedure"), (key, ok))
            for bad in ("{path:verification}", "x/{path:test-code}", "{path:test-code}/x", "{path:}"):
                self.assertFalse(S.is_valid(self.proc(**{key: [bad]}), "procedure"), (key, bad))

    def test_earlier_stages_refuse_the_stage3_grammar(self):
        from gxengine import procedure
        for step in ({"outputs": ["{path:test-code}"]}, {"inputs": ["in:repro-evidence.md"]},
                     {"inputs": ["in:blocking-discoveries.md"]}, {"inputs": ["in:pr-review.md"]}):
            for stage in (1, 2):
                with self.subTest(step=step, stage=stage):
                    self.assertTrue(procedure.check(self.proc(**step), None, stage=stage))
        tail = {"id": "followups", "op": "create-followups"}
        p = self.proc()
        p["steps"].append(tail)
        for stage in (1, 2):
            self.assertTrue([e for e in procedure.check(p, None, stage=stage) if "create-followups" in e])
        p["steps"][-1] = {"id": "children", "op": "create-children"}
        self.assertTrue([e for e in procedure.check(p, None, stage=3) if "create-children" in e], "epic ops stay refused")

    def test_repo_config_stage3_keys(self):
        base = load("contracts", "repo-config.example.json")

        def ok(**kw):
            c = copy.deepcopy(base)
            c.update(kw)
            return S.is_valid(c, "repo-config")
        self.assertTrue(ok(followups_dry_run=True))
        self.assertFalse(ok(followups_dry_run="yes"))
        self.assertTrue(ok(irreversible_levels={"hard-to-revert": "proceed"}))
        self.assertFalse(ok(irreversible_levels={"other": "proceed"}))
        self.assertFalse(ok(irreversible_levels={"hard-to-revert": "ignore"}))
        self.assertTrue(ok(path_rules=[{"kind": "test-code", "globs": ["test/**"]}]))
        self.assertFalse(ok(path_rules=[{"kind": "test-code", "globs": []}]), "an empty rule would make a template own nothing")
        self.assertFalse(ok(path_rules=[{"kind": "verification", "globs": [], "category": "image"}]))
        self.assertFalse(ok(allowed_models=["gpt"]))
        self.assertFalse(ok(allowed_efforts=["ultra"]))

    def test_leader_input_sections_by_stage(self):
        """Stage 3 needs its sections; a stage-2 object needs none of them."""
        s3 = load("contracts", "leader-input.stage3-done-gate.example.json")
        for key in ("defer", "removal", "add_limit", "pr_review"):
            o = copy.deepcopy(s3)
            del o[key]
            self.assertFalse(S.is_valid(o, "leader-input"), key)
        for key in ("included_fixes", "followup_candidates", "deferred_rows"):
            o = copy.deepcopy(s3)
            del o["done_gate"][key]
            self.assertFalse(S.is_valid(o, "leader-input"), key)
        o = copy.deepcopy(s3)
        del o["done_gate"]["requests"][0]["outcome"]
        self.assertFalse(S.is_valid(o, "leader-input"))
        o = copy.deepcopy(s3)
        del o["allowed"]["narrowed"][0]["field"]
        self.assertFalse(S.is_valid(o, "leader-input"), "a reason that removes nothing names its field")
        pg = load("contracts", "leader-input.stage3-plan-gate.example.json")
        self.assertEqual(pg["plan_gate"]["templates"], [])
        pg["stage"] = 2
        self.assertFalse(S.is_valid(pg, "leader-input"), "stage 2 always has a template")

    def test_facts_evidence(self):
        f = load("contracts", "facts.stage3-repro-red.example.json")
        for key in ("scope", "overlay", "globs", "end_tree"):
            o = copy.deepcopy(f)
            del o["run"]["evidence"][key]
            self.assertFalse(S.is_valid(o, "facts"), key)

    def test_state_core_unchanged(self):
        """Scope V1: no change of a fixed core field (README "Changing a contract" 2)."""
        st = S.load_schema("state")
        self.assertEqual(st["required"], ["format", "issue", "revision", "steps", "last_head"])
        self.assertEqual(st["$defs"]["step"]["required"], ["id", "status", "latest_attempt"])
        self.assertEqual(st["properties"]["format"], {"const": 1})
        core = {k: st["properties"][k] for k in ("format", "issue", "revision", "steps")}
        self.assertEqual(core["steps"], {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/step"}})


class SchemaShapes(unittest.TestCase):
    def test_review_result_extends_work_result_identically(self):
        work, review = S.load_schema("result-work"), S.load_schema("result-review")
        for key, val in work["properties"].items():
            self.assertEqual(review["properties"][key], val, key)
        self.assertEqual(set(review["required"]) - set(work["required"]), {"verdict", "reviewed", "checks", "findings"})

    def test_stage3_results_extend_the_stage2_ones(self):
        work, review = S.load_schema("result-work-s3"), S.load_schema("result-review-s3")
        for key, val in work["properties"].items():
            if key not in ("golden_reasons", "exceptions"):       # E33, 1.2.0 D2: work roles only
                self.assertEqual(review["properties"][key], val, key)
        self.assertEqual(set(work["properties"]) - set(review["properties"]), {"golden_reasons", "exceptions"})
        for s3, s2 in ((work, "result-work"), (review, "result-review")):
            old = S.load_schema(s2)
            # 1.2.0 D2: `exceptions` is the one optional property (features.disclosure; results.result_schema drops it
            # when the switch is off). 1.2.0 R5: and `notes` (features.work-notes), work and review alike
            self.assertEqual(set(s3["properties"]) - set(s3["required"]),
                             {"exceptions", "notes"} if s3 is work else {"notes"})
            self.assertLessEqual(set(s3["required"]), set(s3["properties"]))
            self.assertEqual(S.schema_tokens(s3), set(codes.RESULT_SCHEMA_TOKENS))
            for key, val in old["properties"].items():
                if key != "requests":
                    self.assertEqual(s3["properties"][key], val, key)

    def test_stage3_result_refuses_a_step_outside_the_catalog(self):
        ex = load("contracts", "result-work-s3.example.json")
        for step in ("fix-discovery", "pnpm test", "lint", ""):
            bad = copy.deepcopy(ex["answer"])
            bad["requests"][0]["step"] = step
            self.assertFalse(S.is_valid(bad, filled("result-work-s3", ex["fill"])), step)      # TC6

    def test_result_schemas_stay_in_the_structured_output_subset(self):
        allowed = S.ANNOTATIONS | {"type", "properties", "required", "additionalProperties", "items", "enum"}

        def walk(node, path):
            if isinstance(node, dict):
                for k, v in node.items():
                    if k in ("properties",):
                        for pk, pv in v.items():
                            walk(pv, f"{path}/{pk}")
                        continue
                    self.assertIn(k, allowed, f"{path}: {k}")
                    walk(v, f"{path}/{k}")
        for name in ("result-work", "result-review", *TEMPLATE_NAMES):
            walk(S.load_schema(name), name)

    def test_leader_answers_share_the_common_envelope(self):
        common = S.load_schema("leader-answer")
        for name in LEADER_ANSWER_NAMES[1:] + S3_LEADER_ANSWER_NAMES:
            sch = S.load_schema(name)
            with self.subTest(name=name):
                for key, val in common["properties"].items():
                    self.assertEqual(sch["properties"][key], val, key)
                self.assertEqual(sch["required"][:len(common["required"])], common["required"])
                self.assertEqual(set(sch["required"]), set(sch["properties"]), "every field required (§2.0)")
                self.assertFalse(sch["additionalProperties"])

    def test_filled_leader_schema_refuses_answers_outside_the_enum(self):
        ex = load("contracts", "leader-answer-plan-gate.example.json")
        fill = dict(ex["fill"], **{"{answers}": ["rerun", "escalate"]})     # plan narrowed away
        sch = filled("leader-answer-plan-gate", fill)
        self.assertFalse(S.is_valid(ex["answer"], sch))
        bad = copy.deepcopy(ex["answer"])
        bad["requirements"][0]["row"] = "R9"
        self.assertFalse(S.is_valid(bad, filled("leader-answer-plan-gate", ex["fill"])))
        bad = copy.deepcopy(ex["answer"])
        bad["reason"] = "looks-fine"
        self.assertFalse(S.is_valid(bad, filled("leader-answer-plan-gate", ex["fill"])))

    def test_empty_id_list_drops_the_field(self):
        ex = load("contracts", "leader-answer-done-gate.example.json")
        sch = filled("leader-answer-done-gate", dict(ex["fill"], **{"{discovery_ids}": []}))
        self.assertNotIn("discoveries", sch["properties"])
        self.assertNotIn("discoveries", sch["required"])
        ans = {k: v for k, v in ex["answer"].items() if k != "discoveries"}
        S.validate(ans, sch)
        sch = filled("leader-answer", dict(load("contracts", "leader-answer.example.json")["fill"], **{"{rerun_steps}": []}))
        self.assertEqual(sch["properties"]["step"]["enum"], [None], "no rerun target → step can only be null")

    def test_stage3_empty_lists_drop_their_fields(self):
        """No usable template → no `plan`; no rerun / no row → no `session` / `defer`; no F id → no included_fixes."""
        ex = load("contracts", "leader-answer-plan-gate-s3.example.json")
        sch = filled("leader-answer-plan-gate-s3", dict(ex["fill"], **{"{templates}": [], "{answers}": ["rerun", "escalate"]}))
        self.assertNotIn("plan", sch["properties"])
        self.assertNotIn("plan", sch["required"])
        sch = filled("leader-answer-plan-gate-s3", dict(ex["fill"], **{"{catalog_steps}": []}))
        self.assertNotIn("adjust", sch["properties"]["plan"]["properties"])
        self.assertNotIn("adjust", sch["properties"]["plan"]["required"])
        ex = load("contracts", "leader-answer-s3.example.json")
        limit = dict(ex["fill"], **{"{answers}": ["continue", "escalate"], "{rerun_steps}": [], "{human_answers}": ["continue", "escalate"],
                                    "{human_rerun_steps}": [], "{requirement_rows}": [], "{models}": [], "{efforts}": [],
                                    "{close_reasons}": []})
        sch = filled("leader-answer-s3", limit)           # step-add-limit
        self.assertEqual(list(sch["properties"]), ["answer", "reason", "step", "note", "recommendation"])
        self.assertNotIn("close", filled("leader-answer-s3", ex["fill"])["properties"])          # not offered (K8-3)
        sch = filled("leader-answer-s3", dict(ex["fill"], **{"{close_reasons}": codes.CloseReason.values(),
                                                             "{answers}": ["rerun", "close-as-decided", "escalate"]}))
        S.validate(dict(ex["answer"], answer="close-as-decided", reason="already-decided", step=None, session=None,
                        close={"reason": "completed"}), sch)
        self.assertFalse(S.is_valid(ex["answer"], sch), "close is required where it is offered (null otherwise)")

    def test_allow_test_changes_where_offered(self):
        """1.1.3 (jli #274): `{test_change_bases}` = the TestChangeBasis values offers `allow_test_changes` (required,
        null = none); [] drops it — the three -s3 templates alike."""
        entry = {"path": "test/a_test.ts", "basis": "moved", "ac": None, "reason": "moved to test/b_test.ts"}
        for name in ("leader-answer-s3", "leader-answer-plan-gate-s3", "leader-answer-done-gate-s3"):
            with self.subTest(name=name):
                ex = load("contracts", f"{name}.example.json")
                self.assertNotIn("allow_test_changes", filled(name, ex["fill"])["properties"])
                sch = filled(name, dict(ex["fill"], **{"{test_change_bases}": codes.TestChangeBasis.values()}))
                self.assertIn("allow_test_changes", sch["required"])
                S.validate(dict(ex["answer"], allow_test_changes=None), sch)
                S.validate(dict(ex["answer"], allow_test_changes=[entry]), sch)
                self.assertFalse(S.is_valid(ex["answer"], sch), "required where it is offered (null otherwise)")
                self.assertFalse(S.is_valid(dict(ex["answer"], allow_test_changes=[dict(entry, basis="dismissed")]), sch))
                self.assertFalse(S.is_valid(dict(ex["answer"], allow_test_changes=[dict(entry, extra=1)]), sch))
        ex = load("contracts", "leader-answer-done-gate-s3.example.json")
        sch = filled("leader-answer-done-gate-s3", dict(ex["fill"], **{"{fix_ids}": [], "{candidate_issues}": [], "{dispositions}": ["ignore"]}))
        self.assertNotIn("included_fixes", sch["properties"])
        self.assertEqual(sch["properties"]["discoveries"]["items"]["properties"]["duplicate_of"]["enum"], [None])
        ex = load("contracts", "leader-answer-step-removal.example.json")
        sch = filled("leader-answer-step-removal", dict(ex["fill"], **{"{skippable_steps}": [], "{answers}": ["continue", "escalate"]}))
        self.assertEqual(sch["properties"]["skip_step"]["enum"], [None])
        self.assertFalse(S.is_valid(ex["answer"], sch))

    def test_template_and_procedure_share_step_definitions(self):
        self.assertEqual(S.load_schema("template")["$defs"], S.load_schema("procedure")["$defs"])

    def test_state_core_fields_match_store(self):
        from gxengine import store
        st = S.load_schema("state")
        self.assertEqual(set(st["required"]), set(store.STATE_CORE_FIELDS))
        self.assertEqual(set(st["$defs"]["step"]["required"]), set(store.STATE_STEP_CORE_FIELDS))


class RenderFixtures(unittest.TestCase):
    """The example input → output of the render functions (§6.2, §7.6, F1–F3). Frozen keys."""

    NAMES = ("judge-design.json", "work-developer.json", "run-test.json", "work-developer-exceptions.json")
    ROLE_NAMES = ("judge-design.json", "work-developer.json", "work-developer-exceptions.json")

    def fx(self, name):
        return load("render", name)

    def test_fixture_shape(self):
        for name in self.NAMES:
            fx = self.fx(name)
            with self.subTest(name=name):
                self.assertEqual(set(fx), {"format", "description", "input", "base_env", "bins", "files", "expected"})
                kind = fx["input"]["kind"]
                want = {"settings", "argv", "env"} if kind == "role" else {"srt", "argv", "env"}
                self.assertEqual(set(fx["expected"]), want)
                self.assertTrue(set(fx["input"]["paths"]) >= set(render.PLACEHOLDERS) - {"srt_tmpdir", "in_dir", "base_sha"})
                if kind == "role":   # 1.0.2: a role session's gate hook gets the Issue base
                    self.assertIn("base_sha", fx["input"]["paths"])

    def test_role_argv_contract(self):
        for name in self.ROLE_NAMES:
            fx = self.fx(name)
            argv, inp = fx["expected"]["argv"], fx["input"]
            with self.subTest(name=name):
                self.assertEqual(argv[:3], [fx["bins"]["claude"], "-p", inp["instruction"]])
                self.assertEqual(tuple(argv[3:3 + len(render.CLAUDE_FIXED_FLAGS)]), render.CLAUDE_FIXED_FLAGS)
                for flag in render.FORBIDDEN_FLAGS:
                    self.assertNotIn(flag, argv)

                def val(flag):
                    return argv[argv.index(flag) + 1]
                self.assertEqual(val("--settings"), fx["files"]["settings"])
                self.assertEqual(val("--tools"), ",".join(defaults.TOOLS[inp["role_class"]]))
                self.assertEqual(val("--permission-mode"), "default")
                body = dict(S.load_schema(inp["json_schema"]))
                for k in render.CLI_SCHEMA_DROP:    # P4: the real CLI refuses the 2020-12 meta-schema
                    body.pop(k, None)
                schema_text = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
                self.assertEqual(val("--json-schema"), schema_text,
                                 "the schema file passed verbatim (compact) without $schema / $id")
                self.assertEqual(val("--append-system-prompt"), inp["system_prompt"])
                self.assertEqual(val("--model"), inp["model"])

    def test_role_settings_contract(self):
        for name in self.ROLE_NAMES:
            fx = self.fx(name)
            st, inp = fx["expected"]["settings"], fx["input"]
            with self.subTest(name=name):
                self.assertEqual(set(st), {"permissions", "sandbox", "hooks", "attribution"})
                self.assertEqual(st["attribution"], {"commit": "", "pr": ""})       # 1.0.4: no Co-authored-by
                for k, v in defaults.SANDBOX_FIXED.items():
                    self.assertEqual(st["sandbox"][k], v, k)
                self.assertEqual(set(st["sandbox"]["filesystem"]), {"denyRead", "allowRead", "allowWrite", "denyWrite"})
                self.assertEqual(st["sandbox"]["filesystem"]["allowRead"], [inp["paths"]["in_dir"]])
                allow, deny = st["permissions"]["allow"], st["permissions"]["deny"]
                self.assertFalse([r for r in allow if r.startswith("Write(")], "write allows are Edit(...) (F1)")
                self.assertIn(f"Read(/{inp['paths']['in_dir']}/**)", allow)
                for rule in defaults.AUX_BASH_DENY + ("WebFetch", "WebSearch"):
                    self.assertIn(rule, deny)
                wt = inp["paths"]["worktree"]
                self.assertIn(f"Edit(/{wt}/.claude/**)", deny)
                self.assertIn(f"Edit(/{wt}/docs/specs/42/procedure.yaml)", deny)
                self.assertIn(f"Read(/{inp['paths']['home']}/.config/gh/**)", deny)
                self.assertNotIn(f"Read(/{inp['paths']['home']}/.gitconfig)", deny)
                self.assertFalse([r for r in deny if r.startswith("Read(") and r.endswith("/records/**)")],
                                 "a deny on the whole records folder would beat the in/ allow")
                hook = st["hooks"]["PreToolUse"][0]
                self.assertEqual(hook["matcher"], "Bash")
                self.assertIn(inp["paths"]["plugin_root"] + "/skills/gld/gates/gate_precommit.py", hook["hooks"][0]["command"])
                if inp["role_class"] == "judge":
                    self.assertNotIn("Bash", allow)
                    self.assertEqual(st["sandbox"]["network"]["allowedDomains"], [])
                else:
                    self.assertIn("Bash", allow)
                    self.assertEqual(st["sandbox"]["network"]["allowedDomains"], inp["config"]["registry_hosts"])
                # P5 F2: the approved exceptions in Claude Code's own keys — developer only, exactly true
                exc = inp["config"].get("sandbox_exceptions") or {}
                extra_sb = set(st["sandbox"]) - set(defaults.SANDBOX_FIXED) - {"filesystem", "network"}
                extra_net = set(st["sandbox"]["network"]) - {"allowedDomains"}
                self.assertEqual(extra_sb, {"enableWeakerNetworkIsolation"} if exc.get("weaker_network_isolation") else set())
                self.assertEqual(extra_net, {"allowLocalBinding"} if exc.get("allow_local_binding") else set())
                self.assertIn(st["sandbox"].get("enableWeakerNetworkIsolation"), (None, True))
                self.assertIn(st["sandbox"]["network"].get("allowLocalBinding"), (None, True))
                if exc.get("allow_write"):
                    self.assertEqual(inp["role_class"], "work")
                    ut = inp["paths"]["user_tmp"]
                    self.assertIn(ut, st["sandbox"]["filesystem"]["allowWrite"])
                    self.assertIn(f"{ut}/**/.git", st["sandbox"]["filesystem"]["denyWrite"])
                    self.assertIn(f"Edit(/{ut}/**/.git)", deny)
                    self.assertFalse([r for r in allow if ut in r], "Bash only: no Edit allow for an extra root")

    def test_env_contract(self):
        for name in self.NAMES:
            fx = self.fx(name)
            env = fx["expected"]["env"]
            with self.subTest(name=name):
                import fnmatch
                for k in env:
                    if k in defaults.ENV_SESSION_SET:
                        continue
                    self.assertFalse(any(fnmatch.fnmatchcase(k, p) for p in defaults.ENV_SCRUB_PATTERNS), k)
                if fx["input"]["kind"] == "role":
                    for k, v in defaults.ENV_SESSION_SET.items():
                        self.assertEqual(env[k], v)
                    self.assertEqual(env["BASH_MAX_TIMEOUT_MS"], str(fx["input"]["bash_timeout_ms"]))
                    self.assertIn("CLAUDE_CONFIG_DIR", env)
                else:
                    self.assertNotIn("CLAUDE_CONFIG_DIR", env)
                    self.assertTrue(env["TMPDIR"].startswith(defaults.SRT_TMP_PREFIX))

    def test_srt_contract(self):
        fx = self.fx("run-test.json")
        srt, argv, inp = fx["expected"]["srt"], fx["expected"]["argv"], fx["input"]
        self.assertEqual(set(srt["network"]), {"allowedDomains", "deniedDomains"}, "srt refuses a config without deniedDomains (F0)")
        self.assertEqual(set(srt["filesystem"]), {"denyRead", "allowRead", "allowWrite", "denyWrite"})
        self.assertEqual(argv[:4], [fx["bins"]["srt"], "--settings", fx["files"]["srt"], "-c"])
        self.assertTrue(argv[4].startswith("export TMPDIR="), "the command's TMPDIR is set inside -c (F0)")
        self.assertTrue(argv[4].endswith(inp["command"]))
        role = self.fx("work-developer.json")["expected"]["settings"]["sandbox"]["filesystem"]
        self.assertEqual(srt["filesystem"]["denyRead"], role["denyRead"], "a run gets the developer's boundary (§7.1)")
        tmp_git = "/Users/u/.gld/tmp/acme/app/42/**/.git"       # 1.0.1 git-in-tmp: render.RUN_TMP_GIT_FREE
        self.assertIn(tmp_git, role["denyWrite"])
        self.assertEqual(srt["filesystem"]["denyWrite"], [p for p in role["denyWrite"] if p != tmp_git])

    def test_snapshot_when_implemented(self):
        """U5 acceptance: render(...) reproduces every fixture. Skipped while render is a stub."""
        for name in self.NAMES:
            fx = self.fx(name)
            with self.subTest(name=name):
                try:
                    inp = render.RenderInput.from_json(fx["input"])
                    got = render.render(inp, fx["base_env"], fx["bins"], fx["files"])
                except NotImplementedError:
                    self.skipTest("render is a stub until U5")
                self.assertEqual(got, fx["expected"])


# --- module boundaries ------------------------------------------------------------

LAYERS = {
    # L0 foundation
    "codes": 0, "defaults": 0, "schema": 0, "fsafe": 0, "streamjson": 0, "globs": 0, "features": 0,
    "jsontext": 0,                                                              # C11 (1.1.0)
    # L1 files and data
    "paths": 1, "store": 1, "procedure": 1, "repoconfig": 1, "acparse": 1,
    "catalog": 1, "ladder": 1,                                                  # stage 3 (V1)
    "sprintdag": 1, "issuerefs": 1,                                             # stage 4 (V1)
    "epicgraph": 1,                                                             # 1.1.0 E2
    "localprovider": 1,                                                         # 1.5.6 L2 A1: the local model as a
                                                                                # session's server (values only)
    # L2 boundary and the outside world
    "render": 2, "gitops": 2, "outbound": 2, "github": 2, "canary": 2, "instructions": 2,
    "sprinttracker": 2,                                                         # stage 4 (V1)
    "codequery": 2,                                                             # 1.2.0 R4a: gldq (read-only queries)
    "browserbox": 2,                                                            # 1.4.2: the e2e run's Chromium
    "localllm": 2,                                                              # 1.3.0 L1: the local model (Ollama, loopback)
    "knowledge": 2,                                                             # 1.3.0 K1: the knowledge store
    "knowsearch": 1,                                                            # 1.3.0 K1: knowledge search (pure)
    # L3 step mechanics
    "statemachine": 3, "facts": 3, "session": 3, "runner": 3, "results": 3, "rules": 3, "budget": 3, "prbody": 3,
    "leader": 3,
    "testchange": 3, "mutation": 3,                                             # stage 4 (V1)
    "incidents": 3,                                                             # readiness R1
    "history": 3,                                                               # readiness E4
    "digest": 3,                                                                # 1.2.0 EV2
    "reviewreuse": 3,                                                           # 1.1.0 cost lever 1
    "ghfacts": 3,                                                               # 1.1.11 in:github-facts.md
    "worknotes": 3,                                                             # 1.2.0 R5: work notes
    "llmtasks": 3,                                                              # 1.3.0 L2: the local model's tasks (pure)
    "knowingest": 3,                                                            # 1.3.0 K1: knowledge collection
    "health": 3,                                                                # 1.4.0 H1: code health (pure)
    # L4 orchestration
    "lifecycle": 4, "driver": 4, "cli": 4, "canaryrun": 4,
    "sprint": 4, "basecheck": 4, "initconfig": 4,                               # stage 4 (V1)
    "retention": 4,                                                             # readiness R1
    "channel": 4,                                                               # readiness T1 R4-14, single name
    "initharness": 4,                                                           # readiness T2
    "harnesswrite": 3,                 # 1.4.2 hwrite: init / update writes (the edition's parts injected by initharness)
    "triage": 4,                                                                # 1.2.0 TR2
    "rollback": 4,                                                              # 1.2.0 RB1
    "worktrees": 4,                                                             # 1.5.9 W: Issue worktrees removed
    "localseat": 4,                                                             # 1.5.11 R2: the local model's seat of a run
    "memberrun": 4,                                                             # 1.1.0 E3
    "epic": 4,                                                                  # 1.1.0 E4
    "epicinteg": 4,                                                             # 1.1.0 E5
    "measure": 4,                                                               # 1.2.0 M1: engine.py metrics
    "replay": 4,                                                                # 1.2.0 M2: engine.py replay
    "evalset": 4,                                                               # 1.2.0 M10a: engine.py evalset
    "evalgh": 4,                                                                # 1.2.0 M10b: the evaluation run's fake GitHub
    "evalrun": 4,                                                               # 1.2.0 M10b: engine.py evalset run
    "sprintfacts": 4,                                                           # 1.2.0 M9: engine.py sprint facts
    "evolvesig": 4,                                                             # 1.2.0 E1: engine.py evolve signals
    "evolverules": 4,                                                           # 1.2.0 E2: engine.py evolve rules
    "evolvepr": 4,                                                              # 1.2.0 E5: engine.py evolve worktree|commit|pr
    "stagesim": 4,                                                              # 1.2.0 L4: engine.py stages simulate
    "feed": 4,                                                                  # 1.3.0 D1: engine.py feed (read only)
    "dashboard": 4,                                                             # 1.3.0 D1: engine.py dashboard
    "evalhidden": 4,                                                            # 1.3.0 V2: the hidden tests of a case
    "evalcompare": 4,                                                           # 1.3.0 V8: engine.py evalset compare
    "experiments": 4,                                                           # 1.3.0 V9: engine.py experiment
    "aftermath": 4,                                                             # 1.3.0 V11: engine.py metrics aftermath
    "llmwork": 4,                                                               # 1.3.0 L3: engine.py llm
    "humanevidence": 4,                                                         # 1.3.0 E2: the human evidence envelope
    "evidencehelper": 4,                                                        # 1.3.0 E2: engine.py evidence run
    "goals": 4,                                                                 # 1.4.0 G1: a repository's goals
    "watch": 4,                                                                 # 1.4.0 G1: watch (findings, no model)
    "watchrun": 4,                                                              # 1.4.0 G1: engine.py watch
    "evolveissues": 4,                                                          # 1.4.0 G1: engine.py evolve issues
    "flowqueue": 3,                                                             # 1.4.0 F1-3: the flow's queue (pure)
    "flow": 4,                                                                  # 1.4.0 F1: engine.py flow
    "tune": 3,                                                                  # 1.5.0: the flow's small adjustments
    "aftercare": 3,                                                             # 1.5.6 G7: the flow's after-the-PR work
    "boardcards": 3,                                                            # 1.5.7 B: the sprint board's cards
    "healthscan": 4,                                                            # 1.4.0 H1: engine.py health
    "maintenance": 1,                                                           # 1.5.0 item 2: the maintenance slot
                                                                                # (pure: codes, defaults only)
    "maintscan": 4,                                                             # 1.5.0 item 2: engine.py maintenance
    "methodstats": 4,                                                           # 1.4.0 H1: method statistics
    "replay_variants": 3,       # 1.2.0 M2: the named variants; D4: L3 by its imports (instructions, policy.disclosure)
    "overrides": 3,             # 1.4.0 P1: repository contract overrides (reads instructions' texts, policy tables)
    "artifacts": 1,                                                             # 1.2.0 S3: the artifact registry
    "roles": 1,                                                                 # 1.2.0 R1: the role profiles
    "policy": 1,                # 1.2.0 S5: the package gxengine/policy/ (codes, defaults, globs only — PolicyLayer)
    "complexity": 1,                                                            # 1.2.0 M6: the numbers of a diff (pure)
    "procmerge": 1,                                                             # 1.5.14 U: a procedure copy's merge (pure)
    "comments": 1,                                                              # 1.3.0 C1: the comments of a diff (pure)
    "contracts": 2,             # 1.2.0 D3: the step contracts the engine reads (asks catalog's positions)
    "steps": 3,                 # 1.2.0 D3: the package gxengine/steps/ — checker modules, loaded by contracts only
    "basepr": 3,                # 1.5.11 S: a person's stack — dev --base PR (GitHub reads; sprintdag's stack rule)
    "preflight": 3,             # 1.5.14 N10: engine.py preflight — can gh read the repository (two gh reads)
}
SAME_LAYER = {
    ("comments", "complexity"),                                                 # 1.3.0 C1: its patch parser, kind_of
    ("defaults", "codes"), ("globs", "codes"), ("globs", "defaults"),
    ("store", "paths"),
    ("procedure", "catalog"),                                                   # stage 3 (V1)
    ("procedure", "roles"), ("catalog", "roles"), ("ladder", "roles"),           # 1.2.0 R2: a role's class, model
    ("outbound", "gitops"), ("github", "outbound"), ("canary", "render"),
    ("results", "facts"), ("results", "statemachine"), ("rules", "statemachine"), ("prbody", "facts"),
    ("leader", "session"), ("leader", "facts"), ("leader", "statemachine"),     # stage 2 (V1)
    ("leader", "testchange"),                                                   # 1.1.4: stopped.test_moves' gate counts
    ("driver", "lifecycle"), ("cli", "driver"), ("cli", "lifecycle"),
    ("driver", "canaryrun"), ("cli", "canaryrun"),
    # stage 4 (V1). `sprint` imports no driver (H1): a member is a child process.
    ("sprinttracker", "github"), ("mutation", "runner"),
    ("epicgraph", "sprintdag"),                                                 # 1.1.0 E2: one child's base
    ("sprint", "lifecycle"), ("sprint", "basecheck"),
    ("initconfig", "basecheck"), ("initconfig", "canaryrun"),
    ("cli", "sprint"), ("cli", "initconfig"), ("cli", "basecheck"),
    # readiness R1: records cleanup reads the engines' locks
    ("retention", "lifecycle"), ("cli", "retention"),
    # readiness T1 R4-14 → single name: the old channel file's notice
    ("cli", "channel"),
    # readiness T2: role files, the 0.98.x migration — the edition values decide; init's settings part is shared
    ("initharness", "channel"), ("initharness", "initconfig"), ("cli", "initharness"),
    ("cli", "triage"),                                                          # 1.2.0 TR2: engine.py triage
    ("triage", "canaryrun"),                                                    # 1.2.0 TR3: the judge canary record
    ("digest", "budget"),                                                       # 1.2.0 EV2: the run's cost, re-read
    ("rollback", "lifecycle"), ("cli", "rollback"),                             # 1.2.0 RB1: the Issue lock
    ("sprint", "memberrun"), ("memberrun", "lifecycle"),                        # 1.1.0 E3: one member engine
    ("memberrun", "basecheck"),                                                 # 1.4.0 F1-2: the supervisors' base check
    ("epic", "memberrun"), ("epic", "lifecycle"), ("driver", "epic"), ("cli", "epic"),   # 1.1.0 E4 (no driver in epic)
    ("epicinteg", "canaryrun"), ("driver", "epicinteg"),                        # 1.1.0 E5: the judge canary record
    ("sprint", "epic"),                                                         # 1.1.0 E6: sprint check's epic note
    ("cli", "measure"),                                                         # 1.2.0 M1: engine.py metrics
    ("cli", "sprintfacts"), ("sprintfacts", "measure"),                         # 1.2.0 M9: the gh budget (M5's)
    ("sprintfacts", "memberrun"),                                               # and local_facts (the dep rule)
    ("cli", "evalset"), ("evalset", "replay"),                                  # 1.2.0 M10a: engine.py evalset; the
                                                                                # M2 comparer (replay.compare_session)
    ("evalset", "measure"),                                                     # 1.2.0 M10a: propose reads the records
                                                                                # with measure.scan
    ("cli", "evalrun"), ("evalrun", "evalset"), ("evalrun", "evalgh"),         # 1.2.0 M10b: engine.py evalset run;
    ("evalrun", "replay"), ("evalrun", "measure"),                              # the cases / results, the fake GitHub,
                                                                                # the git and record readers, the facts
    ("cli", "evolvesig"), ("evolvesig", "measure"),                             # 1.2.0 E1: engine.py evolve signals;
                                                                                # the stops, PR quality and gh budget (M5)
    ("cli", "evolverules"),                                                     # 1.2.0 E2: engine.py evolve rules
    ("cli", "evolvepr"), ("evolvepr", "evolvesig"), ("evolvepr", "basecheck"),  # 1.2.0 E5: the PR path; the proposal
                                                                                # check, consumed.jsonl; the green record
    ("cli", "stagesim"), ("stagesim", "measure"),                               # 1.2.0 L4: engine.py stages simulate
    ("cli", "replay"), ("replay", "canaryrun"),                                 # 1.2.0 M2: engine.py replay; the judge
                                                                                # canary record (as triage)
    ("cli", "feed"), ("feed", "driver"), ("feed", "lifecycle"), ("feed", "cli"),  # 1.3.0 D1: feed issue (as status;
                                                                                # cli._base_features, imported late)
    ("feed", "sprint"),                                                         # 1.3.0 D1: feed sprint (status_report)
    ("cli", "dashboard"), ("dashboard", "feed"), ("dashboard", "lifecycle"),    # 1.3.0 D1: engine.py dashboard
    ("feed", "dashboard"),                                                      # 1.3.0 D1: feed watch (its loop is there)
    ("evalhidden", "replay"),                                                   # 1.3.0 V2: replay's git (read only)
    ("evalset", "evalhidden"),                                                  # 1.3.0 V3: propose --from-merged
    ("evalrun", "evalhidden"),                                                  # 1.3.0 V4: evalset hidden verify
    ("cli", "evalcompare"), ("evalcompare", "evalset"), ("evalrun", "evalcompare"),  # 1.3.0 V8: evalset compare;
                                                                                # the control key in run.json
    ("cli", "experiments"), ("experiments", "evalcompare"),                     # 1.3.0 V9: engine.py experiment;
                                                                                # the verdict names
    ("cli", "aftermath"), ("aftermath", "measure"),                             # 1.3.0 V11: metrics aftermath; the
                                                                                # PR line, who_of, scan, gh budget
    ("evolvesig", "aftermath"),                                                 # 1.3.0 V13: features.evolve-aftermath
    ("cli", "llmwork"), ("llmwork", "feed"),                                    # 1.3.0 L3: engine.py llm; its inputs are
                                                                                # the feed's (story_source, failure_sources)
    ("evolvesig", "llmwork"),                                                   # 1.3.0 L8: review items' llm_kind (as
                                                                                # measure's stop hints, imported late)
    ("measure", "llmwork"),                                                     # 1.3.0 L7: metrics' stop hints (cache,
                                                                                # requests — imported late, never a call)
    ("llmwork", "lifecycle"),                                                   # 1.3.0 L6: llm worker --detach
                                                                                # (spawn_detached, engine_argv — as dashboard)
    ("evalrun", "lifecycle"),                                                   # 1.5.0 oe7: evalset run --detach
                                                                                # (spawn_detached, process_start — as llmwork)
    ("knowingest", "incidents"),                                                # 1.3.0 K1: redact_text on every item text
    ("cli", "evidencehelper"), ("evidencehelper", "humanevidence"),             # 1.3.0 E2: engine.py evidence run; the
                                                                                # request, key, plan and envelope
    ("driver", "humanevidence"), ("cli", "humanevidence"),                      # 1.3.0 E2: the request at the stop;
                                                                                # the status line's helper line
    ("cli", "goals"), ("goals", "measure"),                                     # 1.4.0 G1: engine.py goals show; the
                                                                                # default line (measure._resolve, _git)
    ("cli", "watchrun"), ("cli", "watch"), ("watchrun", "watch"),               # 1.4.0 G1 W2: engine.py watch; the
    ("watchrun", "measure"), ("watchrun", "evolvesig"),                         # decisions; the stops (scan, classify);
                                                                                # reruns, aftermath, knowledge
    ("watchrun", "dashboard"), ("watchrun", "lifecycle"),                       # 1.4.0 G1 W3: watch wait — the
                                                                                # watcher's fingerprint and lock
    ("cli", "evolveissues"), ("evolveissues", "evolvepr"),                      # 1.4.0 G1 GP5: engine.py evolve issues;
    ("evolveissues", "evolvesig"), ("evolveissues", "triage"),                  # the run folder and its check, the
                                                                                # issue kind, triage's clue words
    ("watchrun", "experiments"), ("watchrun", "feed"),                          # 1.4.0 G1 W5: experiment new's w:
                                                                                # evidence written back; heavy_run
    ("cli", "flow"), ("flow", "memberrun"), ("flow", "lifecycle"),              # 1.4.0 F1-3: engine.py flow; finished,
                                                                                # the live Issue locks
    ("flow", "basecheck"),                                                      # 1.4.0 F1-4: the supervisor's base check
    ("flow", "sprintfacts"),                                                    # 1.4.0 F1-7: flow facts uses sprint
                                                                                # facts' definitions (_review, _span)
    ("cli", "healthscan"), ("healthscan", "measure"),                           # 1.4.0 H1: engine.py health; the
                                                                                # default line and its git reads (M6's)
    ("driver", "healthscan"),                                                   # 1.4.0 H1-8: health-facts — the base
                                                                                # snapshot (load / scan), the head measured
    ("methodstats", "measure"), ("methodstats", "stagesim"),                    # 1.4.0 H1-6: the records (scan,
                                                                                # review effect), the rule drops
    ("cli", "methodstats"),                                                     # 1.4.0 H1-7: metrics methods
    ("replay", "healthscan"),                                                   # 1.4.0 H1-12: the health variant's
                                                                                # snapshots of then (measure_commit)
    ("healthscan", "evolveissues"),                                             # 1.4.0 merge 2: health propose's drafts
                                                                                # through the proposal-issue device
    ("evolvesig", "methodstats"), ("evolvesig", "healthscan"),                  # 1.4.0 merge 2 H1-10: evolve signals'
    ("evolvesig", "evolveissues"),                                              # method-stats / health / health-rejected
                                                                                # sources (late imports)
    ("evolvepr", "methodstats"),                                                # 1.4.0 merge 2 H1-11: evolve pr's
                                                                                # method-ledger line
    ("cli", "maintscan"), ("maintscan", "basecheck"),                           # 1.5.0 item 2: engine.py maintenance;
                                                                                # commands.audit / outdated run as a
                                                                                # base check runs a command (collect)
    ("worktrees", "lifecycle"),                                                 # 1.5.9 W: the Issue lock (an engine on
                                                                                # it keeps its worktree; held to remove)
    ("retention", "worktrees"),                                                 # 1.5.9 W: records prune — the member's
                                                                                # worktree first (worktrees.remove)
    ("flow", "worktrees"),                                                      # 1.5.9 W: the tick's after_pr, handed
                                                                                # to aftercare (L3: no lifecycle there)
    ("driver", "worktrees"),                                                    # 1.5.9 W ③: dead runs' temporary
                                                                                # trees at a run's start and end
    ("cli", "worktrees"),                                                       # 1.5.9 W: engine.py records worktrees
    ("evolvepr", "worktrees"),                                                  # 1.5.9 E: the next evolve run's start
                                                                                # removes a merged run's worktree
    ("driver", "localseat"),                                                    # 1.5.11 R2: a run's local seat (the
                                                                                # one way the run reaches the model)
}

# 1.2.0 S1: the second table — the target layer of every module (design target-design §1.1). Report only: nothing
# here decides an import; tests/test_architecture_baseline.py counts the imports this table calls wrong (upward, or
# same-layer inside core / policy / steps) and fails only when that count grows. A module §1.1 does not name is marked
# "(S1)": its layer is this table's reading. A new module gets a row here as well as in LAYERS.
TARGET_LAYERS = {
    # base
    "codes": "base", "defaults": "base", "schema": "base", "fsafe": "base", "globs": "base", "jsontext": "base",
    "features": "base",
    # infra
    "paths": "infra", "store": "infra", "gitops": "infra", "github": "infra", "outbound": "infra", "render": "infra",
    "session": "infra", "streamjson": "infra", "canary": "infra", "repoconfig": "infra",
    "acparse": "infra", "catalog": "infra", "ladder": "infra", "sprintdag": "infra", "issuerefs": "infra",  # (S1)
    "roles": "infra",                                            # 1.2.0 R1: the role profiles (read, as repoconfig)
    "codequery": "infra",                                        # 1.2.0 R4a: gldq, read-only git queries
    "localllm": "infra",                                         # 1.3.0 L1: the local model client (as github)
    "localprovider": "infra",                                    # 1.5.6 L2 A1: a local session's values (as paths)
    "browserbox": "infra",                                       # 1.4.2: the e2e run's Chromium (a process, its sandbox)
    "knowledge": "infra",                                        # 1.3.0 K1: the knowledge store (local records)
    "knowsearch": "infra",                                       # 1.3.0 K1: knowledge search (pure)
    "epicgraph": "infra", "sprinttracker": "infra", "ghfacts": "infra", "history": "infra",                # (S1)
    # core
    "statemachine": "core", "procedure": "core", "lifecycle": "core", "budget": "core", "reviewreuse": "core",
    "facts": "core",                                                                                       # (S1)
    "artifacts": "core",                                         # 1.2.0 S3: the artifact registry (target-design §1)
    "contracts": "core",                                         # 1.2.0 D3: core/contracts.py of target-design §1
    "procmerge": "core",                                         # 1.5.14 U: beside procedure (templates, pure)
    # policy
    "testchange": "policy", "rules": "policy",
    "policy": "policy",                                          # 1.2.0 S5: the package gxengine/policy/
    "complexity": "policy",                                      # 1.2.0 M6: shared by measure and (D5) disclosure
    "comments": "policy",                                        # 1.3.0 C1: beside complexity (disclosure)
    # steps
    "runner": "steps", "leader": "steps",
    "results": "steps", "mutation": "steps", "instructions": "steps", "prbody": "steps",                   # (S1)
    "steps": "steps",                                            # 1.2.0 D3: the package gxengine/steps/
    "worknotes": "steps",                                        # 1.2.0 R5: work notes (checked, given on)
    "knowingest": "apps",                                        # 1.3.0 K1: knowledge collection (records → items)
    # apps
    "cli": "apps", "sprint": "apps", "epic": "apps", "epicinteg": "apps", "memberrun": "apps", "triage": "apps",
    "initconfig": "apps", "initharness": "apps", "harnesswrite": "apps", "canaryrun": "apps", "rollback": "apps", "retention": "apps",
    "worktrees": "apps",                                         # 1.5.9 W: the engine's Issue worktrees removed (git, locks)
    "preflight": "apps",                                         # 1.5.14 N10: engine.py preflight (gh reads)
    "localseat": "apps",                                         # 1.5.11 R2: the local model's seat of an engine run
    "channel": "apps", "basecheck": "apps", "digest": "apps", "incidents": "apps",
    "driver": "apps", "measure": "apps",                         # (S1) driver: apps until its loop moves to core
    "replay": "apps", "replay_variants": "apps",                 # 1.2.0 M2: the R0 tool and its variants
    "evalset": "apps",                                           # 1.2.0 M10a: the evaluation set
    "evalgh": "apps",                                            # 1.2.0 M10b: the evaluation run's fake GitHub
    "evalrun": "apps",                                           # 1.2.0 M10b: the evaluation set runner
    "sprintfacts": "apps",                                       # 1.2.0 M9: engine.py sprint facts (read only)
    "evolvesig": "apps",                                         # 1.2.0 E1: engine.py evolve signals (read only)
    "evolverules": "apps",                                       # 1.2.0 E2: engine.py evolve rules (read only)
    "evolvepr": "apps",                                          # 1.2.0 E5: engine.py evolve worktree|commit|pr
    "stagesim": "apps",                                          # 1.2.0 L4: engine.py stages simulate (read only)
    "feed": "apps",                                              # 1.3.0 D1: engine.py feed (read only)
    "dashboard": "apps",                                         # 1.3.0 D1: engine.py dashboard (pages of the feed)
    "evalhidden": "apps",                                        # 1.3.0 V2: the hidden tests of an evaluation case
    "evalcompare": "apps",                                       # 1.3.0 V8: control against variant (the noise rule)
    "experiments": "apps",                                       # 1.3.0 V9: the engine's experiment ledger
    "aftermath": "apps",                                         # 1.3.0 V11: after the merge (read only)
    "llmtasks": "apps",                                          # 1.3.0 L2: the local model's tasks (a display's)
    "llmwork": "apps",                                           # 1.3.0 L3: engine.py llm (settings, batch, cache)
    "humanevidence": "apps",                                     # 1.3.0 E2: request, key, envelope, verify (judges with
                                                                 # runner's table — above steps)
    "evidencehelper": "apps",                                    # 1.3.0 E2: engine.py evidence run (a person's terminal)
    "overrides": "apps",                                         # 1.4.0 P1: repository contract overrides (reads
                                                                 # instructions' texts and the policy tables)
    "goals": "apps",                                             # 1.4.0 G1: a repository's goals (engine.py goals)
    "watch": "apps",                                             # 1.4.0 G1: watch — the engine's repeated problems
    "watchrun": "apps",                                          # 1.4.0 G1: engine.py watch (the ledger, the inputs)
    "evolveissues": "apps",                                      # 1.4.0 G1: engine.py evolve issues (proposal issues)
    "flowqueue": "apps",                                         # 1.4.0 F1-3: the flow's queue (pure, its rules)
    "flow": "apps",                                              # 1.4.0 F1: engine.py flow (the supervisor, its views)
    "tune": "apps",                                              # 1.5.0 item 1: the flow's small adjustments (pure, its ledger)
    "aftercare": "apps",                                         # 1.5.6 G7: the flow's after-the-PR work (GitHub, its ledger)
    "boardcards": "apps",                                        # 1.5.7 B: the sprint board's cards (GitHub, its ledger)
    "health": "apps",                                            # 1.4.0 H1: code health of a tree (pure, as llmtasks)
    "healthscan": "apps",                                        # 1.4.0 H1: engine.py health (snapshots, engine home)
    "methodstats": "apps",                                       # 1.4.0 H1: template x step statistics (records)
    "maintenance": "apps",                                       # 1.5.0 item 2: the maintenance slot (pure, its rules)
    "maintscan": "apps",                                         # 1.5.0 item 2: engine.py maintenance (the collector)
    "basepr": "apps",                                            # 1.5.11 S: a person's stack (dev --base PR)
}


def internal_imports(path):
    """(gxengine modules, other top-level modules) a source file imports. 1.2.0 D1: in a file of a package
    (gxengine/policy/), `from . import x` / `from .x import y` is the package itself (a sibling module), not the
    top-level gxengine module x."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    here = os.path.dirname(os.path.abspath(path))
    package = os.path.basename(here) if os.path.dirname(here) == os.path.abspath(PKG) else None
    out, ext = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level == 1 and package:
                out.add(package)
            elif node.level >= 1:
                if node.module:
                    out.add(node.module.split(".")[0])
                else:
                    out.update(a.name for a in node.names)
            elif node.module and node.module.split(".")[0] == "gxengine":
                rest = node.module.split(".")[1:]
                out.update(rest[:1] or [a.name for a in node.names])
            elif node.module:
                ext.add(node.module.split(".")[0])
        elif isinstance(node, ast.Import):
            for a in node.names:
                top = a.name.split(".")[0]
                if top == "gxengine":
                    out.add(a.name.split(".")[1])
                else:
                    ext.add(top)
    return out, ext


def package_files(mod):
    """The source files of a gxengine module: <mod>.py, or every .py of the package <mod>/ (1.2.0 S5: policy)."""
    d = os.path.join(PKG, mod)
    if os.path.isdir(d):
        return [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".py")]
    return [os.path.join(PKG, mod + ".py")]


def engine_modules():
    """Every gxengine module: the top-level files and the packages (a folder with __init__.py)."""
    return {f[:-3] for f in os.listdir(PKG) if f.endswith(".py") and f != "__init__.py"} | \
        {f for f in os.listdir(PKG) if os.path.isfile(os.path.join(PKG, f, "__init__.py"))}


class ModuleBoundaries(unittest.TestCase):
    def test_every_module_has_a_layer(self):
        self.assertEqual(engine_modules(), set(LAYERS), "add new modules to LAYERS here and to the README map")

    def test_every_module_has_a_target_layer(self):
        """1.2.0 S1: the second table names every module once, with one of the six target layers."""
        self.assertEqual(set(TARGET_LAYERS), set(LAYERS), "add new modules to TARGET_LAYERS too")
        self.assertEqual(set(TARGET_LAYERS.values()) - {"base", "infra", "core", "policy", "steps", "apps"}, set())

    def test_dependency_direction(self):
        for mod, layer in LAYERS.items():
            deps = set().union(*(internal_imports(f)[0] for f in package_files(mod))) - {mod}
            for dep in deps:
                with self.subTest(mod=mod, dep=dep):
                    self.assertIn(dep, LAYERS, f"{mod} imports unknown gxengine module {dep}")
                    ok = LAYERS[dep] < layer or (mod, dep) in SAME_LAYER
                    self.assertTrue(ok, f"{mod} (L{layer}) may not import {dep} (L{LAYERS[dep]})")

    def test_no_module_defines_a_name_twice(self):
        """1.2.0: TR4 added a second github.close_issue that silently replaced close-as-decided's (other arguments)."""
        for f in sorted(os.listdir(PKG)):
            if not f.endswith(".py"):
                continue
            with open(os.path.join(PKG, f), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            seen = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
            with self.subTest(module=f):
                self.assertEqual(sorted({n for n in seen if seen.count(n) > 1}), [])

    def test_the_supervisor_imports_no_driver(self):
        """H1 (stage 4): sprint / basecheck / initconfig never call run_issue — one path for a member."""
        for mod in ("sprint", "basecheck", "initconfig", "sprinttracker", "sprintdag", "flow", "flowqueue"):
            deps, _ = internal_imports(os.path.join(PKG, mod + ".py"))
            self.assertFalse({"driver", "cli"} & deps, mod)

    def test_an_engine_run_never_reaches_the_local_model(self):
        """1.3.0 L3 (v130/l1-local-llm-design.md §2.3 R8): the engine's run path imports no local model module — the
        driver, the sprint supervisor and the member engine never call, wait for or read it; the feed reads the
        cache through llmtasks only (pure), the dashboard draws the feed. 1.5.11 R2: one door — the driver's local
        seat (features.local-test-cases) is localseat, the one run-path module that imports localllm / llmtasks; it
        never imports llmwork (the step-1 worker, the batch, the cache writer) and no run-path module imports it but
        the driver."""
        llm = {"localllm", "llmwork"}
        for mod in ("driver", "sprint", "memberrun", "epic", "epicinteg", "lifecycle", "runner", "leader", "session",
                    "statemachine", "results", "facts", "basecheck"):
            deps = set().union(*(internal_imports(f)[0] for f in package_files(mod)))
            with self.subTest(mod=mod):
                self.assertFalse((llm | {"llmtasks"}) & deps)
        for mod in ("feed", "dashboard"):
            deps = set().union(*(internal_imports(f)[0] for f in package_files(mod)))
            with self.subTest(mod=mod):
                self.assertFalse(llm & deps)
        seat = set().union(*(internal_imports(f)[0] for f in package_files("localseat")))
        self.assertNotIn("llmwork", seat)
        self.assertNotIn("driver", seat)
        users = {m for m in LAYERS if m != "localseat"
                 and "localseat" in set().union(*(internal_imports(f)[0] for f in package_files(m)))}
        self.assertEqual(users, {"driver"}, "the driver is the one module that reaches the local seat")

    def test_the_local_provider_sends_nothing(self):
        """1.5.6 L2 A1 (v153/l2-local-llm-stage2-design.md §3.1, §3.4): localprovider is the one module render and
        session reach of the local model, and only as values — it imports no network, process or local-model module
        (the calls are localllm.Client's). 1.5.11 R2: the driver's calls (the server, the lock, the relay) are
        localseat's (test above); render / session still reach it through this module alone."""
        deps, ext = internal_imports(os.path.join(PKG, "localprovider.py"))
        self.assertEqual(deps, {"defaults"})
        self.assertLessEqual(ext, {"json", "math", "os", "re", "urllib"}, "no http / socket / subprocess")
        with open(os.path.join(PKG, "localprovider.py"), encoding="utf-8") as f:
            self.assertNotIn("urllib.request", f.read())

    def test_standard_library_only(self):
        files = [os.path.join(PKG, "__init__.py")] + [f for mod in LAYERS for f in package_files(mod)]
        for sub in ("scripts", "tools", os.path.join("tests", "helpers"), os.path.join("tests", "fakes", "bin")):
            d = os.path.join(ENGINE, sub)
            files += [os.path.join(d, f) for f in os.listdir(d) if f.endswith(".py") or "bin" in sub]
        files.append(os.path.join(ENGINE, "engine.py"))
        for path in files:
            _, ext = internal_imports(path)
            with self.subTest(path=os.path.relpath(path, ENGINE)):
                self.assertFalse(ext - set(sys.stdlib_module_names) - {"gxengine", "tests"}, ext)

    def test_every_module_imports(self):
        import importlib
        for mod in LAYERS:
            with self.subTest(mod=mod):
                importlib.import_module(f"gxengine.{mod}")


class PolicyLayer(unittest.TestCase):
    """1.2.0 S5: the `policy` layer of target-design §1 / §4 — gxengine/policy/ is the shared rules. It imports base /
    infra / core modules only (§4.2: "core's types and infra"), never a step module or the driver; no base / infra /
    core module imports it (R2: the core asks policy through a port, never by import)."""

    BELOW = ("base", "infra", "core")

    def test_policy_imports_only_lower_layers(self):
        ok = {m for m, layer in TARGET_LAYERS.items() if layer in self.BELOW}
        for f in package_files("policy"):
            deps, ext = internal_imports(f)
            with self.subTest(file=os.path.relpath(f, PKG)):
                self.assertEqual(deps - ok - {"policy"}, set(),
                                 "a policy module imports base / infra / core only (and its sibling policy modules)")
                self.assertFalse(ext - set(sys.stdlib_module_names) - {"gxengine"}, ext)

    def test_lower_layers_do_not_import_policy(self):
        for mod, layer in TARGET_LAYERS.items():
            if layer in self.BELOW and mod != "policy":
                deps = set().union(*(internal_imports(f)[0] for f in package_files(mod)))
                with self.subTest(mod=mod):
                    self.assertNotIn("policy", deps)

    def test_policy_modules_import(self):
        import importlib
        for f in package_files("policy"):
            name = os.path.basename(f)[:-3]
            if name != "__init__":
                importlib.import_module(f"gxengine.policy.{name}")

    def test_policy_names_no_step(self):
        """target-design §6 R4: core / policy code holds no step name. The S1 counter (tests/helpers/architecture)
        reads gxengine/*.py only, so it is run here on the package. One site is known: paths.PathClass.issue_test
        repeats runner's 1.1.6 rule "a test-code rule matches" — a path rule kind the counter counts because
        templates name `{path:test-code}`. It may only go down."""
        from tests.helpers import architecture as A
        cl = A._Classifier()
        hits = []
        for f in package_files("policy"):
            with open(f, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            v = A._SpecialCases(cl)
            v.visit(tree)
            sets, every = A._local_name_sets(cl, tree)
            w = A._SameKind(cl, every)
            w.visit(tree)
            hits += [(os.path.basename(f), h[1], h[2]) for h in v.hits + w.hits]
        self.assertLessEqual(len(hits), 1, hits)
        self.assertTrue(all(h == ("paths.py", "issue_test", "test-code") for h in hits), hits)


class SignalPrefixes(unittest.TestCase):
    """1.4.0 merge 3: the head of an evolve signal id is made in one module (evolvesig, every `_signal(` call) and
    listed once (evolvesig.SIGNAL_SOURCE_PREFIXES); what reads heads uses that list — evolvepr.SIGNAL_PREFIXES (what
    `evolve pr` marks consumed: a head missing there stays open for ever and keeps a flow's evolve_due true), the
    evidence pattern of schemas/evolve-proposal.schema.json, METHOD_EVIDENCE_PREFIXES and the evolve documents. A new
    source that adds a head and forgets the list, or a reader that misses a head, fails here."""

    @staticmethod
    def _head(node, funcs):
        """The literal start of an id expression: an f-string's first part, "x:" + …, ids(<id>) (the _Ids
        wrapper), or what a module function (memory_id) returns."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            first = node.values[0] if node.values else None
            return first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return SignalPrefixes._head(node.left, funcs)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            f = funcs.get(node.func.id)
            if f is not None:
                got = {SignalPrefixes._head(n.value, funcs) for n in ast.walk(f)
                       if isinstance(n, ast.Return) and n.value is not None}
                return got.pop() if len(got) == 1 else None
            return SignalPrefixes._head(node.args[0], funcs) if node.args else None
        return None

    def made(self):
        """[(line, head, source or None)] of every `_signal(` call of evolvesig."""
        from gxengine import evolvesig
        with open(os.path.join(PKG, "evolvesig.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
        out = []
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_signal"):
                continue
            head = self._head(n.args[0], funcs)
            src = n.args[2] if len(n.args) > 2 else None
            if isinstance(src, ast.Constant):
                src = src.value
            elif isinstance(src, ast.Name) and isinstance(getattr(evolvesig, src.id, None), str):
                src = getattr(evolvesig, src.id)
            else:
                src = None                          # the memory reader passes its source as a variable
            out.append((n.lineno, head[:head.index(":") + 1] if head and ":" in head else head, src))
        return out

    def test_every_made_head_is_listed_under_its_source(self):
        from gxengine import evolvesig
        made = self.made()
        self.assertGreaterEqual(len(made), 13)
        for line, head, src in made:
            self.assertIn(head, evolvesig.SIGNAL_PREFIXES, f"evolvesig.py:{line}: id head {head!r} is not in "
                                                            "SIGNAL_SOURCE_PREFIXES")
            if src is not None:
                self.assertIn(head, evolvesig.SIGNAL_SOURCE_PREFIXES.get(src, ()), f"evolvesig.py:{line}: {src}")
        self.assertEqual(set(evolvesig.SIGNAL_PREFIXES), {h for _, h, _ in made}, "a listed head nothing makes")
        self.assertLessEqual(set(evolvesig.SOURCES), set(evolvesig.SIGNAL_SOURCE_PREFIXES))

    def test_the_readers_use_the_one_list(self):
        from gxengine import evolvepr, evolvesig
        self.assertIs(evolvepr.SIGNAL_PREFIXES, evolvesig.SIGNAL_PREFIXES)
        self.assertLessEqual(set(evolvesig.METHOD_EVIDENCE_PREFIXES), set(evolvesig.SIGNAL_PREFIXES))
        self.assertFalse(set(evolvesig.SIGNAL_PREFIXES) & set(evolvesig.SCAN_EVIDENCE_PREFIXES
                                                              + evolvesig.GOAL_EVIDENCE_PREFIXES + ("rule:",)))

    def test_the_proposal_schema_takes_every_head(self):
        import re
        from gxengine import evolvesig
        ev = S.load_schema("evolve-proposal")["$defs"]["evidence_id"]["pattern"]
        group = re.match(r"\^\(\?:\(\?:([a-z|-]+)\):", ev)
        self.assertIsNotNone(group, ev)
        self.assertEqual(set(group.group(1).split("|")) - {"rule"}, {h[:-1] for h in evolvesig.SIGNAL_PREFIXES})
        for h in evolvesig.SIGNAL_PREFIXES:
            self.assertRegex(h + "a:1#2", ev)

    def test_the_documents_name_every_head(self):
        import re
        from gxengine import evolvesig
        cmds = os.path.join(os.path.dirname(ENGINE), "commands")
        with open(os.path.join(cmds, "evolve.md"), encoding="utf-8") as f:
            evidence = next(l for l in f if l.startswith("- `evidence` — "))
        with open(os.path.join(cmds, "engine", "evolve.md"), encoding="utf-8") as f:
            consumed = next(p for p in re.split(r"\n\s*\n", f.read()) if "appended to `consumed.jsonl`" in p)
        for h in evolvesig.SIGNAL_PREFIXES:
            self.assertIn(f"`{h}`", evidence, "commands/evolve.md Phase 3 `evidence`")
            self.assertIn(f"`{h}`", consumed, "commands/engine/evolve.md `evolve pr`")


if __name__ == "__main__":
    unittest.main()
