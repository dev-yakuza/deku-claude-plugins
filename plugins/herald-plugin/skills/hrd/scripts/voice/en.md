# Voice guide — prose that reads as written by a person (Herald 0.25.0)

A central document for the writer, editor, translator and auditor. The site's
`docs/editorial/style-guide.md` always comes first; this adds only how to remove the habits that
make text read as generated. The gate's `prose` hints count candidates for the patterns below —
evidence, never a verdict. For a language with no guide of its own, §0, §1 and §4 apply as they
are and §2 applies by analogy (its phrases are English; look for that language's equivalents).

## 0. Aim and limits

- The aim is prose a first-time reader follows in one pass, as if someone who knows the subject
  were explaining it. It is **not** to beat AI detectors; never rewrite to move a detector score.
- **Never invent experience.** No "when I tried it", no students or customers, no testimonial
  unless `research.md` holds it. A human voice comes from specifics, order, rhythm and reasons —
  not from a made-up narrator.
- Never add typos, inconsistent spelling or broken grammar on purpose. House rules stay consistent.
- Accuracy first: a fact's condition or limit stays — make it one plainer sentence, never drop it.

## 1. What differs

| Written by a person | Reads as generated |
|---|---|
| Answers the reader's question first | Opens by restating the title ("In this article, we'll explore…") |
| Names, numbers, dates, places | Generalities that fit any article ("timing is crucial") |
| A reason after a rule | "is essential", "plays a crucial role", no reason |
| Sentence length and shape vary | Every sentence the same length and build |
| The order of sentences carries the logic | "Additionally", "Moreover", "Furthermore" on every sentence |
| States what is known; says once why something is uncertain | Hedges on every claim ("arguably", "may potentially") |
| Each section has its own shape | Every section is definition → three benefits → caveat |

## 2. Patterns and fixes

### 2.1 Chatbot openers and closers
"In today's fast-paced world", "Whether you're a … or a …", "Let's dive in", "In conclusion",
"I hope this helps", a closing paragraph that repeats the body. → First sentence: the answer or the
key fact. Last: the one next step, or one last fact the body did not give.

### 2.2 Puffed-up significance and vocabulary
"a testament to", "plays a pivotal role", "underscores the importance", "rich tapestry",
"ever-evolving landscape", "nestled", "seamless", "transformative", "delve", and the same
"crucial / essential / various / significant" again and again. → A number, a name, an example.

### 2.3 Stacked hedges
"arguably", "it could be argued", "may potentially", "to some extent", "it's worth noting".
→ State supported facts plainly; give the reason for real uncertainty once. Attribution
("according to", "is said to") is not a hedge — keep it; a claim that only says "may" stays "may".

### 2.4 The "not X but Y" frame and fake twists
"It's not just X, it's Y", "X isn't about A — it's about B", "rather than X", "The truth is?",
"Here's the best part:", "Most people…". → Say Y, with its support.

### 2.5 The rule of three and template sections
Lists that are always three items of equal length; every section on one template; every heading
a question. → Let the content set the count; name what each section gives the reader.

### 2.6 Connective openers and trailing "-ing" analysis
"Additionally", "Moreover", "Furthermore", "Ultimately" opening sentence after sentence; a
sentence ending in ", highlighting its importance" / ", reflecting a broader trend". → Drop the
connective; cut the trailing clause or turn it into a sentence with a fact.

### 2.7 Formatting habits
Bold on every line, "- **Label:** text" lists, emoji bullets, Title Case Headings where the house
uses sentence case, em dashes where a comma or parentheses would do. → Bold for the one thing the
reader must not miss; plain list items; the house's heading case.

### 2.8 Sentences that fit anywhere
If a sentence could move to another company's or another topic's article unchanged, it carries no
information: fill it with this article's facts (claims) or delete it.

## 3. When translating (translator)

Rewrite in the target language rather than carrying the source's sentence structure over; facts,
conditions and figures stay exactly. A long source sentence may become two — each maps in the
claims map to the same `source` sentence and claims. The gate's `prose` hints run on the
translation too: check that the translation did not add habits the source did not have.

## 4. Editor checklist (reader pass)

Read once as a first-time reader and list, with locations: restated openers and repeating closers
(2.1); puffed-up words and repeated fillers (2.2); stacked hedges (2.3); the "not X but Y" frame and
twists (2.4); threes and one template everywhere (2.5); connective openers and trailing analysis
(2.6); formatting habits (2.7); sentences that fit anywhere (2.8). Confirm or set aside each hint.
Blocking (theme `tone`) only when the gate's `prose` hint reported the pattern and reading
confirms it is a habit of the whole article, or when the opening or closing paragraph is a 2.1
chatbot opener or closer; anything else is a note — a pattern or two the hints stay quiet about
is within what people write. Never ask for invented experience — ask for the research's facts.
