# Method: test-driven (tdd)

1. Take one acceptance criterion. Write the test that shows it, with the repository's own test runner, before the code.
2. Run it and see it fail for the reason you expect — a test that passes before the code proves nothing.
3. Write the least code that makes it pass, in the patterns the code around it already uses.
4. Clean up the code and the test while every test stays green, then take the next criterion.

The tests name the criterion they show. A criterion no unit or widget test can reach is said so, with the check that
shows it instead.
