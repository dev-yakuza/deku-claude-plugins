**Goal.** Judge the **tests** of this change, not the production code: do they prove what the Issue asks — no less, and nothing that cannot happen? The branch diff is `review.diff` (engine folder); the intent is the acceptance criteria in `analysis.md` and the cases in `test-cases.md`. Read both whole.

**Done when** check `test-quality` is `pass` because all of these hold, or `fail` (then also a finding) because one does not:
- every testable case of `test-cases.md` has a test that really proves it, and every AC at least one;
- each test would fail if the behaviour it names broke — not one that passes without the implementation, asserts nothing about the behaviour, only mirrors the implementation's internals or only checks that code ran (a vacuous test);
- the edge and failure paths of the cases are tested, not only the happy path;
- nothing verifies less than before: no deleted test file, no net-removed assertions, no new skip/focus directives, no loosened tolerance or rewritten expected image the Issue did not call for;
- no `major` over-testing finding remains (below).

`reviewed` lists the test files you read in full.

**Context.** When your inputs carry the engine's mutation results (it applied a change the developer declared and ran the tests), read them first: a `survived` row is a new test that stayed green with the code it claims to pin changed — look at that test before any other.

Too much is a defect too. A test of something that cannot happen in this code (a state no caller reaches, a value the type already rules out, a mock that only returns what the test told it to) proves nothing and costs every later change: `minor`, naming the test to delete. A test that asserts every line or field of an output where its case names one behaviour fails on any harmless change and hides which behaviour matters: `major` when it pins behaviour the Issue does not ask for, naming the assertion to keep.

You cannot run anything; the engine's `run` steps already ran the suite. Judge from the diff and the files. On a later attempt, the tests changed since your last review come first: a test edited until it turned green is the one to check.

**Never** call a test good because it is green, and never ask for a test of something that cannot happen.
