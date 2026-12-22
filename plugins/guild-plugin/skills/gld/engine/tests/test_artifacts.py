"""1.2.0 S3: the artifact registry (data/artifacts.json, gxengine/artifacts.py) — loader and fingerprints."""

import copy
import json
import os
import tempfile
import unittest

from gxengine import artifacts as A

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.join(HERE, "fixtures", "contracts", "artifacts.example.json")
BLOB1 = "a" * 40
BLOB2 = "b" * 40


def example():
    with open(EXAMPLE, encoding="utf-8") as f:
        return json.load(f)


class Fingerprints(unittest.TestCase):
    def test_text_is_sha256_of_its_utf8(self):
        self.assertEqual(A.fingerprint_text("x"),
                         "sha256:2d711642b726b04401627ca9fbac32f5c8530fb1903cc4db02258717921a4881")
        self.assertNotEqual(A.fingerprint_text("x"), A.fingerprint_text("x\n"))
        self.assertEqual(A.fingerprint_text("\udcff"), A.fingerprint_bytes(b"\xff"))   # surrogateescape, as read

    def test_absent(self):
        for fn in (A.fingerprint_text, A.fingerprint_bytes, A.fingerprint_blob, A.fingerprint_paths):
            self.assertEqual(fn(None), A.ABSENT)
        self.assertEqual(A.fingerprint_paths([]), A.ABSENT)

    def test_blob_is_the_id(self):
        self.assertEqual(A.fingerprint_blob(BLOB1), "blob:" + BLOB1)
        self.assertEqual(A.fingerprint_blob("c" * 64), "blob:" + "c" * 64)
        for bad in ("abc", "A" * 40, 1):
            with self.assertRaises(ValueError):
                A.fingerprint_blob(bad)

    def test_path_set_ignores_order_and_repeats_sees_content_and_deletion(self):
        one = A.fingerprint_paths([("t/a_test.py", BLOB1), ("t/b_test.py", BLOB2)])
        self.assertTrue(one.startswith("paths:"))
        self.assertEqual(one, A.fingerprint_paths([("t/b_test.py", BLOB2), ("t/a_test.py", BLOB1),
                                                   ("t/a_test.py", BLOB1)]))
        self.assertNotEqual(one, A.fingerprint_paths([("t/a_test.py", BLOB2), ("t/b_test.py", BLOB2)]))
        self.assertNotEqual(one, A.fingerprint_paths([("t/a_test.py", BLOB1), ("t/b_test.py", None)]))
        self.assertNotEqual(one, A.fingerprint_paths([("t/a_test.py", BLOB1)]))
        with self.assertRaises(ValueError):
            A.fingerprint_paths([("t/a_test.py", BLOB1), ("t/a_test.py", BLOB2)])
        for bad in ([("", BLOB1)], [("a\nb", BLOB1)], [("a", "zz")]):
            with self.assertRaises(ValueError):
                A.fingerprint_paths(bad)

    def test_dispatch_by_the_entry(self):
        reg = A.Registry(example())
        self.assertEqual(A.fingerprint(reg.get("evidence.repro"), "t"), A.fingerprint_text("t"))
        self.assertEqual(A.fingerprint(reg.get("spec.diagnosis"), BLOB1), "blob:" + BLOB1)
        self.assertEqual(A.fingerprint(reg.get("tests.repro"), [("a", BLOB1)]), A.fingerprint_paths([("a", BLOB1)]))
        with self.assertRaises(A.RegistryError):
            A.fingerprint({"id": "x", "fingerprint": "md5"}, "t")
        with self.assertRaises(TypeError):
            A.fingerprint(reg.get("evidence.repro"), b"t")


class Loader(unittest.TestCase):
    def test_load_and_look_up(self):
        reg = A.load(EXAMPLE)
        self.assertEqual(reg.ids(), ["evidence.repro", "spec.diagnosis", "tests.repro"])
        self.assertEqual(reg.reference("evidence.repro"), "in:repro-evidence.md")
        self.assertEqual(reg.reference("spec.diagnosis"), "docs/specs/{issue}/diagnosis.md")
        self.assertEqual(reg.reference("tests.repro"), "{path:test-code}")
        self.assertEqual(reg.resolve("in:repro-evidence.md"), "evidence.repro")
        self.assertEqual(reg.resolve("docs/specs/{issue}/diagnosis.md"), "spec.diagnosis")
        self.assertEqual(reg.resolve("docs/specs/42/diagnosis.md", issue=42), "spec.diagnosis")
        self.assertIsNone(reg.resolve("docs/specs/42/diagnosis.md"))
        self.assertIsNone(reg.resolve("docs/specs/7/diagnosis.md", issue=42))
        self.assertIsNone(reg.resolve("in:nothing.md"))
        self.assertEqual(reg.in_names(), {"repro-evidence.md"})
        self.assertEqual([a["id"] for a in reg.by_kind("doc")], ["spec.diagnosis"])
        self.assertEqual(reg.made_by_step("reproduce"), ["tests.repro"])
        self.assertEqual(reg.read_by_step("fix"), ["evidence.repro", "spec.diagnosis"])
        with self.assertRaises(A.RegistryError):
            reg.get("nothing")
        with self.assertRaises(A.RegistryError):
            reg.by_kind("thing")

    def test_refuses_a_twice_named_id_or_place_and_a_schema_break(self):
        for change in (lambda d: d["artifacts"].append(copy.deepcopy(d["artifacts"][0])),
                       lambda d: d["artifacts"].append(dict(copy.deepcopy(d["artifacts"][0]), id="evidence.other")),
                       lambda d: d["artifacts"][0].update(kind="thing"),
                       lambda d: d["artifacts"][0].update(where={"in": "x.md", "specs": "x.md"})):
            d = example()
            change(d)
            with tempfile.TemporaryDirectory() as t:
                p = os.path.join(t, "artifacts.json")
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(d, f)
                with self.assertRaises(A.RegistryError):
                    A.load(p)

    def test_unreadable_file(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(A.RegistryError):
                A.load(os.path.join(t, "none.json"))
            p = os.path.join(t, "bad.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write("{")
            with self.assertRaises(A.RegistryError):
                A.load(p)


if __name__ == "__main__":
    unittest.main()


# --- 1.2.0 S3: data/artifacts.json == what the engine code and the step contracts say ---------------------------------

import ast            # noqa: E402
import importlib      # noqa: E402
import re             # noqa: E402
import types          # noqa: E402
from unittest import mock   # noqa: E402

from gxengine import (catalog as catmod, codes, defaults, driver, instructions, leader, lifecycle,  # noqa: E402
                      mutation, paths as pathsmod, procedure as procmod, render, reviewreuse, rules, runner, schema, session,
                      store)
from tests import test_contracts_cover_templates as CT   # noqa: E402  (module only: its TestCases stay there)

ENGINE = os.path.dirname(HERE)
LEADER_SITUATIONS = sorted(codes.STAGE3_LEADER_SITUATIONS)
SPECS = defaults.SPECS_DIR + "/"


def registry():
    return A.load()


def in_entry(reg, name):
    return next(a for a in reg.artifacts if a["where"].get("in") == name)


def specs_entries(reg):
    return {a["where"]["specs"]: a for a in reg.by_kind("doc")}


def contract_sides(contracts):
    """{reference: set(step ids)} of the contracts' reads and writes, the per-template variants included."""
    reads, writes = {}, {}
    for sid, c in contracts.items():
        for part in [c] + list((c.get("templates") or {}).values()):
            for r in part.get("reads") or ():
                reads.setdefault(r["path"], set()).add(sid)
            for w in part.get("writes") or ():
                if "path" in w:                      # 1.2.0 C1: an `artifact` item names no path (contract_artifacts)
                    writes.setdefault(w["path"], set()).add(sid)
    return reads, writes


def contract_artifacts(contracts):
    """1.2.0 C1: {artifact id: set(step ids)} of the contracts' `writes` items that name a registry artifact."""
    out = {}
    for sid, c in contracts.items():
        for part in [c] + list((c.get("templates") or {}).values()):
            for w in part.get("writes") or ():
                if "artifact" in w:
                    out.setdefault(w["artifact"], set()).add(sid)
    return out


def leader_request(situation, stage, limit_from=None):
    """1.2.0 L2: a limit-reached request names the stop it came from (`limit_from`)."""
    return types.SimpleNamespace(situation=situation, stage=stage, state={}, step="st", ctx=None,
                                 issue_md="i", github_facts="g", repo_facts="r", repro_evidence="e",
                                 paths=types.SimpleNamespace(issue=CT.ISSUE),
                                 procedure=types.SimpleNamespace(step=lambda _id: types.SimpleNamespace(inputs=[])),
                                 limit_reached={"from": limit_from} if limit_from else None)


def leader_requests(situation, stage):
    """Every request shape of a situation: limit-reached once per stop it can come from (1.2.0 L2)."""
    if situation == codes.StopReason.LIMIT_REACHED.value:
        return [leader_request(situation, stage, f) for f in sorted(codes.LIMIT_REACHED_FROM)]
    return [leader_request(situation, stage)]


AMBIGUOUS = {"blocked": {"kind": codes.BlockedKind.AMBIGUOUS.value}}


class RegistryFile(unittest.TestCase):
    def test_loads_and_every_kind_is_used(self):
        reg = registry()
        self.assertEqual({a["kind"] for a in reg.artifacts}, set(A.KINDS))

    def test_fingerprint_method_follows_the_kind(self):
        want = {"engine-input": "text-sha256", "doc": "blob", "path-group": "path-set", "change-set": "path-set",
                "record": "file-sha256"}
        for a in registry().artifacts:
            with self.subTest(a=a["id"]):
                self.assertEqual(a["fingerprint"], want[a["kind"]])

    def test_where_follows_the_kind(self):
        want = {"engine-input": "in", "doc": "specs", "path-group": "path_kind", "change-set": "changes",
                "record": "records"}
        for a in registry().artifacts:
            with self.subTest(a=a["id"]):
                self.assertEqual(list(a["where"]), [want[a["kind"]]])
                if "source" in a or "from_stage" in a:
                    self.assertEqual(a["kind"], "engine-input")

    def test_every_code_reference_resolves(self):
        for a in registry().artifacts:
            for side in ("made_by", "read_by"):
                for ref in a[side].get("engine", ()):
                    with self.subTest(a=a["id"], ref=ref):
                        mod, *names = ref.split(".")
                        obj = importlib.import_module("gxengine." + mod)
                        for n in names:
                            self.assertTrue(hasattr(obj, n), ref)
                            obj = getattr(obj, n)

    def test_every_schema_named_exists(self):
        for a in registry().artifacts:
            if "schema" in a:
                with self.subTest(a=a["id"]):
                    self.assertIn(a["schema"], schema.schema_names())


class EngineInputs(unittest.TestCase):
    """codes.InFile, the driver's in/ writer, defaults' role tables and the leader's in/ lists."""

    def test_in_names_are_codes_infile(self):
        reg = registry()
        self.assertEqual(reg.in_names(), set(codes.InFile.values()))
        self.assertEqual({a["where"]["in"] for a in reg.by_kind("engine-input")}, reg.in_names())

    def test_from_stage_is_stage3_in_files(self):
        reg = registry()
        self.assertEqual({a["where"]["in"] for a in reg.by_kind("engine-input") if a.get("from_stage") == 3},
                         set(codes.STAGE3_IN_FILES))
        self.assertEqual({a.get("from_stage") for a in reg.artifacts} - {None, 3}, set())

    def test_the_driver_writes_every_one_but_the_leader_input(self):
        """driver._write_in_files' if-chain compares `name` with these InFile members (else: unknown → error)."""
        with open(os.path.join(ENGINE, "gxengine", "driver.py"), encoding="utf-8") as f:
            src = f.read()
        fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "_write_in_files")
        named = {n.value.attr for n in ast.walk(fn)
                 if isinstance(n, ast.Attribute) and n.attr == "value" and isinstance(n.value, ast.Attribute)
                 and isinstance(n.value.value, ast.Attribute) and n.value.value.attr == "InFile"}
        written = {codes.InFile[m].value for m in named}
        reg = registry()
        # the leader's own: leader-input.json, and (1.2.0 L8) open-findings.md made from it; (1.2.0 L9) a delta
        # review's three files, after the step's engine inputs (reviewreuse.DELTA_FILES)
        self.assertEqual(written, reg.in_names() - {codes.InFile.LEADER_INPUT.value, codes.InFile.OPEN_FINDINGS.value}
                         - set(reviewreuse.DELTA_FILES))
        for name in reg.in_names():
            with self.subTest(name=name):
                self.assertEqual("driver._write_in_files" in in_entry(reg, name)["made_by"]["engine"],
                                 name in written)
        self.assertEqual(leader._INPUT_FILE, codes.InFile.LEADER_INPUT.value)

    def test_every_role_and_by_role(self):
        reg = registry()
        for name in reg.in_names():
            a = in_entry(reg, name)
            with self.subTest(name=name):
                self.assertEqual(a["read_by"].get("every_role", False), name in defaults.ENGINE_INPUTS_EVERY_ROLE)
                self.assertEqual(set(a["read_by"].get("roles", ())),
                                 {r for r, names in defaults.ROLE_ENGINE_INPUTS.items() if name in names})

    def test_leader_situations_are_leader_in_file_names(self):
        """leader._in_file_names with every optional fact given (the most a situation can get); the leader input
        goes to every leader call."""
        got = {}
        for sit in LEADER_SITUATIONS:
            for r in leader_requests(sit, 2):
                for n in leader._in_file_names(r, AMBIGUOUS, open_findings=True):
                    got.setdefault(n, set()).add(sit)
        got[codes.InFile.LEADER_INPUT.value] = set(LEADER_SITUATIONS)
        reg = registry()
        for name in reg.in_names():
            with self.subTest(name=name):
                self.assertEqual(set(in_entry(reg, name)["read_by"].get("leader", ())), got.get(name, set()))

    def test_sources_are_the_records_files(self):
        reg = registry()
        p = pathsmod.EnginePaths("/eh", "o/r", CT.ISSUE)
        self.assertEqual(in_entry(reg, codes.InFile.LEADER_DECISION.value)["source"]["records"],
                         os.path.basename(lifecycle.leader_decision_path(p)))
        self.assertEqual(in_entry(reg, codes.InFile.PR_REVIEW.value)["source"]["records"],
                         os.path.basename(driver.pr_review_file(p)))
        self.assertEqual({a["id"] for a in reg.artifacts if "source" in a}, {"leader.decision", "pr.review"})


class Documents(unittest.TestCase):
    """docs/specs/<N>/: the templates, defaults' optional outputs, the leader's documents and the engine's names."""

    def test_every_specs_name_the_sources_use_is_registered(self):
        reg = registry()
        names = set()
        for n in CT.G.source_names():
            for s in json.loads(CT.G._read(CT.G.source_file(n)))["steps"]:
                names |= {x for x in list(s.get("inputs") or ()) + list(s.get("outputs") or ()) if x.startswith(SPECS)}
        for s in list(rules.GATE_CATALOG.values()) + json.loads(CT.G._read(CT.G.CATALOG_FILE))["entries"]:
            names |= {x for x in list(s.get("inputs") or ()) + list(s.get("outputs") or ()) if x.startswith(SPECS)}
        for ref in sorted(names):
            with self.subTest(ref=ref):
                self.assertIsNotNone(reg.resolve(ref))

    def test_optional_outputs(self):
        docs = specs_entries(registry())
        want = {}
        for role, names in defaults.OPTIONAL_OUTPUTS.items():
            for n in names:
                want.setdefault(n, set()).add(role)
        for name, a in docs.items():
            with self.subTest(name=name):
                self.assertEqual(set(a["made_by"].get("optional_for_roles", ())), want.get(name, set()))

    def test_leader_situations_are_leader_docs(self):
        """leader._docs with every document present at HEAD, stage 4 (the test-change situations add analysis.md);
        a stopped step's own inputs are not listed (the schema says so)."""
        got = {}
        with mock.patch.object(leader, "_fact", lambda *a, **k: ("text", "blob")):
            for sit in LEADER_SITUATIONS:
                for r in leader_requests(sit, codes.STAGE4):
                    for rel in leader._docs(r, "head", AMBIGUOUS):
                        got.setdefault(rel.rsplit("/", 1)[1], set()).add(sit)
        for name, a in specs_entries(registry()).items():
            with self.subTest(name=name):
                self.assertEqual(set(a["read_by"].get("leader", ())), got.get(name, set()))

    def test_named_lists_of_the_engine(self):
        """The tuples that name documents: each name registered, and the registry cites the tuple exactly there."""
        docs = specs_entries(registry())
        for ref, names in (("leader._DONE_GATE_DOCS", {n + ".md" for n in leader._DONE_GATE_DOCS}),
                           ("history.CODE_SEARCH_DOCS", set(__import__("gxengine.history").history.CODE_SEARCH_DOCS)),
                           ("defaults.EXECUTE_EVIDENCE", {defaults.EXECUTE_EVIDENCE}),
                           ("defaults.MUTATIONS_NAME", {defaults.MUTATIONS_NAME})):
            with self.subTest(ref=ref):
                self.assertEqual({n for n, a in docs.items() if ref in a["read_by"].get("engine", ())}, names)
        self.assertEqual(os.path.basename(mutation.declaration_path(CT.ISSUE)), defaults.MUTATIONS_NAME)

    def test_control_file_is_the_procedure(self):
        docs = specs_entries(registry())
        ctl = {g[len(SPECS):] for g in defaults.CONTROL_FILE_GLOBS if g.startswith(SPECS)}
        self.assertEqual({n for n, a in docs.items() if a.get("control")}, ctl)
        self.assertEqual(SPECS.replace("{issue}", str(CT.ISSUE)) + "procedure.yaml", pathsmod.procedure_path(CT.ISSUE))
        self.assertIn("procedure.yaml", ctl)

    def test_instructed_writers_are_in_the_texts(self):
        for name, a in specs_entries(registry()).items():
            ins = a["made_by"].get("instructed")
            if not ins:
                continue
            for t in ins["texts"]:
                with self.subTest(name=name, text=t):
                    with open(os.path.join(ENGINE, "data", t), encoding="utf-8") as f:
                        self.assertIn(name, f.read())

    def test_every_document_has_a_maker(self):
        for name, a in specs_entries(registry()).items():
            with self.subTest(name=name):
                self.assertTrue(set(a["made_by"]) & {"steps", "optional_for_roles", "instructed", "engine"})


class StepContracts(unittest.TestCase):
    """The S2 contracts' reads / writes (= the templates', start procedure's and catalog's inputs / outputs)."""

    @classmethod
    def setUpClass(cls):
        cls.reg = registry()
        cls.contracts = CT.load_contracts()
        cls.reads, cls.writes = contract_sides(cls.contracts)

    def test_every_read_and_write_resolves(self):
        for ref in sorted(set(self.reads) | set(self.writes)):
            with self.subTest(ref=ref):
                self.assertIsNotNone(self.reg.resolve(ref), f"{ref} is not in data/artifacts.json")

    def test_read_by_steps_equal_the_contracts(self):
        for a in self.reg.artifacts:
            ref = A.reference(a)
            with self.subTest(a=a["id"]):
                self.assertEqual(set(a["read_by"].get("steps", ())), self.reads.get(ref, set()) if ref else set())

    def test_made_by_steps_equal_the_contracts(self):
        arts = contract_artifacts(self.contracts)
        for a in self.reg.artifacts:
            if a["kind"] == "change-set":                    # no template names it: the contracts' artifact items (C1)
                with self.subTest(a=a["id"]):
                    self.assertEqual(set(a["made_by"].get("steps", ())), arts.get(a["id"], set()))
                continue
            ref = A.reference(a)
            with self.subTest(a=a["id"]):
                self.assertEqual(set(a["made_by"].get("steps", ())), self.writes.get(ref, set()) if ref else set())

    def test_template_outputs(self):
        """The five templates', the start procedure's and the catalog's outputs, read from the files themselves (not
        the contracts)."""
        outs = set()
        for n in CT.G.source_names():
            for s in json.loads(CT.G._read(CT.G.source_file(n)))["steps"]:
                outs |= set(s.get("outputs") or ())
        for e in json.loads(CT.G._read(CT.G.CATALOG_FILE))["entries"]:
            outs |= set(e.get("outputs") or ())
        made = {A.reference(a) for a in self.reg.artifacts if a["made_by"].get("steps") and A.reference(a)}
        self.assertEqual(outs, made)


class PathGroups(unittest.TestCase):
    def test_path_kinds(self):
        reg = registry()
        groups = reg.by_kind("path-group")
        self.assertEqual({a["where"]["path_kind"] for a in groups}, set(codes.TEMPLATE_PATH_KINDS))
        for a in groups:
            with self.subTest(a=a["id"]):
                self.assertEqual(set(a["read_by"].get("runs", ())),
                                 {cmd for cmd, kind in runner.PATH_KINDS.items() if kind == a["where"]["path_kind"]})
        self.assertEqual({a["id"] for a in reg.artifacts if a["read_by"].get("runs")}, {a["id"] for a in groups})


class WorkWithoutOutputs(unittest.TestCase):
    """on_fail.repair (target-design §2.1): every back_to of a built procedure names a step that makes an artifact."""

    def test_code_change_is_made_by_the_developer_steps_without_outputs(self):
        contracts = CT.load_contracts()
        want = set()
        for sid, c in contracts.items():
            parts = [c] + list((c.get("templates") or {}).values())
            if c.get("role") == "developer" and all(not [w for w in p.get("writes") if "path" in w]
                                                    for p in parts if "writes" in p):
                want.add(sid)
        self.assertEqual(set(registry().get("code.change")["made_by"]["steps"]), want)
        self.assertEqual(contract_artifacts(contracts), {"code.change": want}, "1.2.0 C1: and their contracts say so")

    def test_every_back_to_names_an_artifact_maker(self):
        """Stage 4, every template, alone and with each catalog step (whose `@developer` becomes
        catalog.developer_step): the back_to target owns at least one registered artifact."""
        reg = registry()
        cat = catmod.load()
        start = instructions.load_start_procedure(codes.STAGE4)
        seen = set()
        for name in CT.TEMPLATES:
            tpl = instructions.load_default_template(name, codes.STAGE4)
            for adjust in [[]] + [[{"op": codes.RequestOp.ADD.value, "step": s}] for s in catmod.requestable_ids(cat)]:
                try:
                    proc = CT.build(start, tpl, codes.STAGE4, adjust, cat)
                except procmod.ProcedureError:
                    continue
                for s in proc.steps:
                    if s.on_fail is not None:
                        seen.add(s.on_fail["back_to"])
        self.assertEqual(seen - set(CT.load_contracts()), set())
        for target in sorted(seen):
            with self.subTest(back_to=target):
                self.assertTrue(reg.made_by_step(target), f"back_to {target} makes no registered artifact")


class Records(unittest.TestCase):
    """The Issue's engine records: the names the code writes."""

    def names(self, artifact_id):
        return {p.rsplit("/", 1)[1] for p in registry().get(artifact_id)["where"]["records"]}

    def test_attempt_files(self):
        with open(os.path.join(ENGINE, "gxengine", "store.py"), encoding="utf-8") as f:
            src = f.read()
        for aid, name in (("record.brief", "brief.json"), ("record.result", "result.json"),
                          ("record.facts", "facts.json")):
            with self.subTest(name=name):
                self.assertEqual(self.names(aid), {name})
                self.assertIn(f'"{name}"', src)
        self.assertEqual(self.names("record.result-schema"), {store.RESULT_SCHEMA_FILE})
        self.assertEqual(self.names("disclosure.report"), {store.DISCLOSURE_FILE})        # 1.2.0 D1
        self.assertEqual(self.names("record.session"),
                         {session.STREAM_FILE, session.STDERR_FILE, session.SETTINGS_FILE, runner.SRT_FILE})

    def test_run_logs_are_runner_names(self):
        consts = {v for k, v in vars(runner).items() if (k.startswith("LOG_") or k.startswith("SRT_"))
                  and k not in ("LOG_TAIL_LINES", "LOG_TAIL_BYTES", "SRT_CWD_PREFIX") and isinstance(v, str)}
        consts |= {"prepare-{name}.log", "srt-prepare-{name}.json", "srt-base-{n}.json",   # runner f-strings
                   "browser-{label}.json", "browser-{label}.log"}                           # 1.4.2 (runner._browser)
        self.assertEqual(self.names("record.run-log"), consts)

    def test_mutation_and_issue_files(self):
        self.assertIn(pathsmod.MUTATION_RECORD, self.names("record.mutation"))
        self.assertIn(mutation.SUPERSEDED, self.names("record.mutation"))
        self.assertEqual({p.split("/")[0] for p in registry().get("record.mutation")["where"]["records"]},
                         {pathsmod.MUTATIONS_DIR})
        for aid, name in (("record.not-reproduced", defaults.NOT_REPRODUCED_FILE),
                          ("record.followups-dry-run", defaults.FOLLOWUPS_DRY_RUN_FILE),
                          ("record.security-findings", defaults.SECURITY_FINDINGS_FILE)):
            with self.subTest(aid=aid):
                self.assertEqual(registry().get(aid)["where"]["records"], [name])


class Sweep(unittest.TestCase):
    """1.2.0 S3 sweep: a new artifact path the engine code spells out must be registered first. Reads the gxengine
    source (string literals and f-strings, docstrings skipped); the uses stay as they are (no rewrite to the registry)."""

    SPECS_RE = re.compile(r"docs/specs/(\{[^}]*\}|\d+)/([A-Za-z0-9_.-]+)$")
    NOT_ISSUE_ARTIFACTS = {"gx-canary-output.md": "canaryrun.CANARY_OUTPUT — the canary's own write probe in Issue 1",
                           "gx-llm-smoke-output.md": "llmwork.SMOKE_OUTPUT (1.5.6 L2 A3) — the review-model smoke's "
                                                     "write in a scratch worktree"}
    BOOKKEEPING = {"state.json": "engine state (schemas/state), the step machine's own memory",
                   "log.jsonl": "the engine's event log (schemas/log-line)",
                   "engine.log": "the detached engine's stdout / stderr", "engine.rc": "its exit code",
                   "lock": "the Issue lock", "repo.lock": "the repository lock"}

    @classmethod
    def setUpClass(cls):
        cls.reg = registry()
        cls.strings = []             # (file:line, text) — f-string parts joined with "{}"
        cls.specs_calls = []         # (file:line, name) of `_specs(issue, "<name>")` / `specs + "<name>"`
        pkg = os.path.join(ENGINE, "gxengine")
        for dp, _dn, fn in os.walk(pkg):
            if "__pycache__" in dp:
                continue
            for f in sorted(fn):
                if not f.endswith(".py"):
                    continue
                p = os.path.join(dp, f)
                with open(p, encoding="utf-8") as fh:
                    tree = ast.parse(fh.read())
                where = os.path.relpath(p, ENGINE)
                skip = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
                for n in ast.walk(tree):
                    if isinstance(n, ast.JoinedStr) and id(n) not in skip:
                        skip |= {id(v) for v in n.values}
                        cls.strings.append((f"{where}:{n.lineno}", "".join(
                            v.value if isinstance(v, ast.Constant) else "{}" for v in n.values)))
                    elif isinstance(n, ast.Call) and getattr(n.func, "id", None) == "_specs" and len(n.args) == 2 \
                            and isinstance(n.args[1], ast.Constant):
                        cls.specs_calls.append((f"{where}:{n.lineno}", n.args[1].value))
                    elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) and getattr(n.left, "id", None) == "specs" \
                            and isinstance(n.right, ast.Constant):
                        cls.specs_calls.append((f"{where}:{n.lineno}", n.right.value))
                for n in ast.walk(tree):
                    if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip:
                        cls.strings.append((f"{where}:{n.lineno}", n.value))

    def test_specs_paths_are_registered(self):
        docs = set(specs_entries(self.reg))
        found = 0
        for where, s in self.strings:
            m = self.SPECS_RE.search(s.split(":")[0].strip())
            if m and m.group(2) not in self.NOT_ISSUE_ARTIFACTS:
                found += 1
                with self.subTest(where=where, path=s):
                    self.assertIn(m.group(2), docs)
        for where, name in self.specs_calls:
            found += 1
            with self.subTest(where=where, name=name):
                self.assertIn(name.lstrip("/"), docs)
        self.assertGreater(found, 10)                    # the scan sees the engine's spellings

    def test_in_literals_are_registered(self):
        names = self.reg.in_names()
        seen = [(w, s) for w, s in self.strings if s.startswith(codes.IN_PREFIX) and len(s) > len(codes.IN_PREFIX)]
        self.assertTrue(seen)
        for where, s in seen:
            with self.subTest(where=where):
                self.assertIn(s[len(codes.IN_PREFIX):], names)

    def test_record_file_names_are_registered_or_bookkeeping(self):
        """render.RECORD_FILES (the names the permission layer denies) and the Issue folder's files in paths."""
        registered = {p.rsplit("/", 1)[-1] for a in self.reg.by_kind("record") for p in a["where"]["records"]}
        p = pathsmod.EnginePaths("/eh", "o/r", CT.ISSUE)
        issue_files = {os.path.basename(v) for v in vars(p).values()
                       if isinstance(v, str) and os.path.dirname(v) == p.issue_dir and v != p.runs}   # runs/ = folders
        cli = importlib.import_module("gxengine.cli")
        for name in sorted(set(render.RECORD_FILES) | issue_files | {cli.NOTE_FILE}):
            with self.subTest(name=name):
                self.assertTrue(name in registered or name in self.BOOKKEEPING, name)
        self.assertEqual(set(self.BOOKKEEPING) & registered, set())
