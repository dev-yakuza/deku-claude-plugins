# Method: property-based tests

1. For an acceptance criterion that holds for every value of a range, a list or an order, write the rule as one
   property ("for any …, …") with the repository's property-testing library.
2. Generate the inputs the code really takes — the same types and limits — not values it can never see.
3. Keep two or three example tests at the boundaries beside the property, so a failure reads plainly.
4. A failing property is shrunk to its smallest input; that input becomes an example test of its own.
