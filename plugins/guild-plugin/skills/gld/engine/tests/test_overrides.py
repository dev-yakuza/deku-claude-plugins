"""1.4.0 P1 — repository contract overrides: the file, the allow-list, the direction, the text and the freshness
(gxengine/overrides.py, schemas/contract-override, data/overrides/catalog.json)."""

import json
import unittest

from gxengine import overrides as O


def entry(eid="ov-1", target="task:review-tests", op="append", **kw):
    e = {"id": eid, "target": target, "op": op, "against": {"plugin": "1.4.0", "sha256": "0" * 64},
         "why": "three review comments on goldens", "by": "evolve #41"}
    if op == "append" and "text" not in kw and "value" not in kw:
        e["text"] = f"text/{eid}.md"
    e.update(kw)
    return e


def blobs(entries, texts=None, raw=None):
    files = {O.MANIFEST_PATH: raw if raw is not None else json.dumps({"format": 1, "entries": entries})}
    for e in entries:
        if "text" in e:
            files[f"{O.CONTRACTS_DIR}/{e['text']}"] = (texts or {}).get(e["id"], "- Update the goldens too.\n")
    return files.get


def current(e):
    return dict(e, against={"plugin": "1.4.0", "sha256": O.plugin_sha(e["target"])})


class Parse(unittest.TestCase):
    def test_no_file_is_none(self):
        self.assertIsNone(O.parse(lambda rel: None))
        self.assertIsNone(O.evaluate(None))

    def test_a_valid_file(self):
        m = O.parse(blobs([entry()]))
        self.assertEqual(m["problems"], [])
        self.assertEqual(m["texts"], {"ov-1": "- Update the goldens too.\n"})
        self.assertEqual(len(m["sha256"]), 64)

    def test_not_json_or_schema(self):
        self.assertIn("not JSON", O.parse(blobs([], raw="{"))["problems"][0])
        m = O.parse(blobs([], raw=json.dumps({"format": 2, "entries": []})))
        self.assertTrue(m["problems"])
        bad = entry(by="someone")
        self.assertTrue(O.parse(blobs([bad]))["problems"])
        rep = O.evaluate(O.parse(blobs([entry(), bad])))
        self.assertTrue(rep["invalid"])
        self.assertEqual(rep["rows"], [], "a file that does not fit the schema has no entries")

    def test_duplicates_and_missing_text(self):
        m = O.parse(blobs([entry(), entry()]))
        self.assertTrue(any("used twice" in p for p in m["problems"]))
        m = O.parse(blobs([entry(), entry("ov-2")]))
        self.assertTrue(any("one per target and op" in p for p in m["problems"]))
        self.assertTrue(O.evaluate(m)["invalid"])
        self.assertTrue(all(r["verdict"] == O.INVALID for r in O.evaluate(m)["rows"]))
        files = {O.MANIFEST_PATH: json.dumps({"format": 1, "entries": [entry()]})}
        self.assertTrue(any("is not there" in p for p in O.parse(files.get)["problems"]))


class Allowed(unittest.TestCase):
    def test_unknown_targets_are_skipped_not_refused(self):
        for target in ("frames:work", "policy:judgment", "task:no-such-step", "limit:absolute-budget",
                       "limit:no-such", "step:review-tests.on_fail", "step:review-tests.role", "method:no-kind"):
            with self.subTest(target=target):
                self.assertEqual(O.allowed(entry(target=target, op="set", value=1)), (False, []))

    def test_removals_replacements_and_raises_are_invalid(self):
        for e in (entry(op="replace"), entry(target="step:review-tests.checks", op="remove", value=["test-quality"]),
                  entry(target="stage-select.always", op="remove", value=["qa"]),
                  entry(target="limit:on-fail", op="add", value=["3"])):
            with self.subTest(e=e):
                known, probs = O.allowed(e)
                self.assertTrue(known)
                self.assertTrue(probs)

    def test_values(self):
        ok = [entry(target="step:review-tests.checks", op="add", value=["regression-proof"]),
              entry(target="step:review-tests.reads", op="add", value=["docs/testing.md", "in:repo-facts.md",
                                                                       "docs/specs/{issue}/design.md"]),
              entry(target="stage-select.always", op="add", value=["reproduce"]),
              entry(target="limit:on-fail", op="set", value=1),
              entry(target="method:test", op="add", text="text/method-golden-first.md")]
        for e in ok:
            with self.subTest(e=e):
                self.assertEqual(O.allowed(e), (True, []))
        bad = [entry(target="step:review-tests.checks", op="add", value=["my-own-check"]),
               entry(target="step:review-tests.reads", op="add", value=[".claude/guild/config.json"]),
               entry(target="step:review-tests.reads", op="add", value=["docs/../.claude/x"]),
               entry(target="step:review-tests.reads", op="add", value=["lib/a.dart"]),
               entry(target="step:review-tests.reads", op="add", value=["in:secret.md"]),
               entry(target="stage-select.always", op="add", value=["verify-gate"]),
               entry(target="method:test", op="add", text="text/golden.md"),
               entry(target="method:test", op="add", text="text/method-tdd.md"),          # P8: a plugin method's id
               entry(target="method:test", op="add", text="text/method-Bad_Id.md"),
               entry(target="task:review-tests", op="append", text="text/ov-1.md", value=["x"]),
               entry(target="limit:on-fail", op="set", value=["1"])]
        for e in bad:
            with self.subTest(e=e):
                known, probs = O.allowed(e)
                self.assertTrue(known)
                self.assertTrue(probs, e)

    def test_always_rechecks_the_stage_table(self):
        t = O.stagesmod.table()
        named = sorted({s for r in t.get("rules") or () for s in r["steps"]} & set(O.template_steps()))
        self.assertTrue(named, "a rule names a template step")
        known, probs = O.allowed(entry(target="stage-select.always", op="add", value=named[:1]))
        self.assertTrue(known)
        self.assertTrue(any("always kept" in p for p in probs), probs)


class Direction(unittest.TestCase):
    def test_counts(self):
        pv = O.plugin_value("limit:on-fail")
        self.assertEqual(O.direction(entry(target="limit:on-fail", op="set", value=pv - 1), pv), [])
        self.assertTrue(O.direction(entry(target="limit:on-fail", op="set", value=pv + 1), pv))
        self.assertTrue(O.direction(entry(target="limit:on-fail", op="set", value=0), pv))
        self.assertTrue(O.direction(entry(target="limit:on-fail", op="set", value=1.5), pv))
        self.assertTrue(O.direction(entry(target="limit:on-fail", op="set", value={"attended": 1}), pv))

    def test_usd_by_mode(self):
        pv = O.plugin_value("limit:soft-budget")
        half = {m: round(v * 0.6, 2) for m, v in pv.items()}
        self.assertEqual(O.direction(entry(target="limit:soft-budget", op="set", value=half), pv), [])
        self.assertTrue(O.direction(entry(target="limit:soft-budget", op="set", value=5), pv))
        low = {m: round(v * 0.3, 2) for m, v in pv.items()}
        self.assertTrue(O.direction(entry(target="limit:soft-budget", op="set", value=low), pv))
        self.assertTrue(O.direction(entry(target="limit:soft-budget", op="set", value=dict(half, attended=999)), pv))
        self.assertEqual(O.direction(entry(), None), [])


class Text(unittest.TestCase):
    def test_problems(self):
        self.assertEqual(O.text_problems("- Check that every golden file changed with its test.\n### Golden files\n"),
                         [])
        for text in ("see {{engine-checks}}", "run it with --no-verify", "run make test || true and go on", "mark it test.skip(",
                     "# Work instruction — fixed rules", "## Task", "### Required checks", "#### Your answer",
                     "### Review step rules (mine)"):
            with self.subTest(text=text):
                self.assertTrue(O.text_problems(text))
        self.assertTrue(O.text_problems("x" * 3000, 2048))

    def test_size_per_entry_and_per_step(self):
        e1, e2, e3, e4 = (entry(f"ov-{n}") for n in (1, 2, 3, 4))
        e2["target"] = e3["target"] = e4["target"] = "task:review-tests"
        e2["op"] = e3["op"] = e4["op"] = "append"
        big = "- " + "x" * 3000 + "\n"
        rep = O.evaluate(O.parse(blobs([e1], {"ov-1": big})))
        self.assertTrue(rep["invalid"])
        # four appends to one step of 2 KB each: the step's 6 KB pass (the schema allows one per target and op, so
        # the step total is checked over different steps' entries — here one entry each of three steps is fine)
        ok = [current(entry(f"ov-{n}", target=f"task:{s}")) for n, s in enumerate(("review-tests", "qa", "design"))]
        rep = O.evaluate(O.parse(blobs(ok, {e["id"]: "- " + "y" * 1900 + "\n" for e in ok})))
        self.assertFalse(rep["invalid"], rep)


class Freshness(unittest.TestCase):
    def test_four_kinds(self):
        e = current(entry())
        self.assertEqual(O.freshness(e, O.plugin_sha(e["target"])), O.CURRENT)
        self.assertEqual(O.freshness(entry(), O.plugin_sha("task:review-tests")), O.STALE)
        lim = entry(target="limit:on-fail", op="set", value=1)
        self.assertEqual(O.freshness(lim, "f" * 64, 2), O.STALE)
        self.assertEqual(O.freshness(lim, "f" * 64, 1), O.REDUNDANT, "the plugin is already that strict")
        self.assertEqual(O.freshness(dict(lim, value=2), "f" * 64, 1), O.REDUNDANT)
        same = dict(lim, against={"plugin": "1.4.0", "sha256": "f" * 64})
        self.assertEqual(O.freshness(same, "f" * 64, 2), O.CURRENT)
        self.assertEqual(O.freshness(dict(same, value=2), "f" * 64, 2), O.REDUNDANT, "equal: tightens nothing")
        rep = O.evaluate(O.parse(blobs([entry(target="frames:work", op="append")])))
        self.assertEqual([r["verdict"] for r in rep["rows"]], [O.UNKNOWN_TARGET])
        self.assertFalse(rep["invalid"])
        self.assertEqual(rep["skipped"], [{"id": "ov-1", "reason": O.UNKNOWN_TARGET}])

    def test_evaluate(self):
        es = [current(entry()), entry("ov-2", target="step:qa.checks", op="add", value=["regression-proof"]),
              current(entry("ov-3", target="limit:on-fail", op="set", value=O.plugin_value("limit:on-fail"))),
              entry("ov-4", target="policy:judgment", op="set", value=1)]
        rep = O.evaluate(O.parse(blobs(es)))
        self.assertEqual([r["verdict"] for r in rep["rows"]], [O.CURRENT, O.STALE, O.REDUNDANT, O.UNKNOWN_TARGET])
        self.assertEqual(rep["applied"], ["ov-1", "ov-2"])
        self.assertFalse(rep["invalid"])
        self.assertEqual([e["id"] for e in O.applied_entries(O.parse(blobs(es)), rep)], ["ov-1", "ov-2"])
        rep = O.evaluate(O.parse(blobs([current(entry(target="limit:on-fail", op="set", value=9))])))
        self.assertTrue(rep["invalid"], "a raise against today's plugin contract")
        rep = O.evaluate(O.parse(blobs([entry(target="limit:on-fail", op="set", value=9)])))
        self.assertEqual(rep["rows"][0]["verdict"], O.REDUNDANT, "written against another contract: nothing to do")
        rep = O.evaluate(O.parse(blobs([current(entry(target="limit:on-fail", op="set", value=9))])))
        self.assertTrue(O.problems_of(rep))

    def test_plugin_sha_is_stable_and_target_bound(self):
        self.assertEqual(O.plugin_sha("task:qa"), O.plugin_sha("task:qa"))
        self.assertNotEqual(O.plugin_sha("task:qa"), O.plugin_sha("task:design"))
        self.assertNotEqual(O.plugin_sha("step:qa.checks"), O.plugin_sha("step:qa.reads"))
        with self.assertRaises(KeyError):
            O.plugin_sha("frames:work")


class Apply(unittest.TestCase):
    """1.4.0 P6: the step adds on a template, the always list."""

    def test_checks_and_reads(self):
        raw = O.instructions.load_default_template("feature")
        es = [entry("ov-1", "step:review-tests.checks", "add", value=["regression-proof", "test-quality"]),
              entry("ov-2", "step:design.reads", "add", value=["docs/arch.md"]),
              entry("ov-3", "step:design.checks", "add", value=["design-conformance"]),
              entry("ov-4", "step:test.reads", "add", value=["docs/x.md"]),
              entry("ov-5", "task:design", "append")]
        got, touched = O.apply_steps(raw, es)
        steps = {s["id"]: s for s in got["steps"]}
        before = {s["id"]: s for s in raw["steps"]}
        self.assertEqual(steps["review-tests"]["checks"], before["review-tests"]["checks"] + ["regression-proof"])
        self.assertEqual(steps["design"]["inputs"], before["design"]["inputs"] + ["docs/arch.md"])
        self.assertNotIn("checks", steps["design"], "no check on a step without checks (it stays no review)")
        self.assertEqual(steps["test"], before["test"], "no read on a step without a role")
        self.assertEqual(touched, {"review-tests": ["ov-1"], "design": ["ov-2"]})
        self.assertIsNot(got, raw)
        self.assertEqual(O.apply_steps(raw, [es[-1]]), (raw, {}))
        from gxengine import procedure
        self.assertEqual(procedure.template_errors(got, 4), [], "the result passes the template rules")

    def test_always(self):
        self.assertEqual(O.always_added([entry("ov-1", "stage-select.always", "add", value=["reproduce", "fix"]),
                                         entry("ov-2", "task:qa", "append")]), ["fix", "reproduce"])
        self.assertEqual(O.always_added(None), [])

    def test_limit_values(self):
        """1.4.0 P7: {cap: value} of the limit sets — a count as an integer, a USD cap by mode."""
        es = [entry("ov-1", "limit:leader-calls", "set", value=3.0),
              entry("ov-2", "limit:soft-budget", "set", value={"attended": 30, "unattended": 10.5}),
              entry("ov-3", "step:design.reads", "add", value=["docs/a.md"])]
        got = O.limit_values(es)
        self.assertEqual(got, {"leader-calls": 3, "soft-budget": {"attended": 30.0, "unattended": 10.5}})
        self.assertIs(type(got["leader-calls"]), int)
        self.assertEqual(O.limit_values(None), {})

    def test_method_rows(self):
        """1.4.0 P8: the repository methods of the method adds — the id from the text's file name, its text and why."""
        es = [entry("ov-1", "method:bug", "add", text="text/method-log-first.md"),
              entry("ov-2", "task:design", "append")]
        texts = {"ov-1": "# Logs first\n", "ov-2": "x"}
        self.assertEqual(O.method_rows(es, texts), [{"kind": "bug", "id": "log-first", "why": es[0]["why"],
                                                     "text": "# Logs first\n", "entry": "ov-1"}])
        self.assertEqual(O.method_rows(None, {}), [])


def records_with(root, repo, issues):
    """A records folder: issues = [(N, created_at, applied ids, [(step, brief overrides ids, result checks)])]."""
    owner, name = repo.split("/")
    import os
    for n, at, applied, sessions in issues:
        d = os.path.join(root, owner, name, str(n))
        os.makedirs(d, exist_ok=True)
        st = {"created_at": at}
        if applied is not None:
            st["overrides"] = {"switch": True, "commit": "c" * 40, "manifest_blob": "b" * 40, "applied": applied,
                               "skipped": [], "plugin_version": "1.4.0"}
        with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
            json.dump(st, f)
        for i, (step, ids, checks) in enumerate(sessions, 1):
            a = os.path.join(d, "runs", step, str(i))
            os.makedirs(a, exist_ok=True)
            with open(os.path.join(a, "brief.json"), "w", encoding="utf-8") as f:
                json.dump({"step": step, **({"overrides": {"ids": ids}} if ids else {})}, f)
            if checks is not None:
                with open(os.path.join(a, "result.json"), "w", encoding="utf-8") as f:
                    json.dump({"checks": checks}, f)


class Reach(unittest.TestCase):
    """1.4.0 P14: each entry's reach in the records — Issues, sessions, the window, failed added checks, unreached."""

    def test_reach(self):
        import os
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        es = [entry("ov-1", "step:review-tests.checks", "add", value=["regression-proof"]),
              entry("ov-2", "task:qa", "append"),
              entry("ov-3", "limit:followups", "set", value=1),
              entry("ov-9", "task:design", "append")]
        fail = [{"id": "regression-proof", "result": "fail", "note": ""}]
        issues = [(1, "2026-12-01T00:00:00Z", ["ov-1", "ov-2", "ov-3"],
                   [("review-tests", ["ov-1"], fail), ("qa", ["ov-2"], None)]),
                  (2, "2026-12-02T00:00:00Z", ["ov-1", "ov-2", "ov-3"], [("review-tests", ["ov-1"], [])]),
                  (3, "2026-12-03T00:00:00Z", ["ov-1", "ov-3"], [("review-tests", ["ov-1"], None)]),
                  (4, "2026-12-04T00:00:00Z", None, [("qa", ["ov-2"], None)])]          # the switch off: not counted
        records_with(tmp.name, "acme/app", issues)
        got = O.reach(tmp.name, "acme/app", window=2, entries=es)
        self.assertEqual((got["issues"], got["window"]), ([1, 2, 3], [2, 3]))
        r = got["entries"]
        self.assertEqual((r["ov-1"]["issues"], r["ov-1"]["sessions"], r["ov-1"]["checks_failed"],
                          r["ov-1"]["last_issue"], r["ov-1"]["unreached"]), (3, 3, 1, 3, False))
        self.assertEqual((r["ov-2"]["sessions"], r["ov-2"]["window_sessions"], r["ov-2"]["unreached"]), (1, 0, True))
        self.assertEqual((r["ov-3"]["window_issues"], r["ov-3"]["unreached"]), (2, False), "a cap reaches the Issue")
        self.assertEqual((r["ov-9"]["issues"], r["ov-9"]["unreached"]), (0, True), "in the file, never in the records")
        self.assertFalse(O.reach(tmp.name, "acme/app", window=5, entries=es)["entries"]["ov-2"]["unreached"],
                         "fewer Issues than the window: nothing is unreached yet")
        self.assertEqual(set(O.reach(tmp.name, "acme/app")["entries"]), {"ov-1", "ov-2", "ov-3"},
                         "without the file: every id the records name")
        self.assertEqual(O.reach(tmp.name, "acme/none")["issues"], [])
        self.assertIn("| ov-2 | task:qa |", O.report_text(dict(got, repo="acme/app")))


if __name__ == "__main__":
    unittest.main()
