# Script guide

How this repository's videos are written. The script writer reads it; edit it as the channel finds its voice.

- Say what the source says. Every claim in the narration maps to an excerpt of the source (`claims-map.json`).
- Teaching notes: general knowledge a learner needs and the source does not say (a reading, a grammar rule) goes in a
  marked block — `<!-- studio:note -->` on its own line, a blank line above it, a narration paragraph or a
  `:::bullets` / `:::table` / `:::markdown` card right below it. Plain text, no numbers or dates; at most 4 marked
  blocks and 8 note texts (each table cell or bullet counts), never in scene 1 or a quote, and never a way to reach
  the length. The fact-checker gives each a basis and the person approves them at ①.
- One idea per scene; a scene title is a short noun phrase.
- Narration is for the ear: short sentences, no parentheses, numbers as they are spoken. Write dates and hours with
  digits (`5일`, `3시`): Studio's number check reads them reliably.
- Text in another script or language (for example Japanese in a Korean video) goes on screen (`:::quote`, `:::table`,
  captions); the narration reads it in the video's language.
- Images: only the ones the source analysis marks usable, by their `script_src` path, as a block of their own:
  `::image{src="<script_src>"}` (s2v shows no Markdown image `![…](…)` on its own line — it is an error). Show every
  usable image where it fits; one left out goes in the claims map's `unused_images` with a one-line reason, which the
  person reads at ①.
- Scene 1 is the title scene: the hook in one or two sentences and one visual, `::title[<the frontmatter title>]`,
  after its narration. s2v takes the thumbnail from it, so the thumbnail says what the video is. A title scene shorter
  than 10 seconds joins the next chapter in the chapter list (YouTube's minimum chapter length). Only `#` (level 1)
  headings start scenes.
- The layout is board's: the script names no `layout` beyond the printed lines (board sets it and the script keeps
  it).
- Every scene needs a visual, and its first visual is what shows from the scene's start: `::title[…]` with a label, a
  block from the table below or an image. A scene with only narration shows the bare background — s2v warns
  `no-visual` and Studio's check fails. A `::title[…]` goes after the scene's last paragraph (it still shows from the
  scene's start; sentence ids stay). When an image is dropped (its license is unusable), replace it with the block
  that fits its content or `::title[…]` here, at the script stage: board cannot add or remove blocks.
- A title's label is on-screen text, judged at ① like the narration: reuse the scene heading or a sentence of the
  claims map rather than a new statement.
- Frontmatter: the lines `state.py next <video> --enter script` prints, exactly — the default narrator's `cast:`
  block (part of the script from the start: s2v's content hash includes it) and `outputs.<output>` with `aspect`,
  `maxDuration` and, where they apply, `subtitles: word` (9:16), a platform's `layout` or `shot`.
- Length: every output plays the whole script. `maxDuration` is the format's upper bound, or a platform's smaller
  limit (then the `targetDuration` range ends below it too). `targetDuration` comes from the brief's estimate,
  within the printed range: s2v lint passes a script within ±15 % of it, and only that range keeps s2v's own estimate
  inside the format's range. Too short: lengthen with claims from the brief, never by lowering `targetDuration` below
  the range. s2v lint only warns past them, Studio's check fails.
- The claims map (`work/<lang>/claims-map.json`): every claim the script uses, its excerpt exactly as in `source.md`,
  and every text of the script that says it — narration sentences, on-screen text (table cells, bullets, captions,
  quotes) and titles that state something. Write it whole with one Write; on a change, rewrite it with one Write.

## Blocks

Pick each visual from the shape of what the scene says (the syntax: `setup.py doc s2v-syntax`):

| The content | The block |
|---|---|
| one to four numbers | `:::stat` |
| a procedure or a timeline | `:::steps` |
| a change over time | `:::chart{type=line}` |
| parts of a whole | `:::chart{type=pie}` |
| items compared | `:::compare`, or bars (`:::chart`, `type=column`) |
| a structure, a relation or a flow | `:::svg` or `:::diagram` |
| a quotation | `:::quote` |
| anything else | `:::bullets` |

Item limits: `:::steps` 2–7 items, `:::stat` 1–4, a pie at least 2 rows; more than 8 rows in a pie or column chart
draws a warning.

- Variety: a number, a procedure or a comparison in the source is never shown as a plain text card, and two scenes in
  a row do not open with the same kind of text card (teaching notes aside: a note is a paragraph or a `:::bullets`,
  `:::table` or `:::markdown` card).
- On-screen text is checked like the narration: chart cells and `unit`, stat and steps text, svg labels and a
  diagram's text go, as they show on screen, into the claims map's `sentences` (a link holds no number and no term of
  the excerpts). Keep svg labels few; for a diagram list the whole mermaid text, as written. Never chart a number the
  source does not give.
- A `unit=%` pie adds up to 100 (s2v's `chart-pie-total` fails the check): when the source's rounded shares do not,
  use a column chart or a table instead.
- `:::svg`: simple shapes, arrows and labels you draw. Colors only `var(--s2v-…)` (the theme is board's: a shape left
  black fails on a dark theme, `svg-color`). Never copy a picture, logo or third-party mark of the source. A drawing
  needs no CREDITS entry: the person approves it as content at ① and sees it at ③.
- No `::video`: Studio's check fails it (a generated clip has no credit, notice or person's pick yet, and a video
  file is not a usable asset).
- Motion is board's: leave out `reveal`, `appear`, `pace`, `count` and `:cue`, and keep the ones board wrote. A cue
  warning s2v prints at this stage (`reveal-no-cue`, `reveal-unreached`, `svg-part`) is a `warning:` line for board,
  not a failure here.
