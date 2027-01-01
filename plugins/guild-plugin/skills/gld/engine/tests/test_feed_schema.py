"""1.3.0 D1 F1: the feed v1 field list (data/feed/v1-fields.json), its schemas and the promise (§1.5)."""

import copy
import glob
import importlib.util
import json
import os
import unittest

from gxengine import artifacts, schema as S

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
FROZEN = os.path.join(HERE, "fixtures", "feed", "v1-frozen.json")
GOLDEN = os.path.join(HERE, "golden", "feed")
_spec = importlib.util.spec_from_file_location("gen_feed_schemas", os.path.join(ENGINE, "tools", "gen_feed_schemas.py"))
G = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(G)


def frozen():
    with open(FROZEN, encoding="utf-8") as f:
        return json.load(f)


def canon(raw):
    """The part of a field spec the promise covers (not its text length, source or about)."""
    s = {k: v for k, v in G.spec_of(raw).items() if k in ("t", "null", "of", "closed", "text", "const")}
    if "of" in s:
        s["of"] = canon(s["of"])
    return s


def promise_problems(fields, fz):
    """What breaks the frozen v1 promise without raising the version: a field gone or changed, a kind gone or with
    another data type, a closed list with a value more or less."""
    if fields["version"] != fz["version"]:
        return []
    out = []
    have = {f"{t}.{k}": canon(v) for t, body in fields["types"].items() for k, v in body["fields"].items()}
    for name, spec in fz["fields"].items():
        if name not in have:
            out.append(f"field removed: {name}")
        elif have[name] != spec:
            out.append(f"field changed: {name}")
    for kind, t in fz["kinds"].items():
        if fields["kinds"].get(kind) != t:
            out.append(f"kind changed: {kind}")
    for name, values in fz["closed"].items():
        if fields["closed"].get(name) != values:
            out.append(f"closed list changed: {name}")
    return out


def schema_name(doc):
    kinds = G.load()["files"]
    return next(f"feed-v1-{f}" for f, ks in kinds.items() if f != "envelope" and doc["kind"] in ks)


class Generated(unittest.TestCase):
    def test_the_committed_schemas_are_a_new_generation(self):
        for name, sch in G.generate(G.load()).items():
            with self.subTest(name=name):
                with open(os.path.join(ENGINE, "schemas", f"{name}.schema.json"), encoding="utf-8") as f:
                    self.assertEqual(f.read(), G.text(sch), "run `python3 -I -B tools/gen_feed_schemas.py` in the engine "
                                                            "folder and commit schemas/feed-v1-*")
                S.check_schema(sch)

    def test_every_type_is_used_and_every_text_field_has_a_length(self):
        fields = G.load()
        used = set(G._reach([fields["envelope"], *fields["kinds"].values()], fields))
        self.assertEqual(used, set(fields["types"]))
        for t, body in fields["types"].items():
            for k, raw in body["fields"].items():
                s = G.spec_of(raw)
                if s.get("text") and s["t"] == "str":
                    self.assertIn("max", s, f"{t}.{k}")

    def test_every_kind_has_one_schema_file_and_the_envelope_takes_them_all(self):
        fields = G.load()
        self.assertEqual(fields["files"]["envelope"], fields["closed"]["kind"])
        per = [k for f, ks in fields["files"].items() if f != "envelope" for k in ks]
        self.assertEqual(sorted(per), sorted(fields["closed"]["kind"]))
        self.assertEqual(set(fields["kinds"]), set(fields["closed"]["kind"]))

    def test_artifact_names_are_registry_ids(self):
        reg = artifacts.load()
        for t, body in G.load()["types"].items():
            for k, raw in body["fields"].items():
                aid = G.spec_of(raw).get("artifact")
                if aid:
                    with self.subTest(field=f"{t}.{k}"):
                        self.assertIsNotNone(reg.get(aid))

    def test_a_field_outside_the_list_is_refused(self):
        with open(os.path.join(HERE, "fixtures", "contracts", "feed-v1-issue.example.json"), encoding="utf-8") as f:
            doc = json.load(f)
        S.validate(doc, "feed-v1-issue")
        doc["data"]["surprise"] = 1
        self.assertFalse(S.is_valid(doc, "feed-v1-issue"))


class Promise(unittest.TestCase):
    def test_the_field_list_keeps_the_frozen_promise(self):
        self.assertEqual(promise_problems(G.load(), frozen()), [])

    def test_a_removed_field_breaks_it(self):
        f = copy.deepcopy(G.load())
        del f["types"]["IssueSummary"]["fields"]["column"]
        self.assertEqual(promise_problems(f, frozen()), ["field removed: IssueSummary.column"])

    def test_a_type_change_or_a_nullable_field_breaks_it(self):
        f = copy.deepcopy(G.load())
        f["types"]["Cost"]["fields"]["total"] = "str"
        f["types"]["IssueSummary"]["fields"]["running"] = {"t": "bool", "null": True}
        self.assertEqual(sorted(promise_problems(f, frozen())),
                         ["field changed: Cost.total", "field changed: IssueSummary.running"])

    def test_a_closed_value_more_breaks_it_unless_the_version_goes_up(self):
        f = copy.deepcopy(G.load())
        f["closed"]["column"].append("merged")
        self.assertEqual(promise_problems(f, frozen()), ["closed list changed: column"])
        f["version"] = 2
        self.assertEqual(promise_problems(f, frozen()), [])

    def test_a_new_field_or_a_shorter_text_does_not(self):
        f = copy.deepcopy(G.load())
        f["types"]["IssueSummary"]["fields"]["labels"] = {"t": "list", "of": "str"}
        f["types"]["Attempt"]["fields"]["note"]["max"] = 100
        self.assertEqual(promise_problems(f, frozen()), [])


class Goldens(unittest.TestCase):
    def test_every_golden_feed_output_passes_its_schema(self):
        for path in sorted(glob.glob(os.path.join(GOLDEN, "*.json"))):
            with self.subTest(golden=os.path.basename(path)):
                with open(path, encoding="utf-8") as f:
                    doc = json.load(f)
                if doc.get("schema") != "gld-feed":
                    continue                                   # a golden of another command (status --json)
                S.validate(doc, "feed-v1-envelope")
                S.validate(doc, schema_name(doc))


if __name__ == "__main__":
    unittest.main()
