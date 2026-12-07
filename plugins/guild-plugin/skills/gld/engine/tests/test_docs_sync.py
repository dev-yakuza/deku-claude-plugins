"""1.2.0 K3 (plan-6-7 §3.2 K3, NEXT B3): the user documents held equal to the code — compared, not generated.

  class            document                                   code
  ResumeAnswers    commands/engine/resume.md `## Answers`     every answer a human gets at a stop: the H1 matrix
                                                              (tests.test_human_seat — each leader situation × the way
                                                              it reaches a human, each human stop; stage 3 and 4) —
                                                              lifecycle.pending_question's allowed answers — and the
                                                              epic's stops (epic.allowed_answers)
  SwitchTable      README.md / README.ko.md / README.ja.md    features.KNOWN: name, default, requires
                   `### Feature switches` table
  SwitchNames      every `features.<name>` in the READMEs,    a KNOWN name (or a key of features.state())
                   SKILL.md and commands/**/*.md

A failure says which document to fix: when the code changes (K1 turns a default on, H1 adds a human answer), the
document follows — the test reads the code, never a copy of it.

No LLM, no network, no git.
"""

import glob
import os
import re
import unittest

from gxengine import codes, epic, features, lifecycle
from tests import test_human_seat as H

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.dirname(ENGINE)
PLUGIN = os.path.dirname(os.path.dirname(SKILL))
COMMANDS = os.path.join(SKILL, "commands")
READMES = {"README.md": "### Feature switches", "README.ko.md": "### 기능 스위치", "README.ja.md": "### 機能スイッチ"}
TICK = re.compile(r"`([^`]+)`")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def table_after(text, heading):
    """The rows of the first markdown table after the line `heading` (cells stripped; `\\|` is a literal bar)."""
    lines = text.splitlines()
    at = lines.index(heading)
    rows, started = [], False
    for line in lines[at + 1:]:
        if line.startswith("|"):
            started = True
            cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
            if not all(set(c) <= set("-: ") for c in cells):
                rows.append(cells)
        elif started or line.startswith("#"):
            break
    return rows[1:]                                       # without the header


def human_answers():
    """{answer: {stop reason, …}} — every answer a human may give and the stops where it is offered."""
    got = {}

    def add(q):
        for a in q["allowed_answers"]:
            got.setdefault(a, set()).add(q["reason"])

    for stage in H.STAGES:
        for _, sit, proc, state, step, kw in H.leader_cells(stage):
            for _, st, _, _ in H.ways(sit, stage, proc, state, step, kw):
                add(lifecycle.pending_question(st, stage, kw["soft_acknowledged"], proc))
        for _, proc, state, soft in H.human_stops(stage):
            add(lifecycle.pending_question(state, stage, soft, proc))
    for reason in codes.StopReason.values():
        add({"reason": reason, "allowed_answers": epic.allowed_answers({"reason": reason})})
    return got


class ResumeAnswers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = table_after(read(os.path.join(COMMANDS, "engine", "resume.md")), "## Answers")
        cls.human = human_answers()

    def test_every_human_answer_is_a_row(self):
        doc = [TICK.fullmatch(r[0]).group(1) for r in self.rows]
        self.assertEqual(len(doc), len(set(doc)), doc)
        self.assertEqual(set(doc), set(self.human),
                         "commands/engine/resume.md `## Answers` lists every answer a human gets, and no other")

    def test_the_stops_a_row_names_offer_its_answer(self):
        for answer, at, _ in self.rows:
            answer = TICK.fullmatch(answer).group(1)
            for stop in TICK.findall(at):
                with self.subTest(answer=answer, stop=stop):
                    self.assertIn(stop, codes.StopReason.values())
                    self.assertIn(stop, self.human.get(answer, ()), f"`{answer}` is not a human's answer at `{stop}`")

    def test_leader_only_answers_are_not_rows(self):
        """1.2.0 L2: once-more / split are the leader's last judgment at a cap — a human never gets limit-reached."""
        self.assertFalse({codes.LeaderAnswer.ONCE_MORE.value, codes.LeaderAnswer.SPLIT.value} & set(self.human))


class SwitchTable(unittest.TestCase):
    def test_each_readme_table_is_features_known(self):
        for name, heading in READMES.items():
            rows = table_after(read(os.path.join(PLUGIN, name)), heading)
            with self.subTest(readme=name):
                got = {TICK.fullmatch(r[0]).group(1): (r[1], r[2]) for r in rows}
                self.assertEqual(len(got), len(rows))
                self.assertEqual(list(got), list(features.KNOWN), "the table lists features.KNOWN in its order")
                for sw, spec in features.KNOWN.items():
                    want = ("`on`" if spec["default"] else "`off`",
                            " + ".join(f"`{n}`" for n in spec["requires"])        # 1.2.0 FR1: one or more
                            if spec.get("requires") else "—")
                    self.assertEqual(got[sw], want, f"{name}: {sw} (default, requires)")


class SwitchNames(unittest.TestCase):
    def test_every_named_switch_is_known(self):
        allowed = set(features.KNOWN) | set(features.state(None))
        docs = [os.path.join(PLUGIN, n) for n in READMES] + [os.path.join(SKILL, "SKILL.md")]
        docs += glob.glob(os.path.join(COMMANDS, "**", "*.md"), recursive=True)
        for path in sorted(docs):
            for name in re.findall(r"\bfeatures\.([a-z][a-z0-9-]*)", read(path)):
                with self.subTest(doc=os.path.relpath(path, PLUGIN), switch=name):
                    self.assertIn(name, allowed)


if __name__ == "__main__":
    unittest.main()
