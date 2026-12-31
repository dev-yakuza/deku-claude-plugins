"""1.5.11 R2 end to end: features.local-test-cases in a whole feature Issue — the REAL driver, the fake claude, a fake
Ollama (tests/fake_ollama.py) in llm.json review, a temp engine home, the real srt. The local model's test-cases session
answers (its answer is the attempt's, provider local, no Claude session for it) — or it writes a document the seat's
check (ac-coverage) refuses: what it wrote goes back, its files go to runs/test-cases/1/local/, and the Claude session
runs in the same attempt. No model, no paid call."""

import json
import os
import unittest

from gxengine import cli, codes, defaults, digest, driver, llmtasks, localprovider, localseat, measure, store
from tests import z_world as Z
from tests.fake_ollama import FakeOllama
from tests.helpers import heavyjob

setUpModule, tearDownModule = heavyjob.module_lock(__name__)   # 1.5.6 G1 N6: a heavy job of the machine

MODEL = "gld-review:latest"
DIGEST = "e" * 64
STEP = defaults.LOCAL_RUN_STEPS[0]
DOC = f"{Z.SPECS}/test-cases.md"
BAD = f"# Test cases — #{Z.ISSUE}\n\n## Something\n\n- C1: names no criterion.\n"


def local_scenario(text, prompt=30000, output=2000):
    """The fake-claude scenario of the local test-cases session: a small stream with usage, done, writing `text`."""
    events = [{"type": "system", "subtype": "init", "session_id": "loc", "tools": [], "model": MODEL},
              {"type": "assistant", "message": {"id": "a1", "content": [], "usage": {
                  "input_tokens": prompt, "output_tokens": output}}},
              {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3, "total_cost_usd": 0.5,
               "usage": {}}]
    return {"format": 1, "description": "R2 local test-cases", "events": events, "init_from_argv": True,
            "structured_output": Z.work_result([DOC]), "actions": [{"at": "start", "op": "write", "path": DOC,
                                                                     "content": text}]}


class LocalTestCases(unittest.TestCase):
    def setUp(self):
        self.tmp = Z.new_tmp()
        self.addCleanup(Z.rmtree, self.tmp)
        self.w = Z.ZWorld(self.tmp, cfg=Z.config({"features": {localseat.SWITCH: True}}))
        self.srv = FakeOllama()
        self.srv.models.append({"name": MODEL, "model": MODEL, "digest": DIGEST, "size": 1})
        self.srv.__enter__()
        self.addCleanup(self.srv.__exit__, None, None, None)
        version = self.w.environ.get("GLD_FAKE_CLAUDE_VERSION", "2.1.323 (Claude Code)").split()[0]
        smoke = {"at": "2026-12-30T00:00:00Z", "ok": True, "cli_version": version, "model_digest": DIGEST}
        review = dict(localprovider.default_review(), enabled=True, model=MODEL, num_ctx=65536, model_digest=DIGEST,
                      smoke=smoke, steps=list(defaults.LOCAL_STEPS))
        os.makedirs(self.w.engine_home, exist_ok=True)
        with open(llmtasks.config_path(self.w.engine_home), "w", encoding="utf-8") as f:
            json.dump({"format": 1, "base_url": self.srv.url, "review": review}, f)

    def script(self, local_text, claude_too):
        for st in Z.ROLE_STEPS:
            if st == STEP:
                self.w.add(local_scenario(local_text))
                if not claude_too:
                    continue
            self.w.add(Z.role_scenario(st))

    def check_common(self, rc, calls):
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        st = self.w.state()
        self.assertTrue(all(s["status"] == "done" for s in st["steps"]), st["steps"])
        got = self.w.claude_calls()
        self.assertEqual(len(got), calls)
        loc = got[1]                                                    # analyze, then the local test-cases session
        self.assertEqual(loc["env"].get("ANTHROPIC_BASE_URL"), self.srv.url)
        self.assertEqual(loc["argv"][loc["argv"].index("--model") + 1], MODEL)
        self.assertEqual(loc["argv"][loc["argv"].index("--effort") + 1], defaults.LOCAL_REVIEW_EFFORT)
        for c in got[:1] + got[2:]:
            self.assertNotIn("ANTHROPIC_BASE_URL", c["env"], "a Claude session never gets the local server")
        self.assertEqual([b for m, p, b in self.srv.requests if p == "/api/chat"],
                         [localprovider.unload_body(MODEL)], "unloaded once, after the local session")
        self.assertEqual(store.attempt_numbers(self.w.paths(), STEP), [1], "no extra attempt")
        return st

    def test_the_local_answer_is_the_attempt_s(self):
        self.script(Z.TEST_CASES, claude_too=False)
        rc = self.w.run()
        st = self.check_common(rc, len(Z.ROLE_STEPS))
        fx = store.read_facts(self.w.paths(), STEP, 1)
        self.assertEqual((fx["session"]["provider"], fx["session"]["cost_basis"]), ("local", "local"))
        self.assertIsNone(fx["session"]["cost_usd"])
        self.assertEqual(fx["session"]["effort"], "low", "requested = the model and effort the local session ran")
        self.assertFalse([w for w in fx.get("warnings") or () if w["fact"] == "session.effort"])
        lt = fx["local_try"]
        self.assertEqual((lt["result"], lt["code"], lt["check"]["result"]), ("answered", None, "pass"))
        self.assertEqual(lt["session"]["prompt_tokens_max"], 30000)
        self.assertEqual(store.read_brief_or_none(self.w.paths(), STEP, 1)["session"]["provider"], "local")
        step = next(s for s in st["steps"] if s["id"] == STEP)
        self.assertEqual((step["local"]["tried"], step["local"]["answered"], step["local"]["fallbacks"]), (1, 1, 0))
        log = list(store.read_log(self.w.paths()))
        self.assertEqual([l["data"]["result"] for l in log if l["event"] == codes.LogEvent.LOCAL_SEAT.value],
                         ["answered"])
        self.assertFalse(os.path.exists(os.path.join(self.w.paths().attempt_dir(STEP, 1), defaults.LOCAL_RUN_DIR)))
        for other in ("analyze", "design"):
            self.assertNotIn("local_try", store.read_facts(self.w.paths(), other, 1), "only the seat tries")
        self.observed(answered=1, fallbacks=0)

    def test_a_refused_check_falls_back_to_claude_in_the_same_attempt(self):
        self.script(BAD, claude_too=True)
        rc = self.w.run()
        st = self.check_common(rc, len(Z.ROLE_STEPS) + 1)
        fx = store.read_facts(self.w.paths(), STEP, 1)
        self.assertEqual(fx["session"]["provider"], "anthropic")
        lt = fx["local_try"]
        self.assertEqual((lt["result"], lt["code"], lt["check"]["result"]), ("fallback", localseat.CODE_CHECK, "fail"))
        self.assertEqual((lt["reverted"], lt["set_aside"]), ([DOC], defaults.LOCAL_RUN_DIR))
        adir = self.w.paths().attempt_dir(STEP, 1)
        self.assertEqual(sorted(os.listdir(os.path.join(adir, defaults.LOCAL_RUN_DIR))),
                         ["brief.json", "result.json", "settings.json", "stderr.log", "stream.jsonl"])
        with open(os.path.join(adir, defaults.LOCAL_RUN_DIR, "brief.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["session"]["provider"], "local")
        self.assertNotIn("provider", store.read_brief_or_none(self.w.paths(), STEP, 1)["session"])
        with open(os.path.join(self.w.worktree, DOC), encoding="utf-8") as f:
            self.assertEqual(f.read(), Z.TEST_CASES, "the Claude session's document, not the local one's")
        step = next(s for s in st["steps"] if s["id"] == STEP)
        self.assertEqual(step["local"]["fallbacks"], 1)
        self.assertEqual(step["local"]["fallback_codes"], {localseat.CODE_CHECK: 1})
        self.assertEqual(step["local"]["fallback_usd"], 1.0, "the Claude session that took over")
        log = list(store.read_log(self.w.paths()))
        fb = [l for l in log if l["event"] == codes.LogEvent.LOCAL_FALLBACK.value]
        self.assertEqual([(l["code"], l["step"], l["attempt"]) for l in fb], [(localseat.CODE_CHECK, STEP, 1)])
        self.assertFalse([l for l in log if l["event"] == codes.LogEvent.STOP.value], "no question for it")
        self.observed(answered=0, fallbacks=1)

    def observed(self, answered, fallbacks):
        """1.5.11 R2 item 4: `/gld status`, the digest ledger's issue line (written only when its schema holds) and
        `metrics` count the local seat."""
        text = cli._format_status(cli.status_report(self.w.paths()))
        self.assertIn(f"- local model ({STEP}): answered {answered} · fell back {fallbacks}", text)
        lines, _ = digest.read(self.w.engine_home, Z.REPO)
        line = [l for l in lines if l["kind"] == digest.KIND_ISSUE][-1]
        self.assertEqual((line["local"]["answered"], line["local"]["fallbacks"], line["local"]["steps"]),
                         (answered, fallbacks, [STEP]))
        self.assertEqual(digest.summary(lines)["issues"]["local"]["fallbacks"], fallbacks)
        got = measure.scan(os.path.join(self.w.engine_home, "records"))[Z.REPO]["issues"]
        lf = measure.metrics(got)["reruns"]["local_fallback"]
        self.assertEqual((lf["tried"], lf["answered"], lf["count"]), (1, answered, fallbacks))
        if fallbacks:
            self.assertEqual(lf["codes"], {localseat.CODE_CHECK: 1})
            self.assertIn("check-failed 1; $1.00 on Claude", text)


if __name__ == "__main__":
    unittest.main()
