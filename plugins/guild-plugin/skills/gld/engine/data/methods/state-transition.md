# Method: state transitions

1. List the states the flow or screen can be in (loading, empty, loaded, error, each step of a flow).
2. Write a table: state, event, next state, what the user sees. Every state has a way out; every event in every state
   has a row, or a line saying it cannot happen there and why.
3. Name where the state lives in the code (the state class, store or widget) and which file handles each event.
4. Each row the acceptance criteria name becomes a test case.
