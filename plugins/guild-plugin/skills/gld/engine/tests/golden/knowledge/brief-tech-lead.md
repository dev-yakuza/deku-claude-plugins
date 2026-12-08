Knowledge the engine matched for this step (read-only; from this repository's earlier Issues and curated knowledge)

budget 1500 tokens, 505 used · 11 candidates · 2 left out (kind 2)

- [decision · engine] plan @ plan-gate — feature template. The cache key must carry the locale: change src/cache.py only, keep the public API… — src/cache.py, src/locale.py · #11
  feature template. The cache key must carry the locale: change src/cache.py only, keep the public API of src/locale.py. - Out of scope: the UI strings.
  id `k:e64f5678b682b28c`
- [fact · curated] Keys — src/cache.py
  - Keys are built in `src/cache.py` by `make_key`. ``` ## not a heading (code) ```
  id `k:0785fe2dc30c2cef`
- [decision · engine] rerun @ on-fail-exceeded — Keep the locale fallback in src/locale.py; do not touch src/ui.py. — src/locale.py, src/ui.py · #12
  Keep the locale fallback in src/locale.py; do not touch src/ui.py.
  id `k:140e7298190a0bda`
- [fact · curated] Eviction — src/cache.py, docs/specs/11/analysis.md
  Copies the map (`src/cache.py`, see `docs/specs/11/analysis.md`).
  id `k:2276c85cae1b1d31`
- [fact · curated] cache keys and their locale part — src/cache.py
  cache keys and their locale part (`src/cache.py` · `src/locale/**`)
  id `k:79094a36bb121d6e`
- [finding · role] The key drops the region part of the locale (en-GB and en-US collide). — src/cache.py:44 · #11 · reported by a role, to be checked
  The key drops the region part of the locale (en-GB and en-US collide).
  id `k:ad3b3bc86ef5fb84`
- [decision · engine] approve @ done-gate — All 3 ACs checked against the diff; src/cache.py keys by (locale, id) now. — src/cache.py · #11
  All 3 ACs checked against the diff; src/cache.py keys by (locale, id) now.
  id `k:2ce3c81698a3cd6a`
- [discovery · role] The debug panel prints the token [REDACTED:gate-7] from ~/.config/widgets/env. — src/ui.py · #12 · reported by a role, to be checked
  The debug panel prints the token [REDACTED:gate-7] from ~/.config/widgets/env.
  id `k:8e98169adca026f9`
- [discovery · engine] The eviction loop copies the whole map each time; it is out of this Issue's scope. — src/cache.py:40-52 · #11
  The eviction loop copies the whole map each time; it is out of this Issue's scope.
  id `k:ee378ebe4daa0c34`

Left out (title · why):
- cache keys are built in one helper · kind · `k:e4e016378b882f92`
- Stop copying the cache map on eviction · kind · `k:1fbe62557cfda7d8`
