"""1.3.0 D1: what leaves the records through the feed (v130/d1-dashboard-design.md §1.6, test_feed_redact)."""

import os
import tempfile
import unittest

from gxengine import feed

SECRET = "s3cr3t-value-0123456789"


class Texts(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.user = os.path.dirname(self.home)
        self.env = {"HOME": self.user, "MY_API_TOKEN": SECRET}

    def test_paths_become_words(self):
        r = feed.Reader(self.home, self.env)
        self.assertEqual(r.mask(f"{self.home}/records/acme/app/1/in/x.md"), "$RECORDS/acme/app/1/in/x.md")
        self.assertEqual(r.mask(f"see {self.home}/incidents and {self.user}/projects/app"),
                         "see $GLD/incidents and ~/projects/app")
        self.assertEqual(r.mask(f"{self.user}x/other"), f"{self.user}x/other")       # not the same folder

    def test_a_text_is_redacted_masked_and_cut(self):
        r = feed.Reader(self.home, self.env)
        got = r.clip(f"token={SECRET} at {self.home}/records/a ghp_" + "a" * 36 + " " + "z" * 300, 120)
        self.assertNotIn(SECRET, got)
        self.assertNotIn("ghp_", got)
        self.assertNotIn(self.home, got)
        self.assertEqual(len(got), 120)
        self.assertTrue(got.endswith(feed.ELLIPSIS))

    def test_no_text_is_null(self):
        r = feed.Reader(self.home, self.env, text=False)
        self.assertIsNone(r.clip("hello", 10))
        self.assertEqual(r.clip("hello", 10, always=True), "hello")

    def test_scrub_reaches_every_string(self):
        r = feed.Reader(self.home, self.env)
        got = r.scrub({"a": [f"{self.home}/x", {"b": f"key={SECRET}"}], "n": 1, "z": None})
        self.assertEqual(got["a"][0], "$GLD/x")
        self.assertNotIn(SECRET, got["a"][1]["b"])
        self.assertEqual((got["n"], got["z"]), (1, None))


class Outputs(unittest.TestCase):
    """A whole feed output of the synthetic world (tests/feed_world.py): nothing it must not carry."""

    @classmethod
    def setUpClass(cls):
        import io
        import json
        from gxengine import cli
        from tests import feed_world as W
        cls.W = W
        cls.root = tempfile.mkdtemp()
        cls.home = os.path.join(os.path.realpath(cls.root), "gld")
        W.build(cls.home)

        def call(*argv):
            out = io.StringIO()
            rc = cli.main(["feed", *argv, "--now", W.NOW], environ=W.env(cls.home), out=out)
            assert rc == 0, out.getvalue()
            return out.getvalue(), json.loads(out.getvalue())
        cls.call = staticmethod(call)

    def outputs(self, *extra, snapshot=False):
        for n in (1, 2, 3, 4, 5):
            yield self.call("issue", "--repo", self.W.REPO, "--issue", str(n), "--attempts", "all", *extra)
        if snapshot:
            yield self.call("snapshot", *extra)
            for n in (2, 4):
                yield self.call("review", "--repo", self.W.REPO, "--issue", str(n), *extra)

    def test_no_absolute_path_remote_url_session_or_secret(self):
        W = self.W
        banned = {self.home, os.path.realpath(self.root), os.path.dirname(self.home), "secret-alias",
                  "11111111-2222-3333-4444-555555555555", W.SECRET, W.ENV_SECRET, "SECRET-FINDING-TEXT",
                  "THE INSTRUCTION TEXT", "STOP NOTE", "LOG NOTE", "FIX NOTE", "REQ NOTE", "secret-host", "9001"}
        for text, _ in self.outputs(snapshot=True):
            for b in banned:
                self.assertNotIn(b, text)

    def test_security_findings_are_a_count(self):
        _, doc = self.call("issue", "--repo", self.W.REPO, "--issue", "2")
        self.assertEqual(doc["data"]["security_findings"], {"count": 2})

    def test_no_text_makes_every_text_field_null(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "gen_feed_schemas", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools",
                                             "gen_feed_schemas.py"))
        G = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(G)
        fields = G.load()
        text = {(t, k) for t, body in fields["types"].items() for k, v in body["fields"].items()
                if G.spec_of(v).get("text")}

        def walk(obj, t, seen):
            for k, raw in fields["types"][t]["fields"].items():
                s, v = G.spec_of(raw), obj[k]
                if (t, k) in text:
                    seen.add((t, k))
                    self.assertIsNone(v, f"{t}.{k}")
                    continue
                while s["t"] == "list" and isinstance(v, list):
                    s = G.spec_of(s["of"])
                    for x in v:
                        if s["t"] in fields["types"] and isinstance(x, dict):
                            walk(x, s["t"], seen)
                    break
                else:
                    if s["t"] in fields["types"] and isinstance(v, dict):
                        walk(v, s["t"], seen)
        seen = set()
        for _, doc in self.outputs("--no-text", snapshot=True):
            self.assertFalse(doc["text"])
            walk(doc["data"], {"issue": "IssueDetail", "snapshot": "Snapshot", "review": "Review"}[doc["kind"]], seen)
        self.assertIn(("IssueSummary", "title"), seen)
        self.assertIn(("Evidence", "cmd"), seen)
        self.assertIn(("DoneGate", "note"), seen)
        self.assertIn(("Attempt", "note"), seen)
        self.assertIn(("IssueDetail", "title"), seen)
        for _, doc in self.outputs():
            self.assertTrue(doc["text"])


if __name__ == "__main__":
    unittest.main()
