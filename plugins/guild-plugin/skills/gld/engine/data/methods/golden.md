# Method: golden files

1. Find how the repository already writes and compares its golden files — the helper, the folder, the size and font
   setup, the command that updates them — and do it the same way. Do not bring in a second way.
2. One golden per screen state an acceptance criterion names (empty, loaded, error, the edge case), not one per widget.
3. A new or changed golden comes with the reason the image changed, in the repository's golden reason record when it
   has one.
4. Behaviour a golden cannot show (a tap, a value, an order) is a plain test beside it.
