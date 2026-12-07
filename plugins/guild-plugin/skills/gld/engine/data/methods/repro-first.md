# Method: reproduction first

1. Make the bug visible with the smallest automated test the repository's runner can run: the setup, the input and
   the assertion that fails today.
2. See it fail on the unchanged code, for the reason the Issue describes.
3. Follow the failing path through the code to the cause — the cause explains the reproduction.
4. Fix the cause, not the symptom; the reproduction turns green and stays in the suite.
