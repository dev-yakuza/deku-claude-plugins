# Method: safety net first

1. Before changing the structure, find the tests that pin the behaviour of the code you will move. Where there are
   none, write them against today's code and see them pass.
2. Change the structure in small steps; run the tests after each one. A step that turns a test red is undone, not
   patched.
3. Change no behaviour: same outputs, errors, side effects and public interface.
