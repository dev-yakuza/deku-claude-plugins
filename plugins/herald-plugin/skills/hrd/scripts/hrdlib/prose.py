"""Readability hints for the writer and the editor (warnings only — never a gate error).

Counts what makes prose tiring or machine-sounding: very long sentences, sentences packed with
numbers or parenthetical asides, the same label repeated, and stock phrases. 0.25.0 adds the
patterns readers take for generated text (the voice guides `scripts/voice/<lang>.md` explain
each one): the same sentence ending run after run, sentences opened by a connective, sentence
lengths that barely vary, stacked hedges, the "not X but Y" frame, translationese, filler
intensifiers repeated, bold "label:" lists, emoji bullets, headings that are all questions and
em dashes. Read from `gate-rules.json` `prose` (all keys optional; a malformed value falls back
to its default); the numbers are evidence for the editor's reader pass, not a verdict.
"""

import re

CJK_LANGS = {"ko": 90, "ja": 80, "zh": 70}
WORD_LIMIT = 35

# phrases that read as filler or as generated text, per language (substring match, so only
# phrases that are rarely ordinary prose)
STOCK = {
    "ko": ["결론적으로", "살펴보겠습니다", "알아보겠습니다", "알아보도록 하겠습니다",
           "것이 중요합니다", "도움이 되셨", "도움이 되길", "요약하자면",
           # 0.25.0: chatbot openers and closings, inflated words, hook lines
           "물론입니다", "함께 알아보", "함께 살펴보", "자세히 알아보", "정리해 보겠습니다",
           "많은 분들이 궁금해", "시사하는 바가 크", "시사하는 바가 많", "라고 해도 과언이 아닙니다",
           "혁신적인", "획기적인", "시너지", "다각도로", "유기적으로", "게임 체인저",
           "새로운 지평", "첫걸음을 내딛", "여정을 시작", "불편한 진실", "가장 좋은 점은?",
           "놓치지 마세요", "한 단계 더 나아가"],
    "ja": ["いかがでしたか", "について解説します", "について見ていきましょう", "ことが重要です",
           "参考になれば", "まとめると",
           # 0.25.0
           "本記事では", "この記事では", "詳しく解説", "見ていきましょう", "解説していきます",
           "いかがだったでしょうか", "お役に立てれば", "ぜひ参考に", "と言っても過言ではありません",
           "の世界に飛び込", "最大限に引き出", "革新的な", "画期的な", "シームレス", "包括的な",
           "多角的な", "価値を提供", "深い理解を促"],
    "en": ["delve", "delves", "delved", "delving", "in today's fast-paced", "it's important to note", "it is important to note",
           "in conclusion", "a testament to", "whether you're a", "in the ever-evolving", "embark on",
           "embarks on", "embarked on", "embarking on",
           # 0.25.0
           "tapestry", "tapestries", "navigate the complexities", "plays a crucial role", "plays a pivotal role",
           "underscores the importance", "it's worth noting", "it is worth noting", "let's dive",
           "game-changer", "game changer", "ever-changing",
           "look no further", "nestled", "i hope this helps",
           "seamless", "transformative", "cutting-edge", "revolutionize", "in the realm of",
           "a rich history", "the landscape of"],
}

# 0.25.0 — patterns that are ordinary once and read as generated when they pile up. Each list is
# matched longest first, never counting one place twice.
# translationese (regular expressions): structures carried over from English (or another
# language) word for word — only forms native prose rarely needs (ko locative 있어요, ja
# することで / において on their own are ordinary and not counted)
TRANSLATIONESE = {
    "ko": [r"함에 있어", r"하는 데 있어", r"에 있어서(?:는|도|의)", r"에 있어서(?=[ ,])", r"에 의해",
           r"되어(?:지|집|져|진|질)", r"가지고 있습니다", r"에 위치한", r"필요로 하",
           r"것은 사실입니다", r"그것은", r"그들은", r"그녀는"],  # (pronouns: English-style subjects)
    "ja": [r"ことで[^。！？]{0,30}可能", r"の観点から", r"することにより", r"が挙げられます",
           r"ことが可能", r"可能になります", r"を実現します", r"を提供します", r"彼らは", r"彼女は"],
}
# a sentence that ends on a hedge (ko/ja: the end of the sentence; en: anywhere in it)
HEDGES = {
    "ko": ["것으로 보입니다", "것으로 보인다", "라고 할 수 있습니다", "라고 할 수 있다", "다고 할 수 있습니다",
           "다고 할 수 있다", "라고 볼 수 있습니다", "다고 볼 수 있습니다", "수 있을 것입니다", "지도 모릅니다",
           "않을까 싶습니다", "것 같습니다", "것으로 예상됩니다", "것으로 판단됩니다"],
    "ja": ["と考えられます", "と考えられる", "と言えるでしょう", "と言えます", "ではないでしょうか",
           "可能性があります", "かもしれません", "と思われます", "でしょう"],  # (とされています: attribution, not a hedge)
    "en": ["arguably", "it could be argued", "may potentially", "could potentially", "it is possible that",
           "to some extent", "generally speaking", "it seems that", "tends to be", "tend to be"],
}
# sentence openers: a connective at the start of the sentence
OPENERS = {
    "ko": ["또한", "그리고", "게다가", "더불어", "나아가", "아울러", "따라서", "이처럼", "이렇듯", "결국",
           "즉", "요컨대", "이를 통해"],
    "ja": ["また", "さらに", "加えて", "そして", "一方で", "しかしながら", "つまり", "要するに", "したがって",
           "このように", "結果として"],
    "en": ["additionally", "moreover", "furthermore", "in addition", "overall", "ultimately",
           "importantly", "notably", "consequently", "thus"],
}
# the "not X but Y" frame (and its cousin "not only X but also Y")
CONTRAST = {
    "ko": re.compile(r"아니라(?![면고])"),  # 아니라면 / 아니라고 are a condition and a quote
    "ja": re.compile(r"ではなく|じゃなく|だけでなく"),
    "en": re.compile(r"\bnot (?:just|only|merely|simply)\b|\brather than\b|\b(?:isn't|is not|it's not) about\b", re.I),
}
# filler intensifiers and evaluative words: fine once, a tell when the same one keeps coming
FILLER = {
    "ko": ["다양한", "중요한", "중요합니다", "효과적", "필수적", "핵심", "적극적", "원활", "매우", "굉장히"],
    "ja": ["重要", "様々な", "さまざまな", "効果的", "欠かせません", "鍵となり", "非常に", "かなり", "本質"],
    "en": ["crucial", "essential", "various", "vital", "significant", "comprehensive"],
}
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\u2705\u274C\u2B06\u27A1]")
BOLD_RE = re.compile(r"\*\*[^*\n]+?\*\*|__[^_\n]+?__")
BOLD_LABEL_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\*\*[^*]+?\*\*\s*[:：]|\*\*[^*]+?[:：]\*\*)")
HEADING_RE = re.compile(r"^\s{0,3}(#{2,6})\s+(.*?)\s*#*\s*$")
QUESTION_HEADING_RE = re.compile(r"[?？]$|とは$|とは[?？]?$|(?:이란|란)[?？]?$")
DEFAULTS = {"max_numbers": 5, "max_asides": 2, "repeat_label": 3,
            # 0.25.0
            "same_ending_run": 5, "opener_percent": 20, "hedge_percent": 15, "max_contrast": 4,
            "max_translationese": 4, "repeat_filler": 4, "rhythm_percent": 20, "max_bold_labels": 3,
            "max_dashes": 3}

# config.language may be a name rather than a code (init: "else the content language")
LANG_NAMES = {"korean": "ko", "한국어": "ko", "kr": "ko", "japanese": "ja", "日本語": "ja", "jp": "ja", "chinese": "zh",
              "中文": "zh", "汉语": "zh", "中國語": "zh", "english": "en"}

FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
SETEXT_RE = re.compile(r"^\s*(=+|-+)\s*$")
BREAK_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
DELIM_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*$|^\s*\|\s*:?-+:?\s*\|\s*$")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
CLOSERS = "\"'”’」』)）]*_"
ENDING_CLOSERS = CLOSERS + "。．.!?！？ "
# Latin punctuation ends a sentence before whitespace; CJK punctuation ends it outright
_C = re.escape(CLOSERS)
# where a sentence ends (closing quotes stay with it): Latin punctuation before whitespace; CJK
# punctuation outright, or after closing quotes only before whitespace — 「はい。」と言った is one
SENT_END_RE = re.compile(r"[.!?][%s]*(?=\s)|[。！？]+(?![%s！？。])|[。！？]+[%s]+(?=\s|$)" % (_C, _C, _C))
QUOTE_OPEN, QUOTE_CLOSE = "「『", "」』"
WEEKDAY_RE = re.compile(r"^[월화수목금토일]$|^[月火水木金土日]$")
ABBREV_RE = re.compile(r"\b(?:e\.g|i\.e|vs|cf|Mr|Mrs|Ms|Dr|St|No|Fig)\.$")
ASIDE_RE = re.compile(r"[(（]([^()（）]{1,80})[)）]")
NUM_RE = re.compile(r"\d+(?:[.,:/-]\d+)*")
# a date or time written in words counts as one number: 7월 5일, 2026年7月5日, 3시 30분
DATE_RE = re.compile(r"(?:\d+\s*(?:년|年)\s*)?\d+\s*(?:월|月)\s*\d+\s*(?:일|日)|\d+\s*(?:시|時)\s*\d+\s*(?:분|分)")
JA_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
KANJI_RE = re.compile(r"[\u3400-\u9fff]")
KANA_ONLY_RE = re.compile(r"^[\u3040-\u30ffー・\s]+$")
BLOCK_OPEN_RE = re.compile(r"<(script|style)\b", re.I)


def _int(v, default, low):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= low else default


def _pct(v, default):
    return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 100 else default


def _rules(rules):
    r = rules if isinstance(rules, dict) else {}
    phrases = r.get("stock_phrases")
    return {
        "check": r.get("check", True) is not False,
        "max_sentence": _int(r.get("max_sentence"), None, 1),
        "max_numbers": _int(r.get("max_numbers"), DEFAULTS["max_numbers"], 1),
        "max_asides": _int(r.get("max_asides"), DEFAULTS["max_asides"], 1),
        "repeat_label": _int(r.get("repeat_label"), DEFAULTS["repeat_label"], 2),
        "stock_phrases": [p for p in phrases if isinstance(p, str) and p.strip()] if isinstance(phrases, list) else [],
        # 0.25.0: the generated-text patterns (`tells: false` turns only these off)
        "tells": r.get("tells", True) is not False,
        "same_ending_run": _int(r.get("same_ending_run"), DEFAULTS["same_ending_run"], 3),
        "opener_percent": _pct(r.get("opener_percent"), DEFAULTS["opener_percent"]),
        "hedge_percent": _pct(r.get("hedge_percent"), DEFAULTS["hedge_percent"]),
        "max_contrast": _int(r.get("max_contrast"), DEFAULTS["max_contrast"], 1),
        "max_translationese": _int(r.get("max_translationese"), DEFAULTS["max_translationese"], 1),
        "repeat_filler": _int(r.get("repeat_filler"), DEFAULTS["repeat_filler"], 2),
        "rhythm_percent": _pct(r.get("rhythm_percent"), DEFAULTS["rhythm_percent"]),
        "max_bold_labels": _int(r.get("max_bold_labels"), DEFAULTS["max_bold_labels"], 1),
        "max_dashes": _int(r.get("max_dashes"), DEFAULTS["max_dashes"], 1),
    }


def _clean(line):
    text = re.sub(r"(`+)[^`]*?\1", "", line)  # inline code is not prose
    text = re.sub(r"!\[[^\]]*\]\((?:[^()\s]|\([^()]*\))*(?:\s+[^)]*)?\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\((?:[^()\s]|\([^()]*\))*(?:\s+[^)]*)?\)", r"\1", text)
    return re.sub(r"<[^>]+>", "", text).strip()


def _paragraphs(body, offset=0):
    """Prose paragraphs as lists of (file line, text): no code, tables, headings, blockquotes
    (quotes are verbatim — never a reason to reword), comments, script/style blocks or
    HTML-only lines; each list item, and each indented paragraph inside one, stands alone."""
    out, cur = [], []
    fence, comment, block, in_list, table = None, False, None, False, False
    cur_list = False  # the paragraph in progress is a list item

    def flush():
        if cur:
            out.append(list(cur))
            cur.clear()

    for i, raw in enumerate(body.replace("\r\n", "\n").split("\n"), 1):
        line = raw.strip()
        if comment:
            if "-->" not in line:
                continue
            comment = False
            line = line.split("-->", 1)[1].strip()
        if block:
            if re.search(r"</%s\s*>" % block, line, re.I):
                block = None
            continue
        fm = FENCE_RE.match(raw)
        if fence:
            if fm and fm.group(1)[0] == fence[0] and len(fm.group(1)) >= len(fence) and not raw.strip()[len(fm.group(1)):].strip():
                fence = None
            continue
        if fm:
            fence = fm.group(1)
            flush()
            continue
        line = re.sub(r"<!--.*?-->", "", line)
        if "<!--" in line:
            line, comment = line.split("<!--", 1)[0].strip(), True
        m = BLOCK_OPEN_RE.search(line)
        if m:
            flush()
            if not re.search(r"</%s\s*>" % m.group(1), line, re.I):
                block = m.group(1)
            continue
        if not line:
            table = False
            flush()
            continue
        if table and "|" in line:
            continue
        table = False
        if DELIM_RE.match(line) and "|" in line:  # table delimiter row: the line above was its header
            if cur:
                cur.pop()
            flush()
            table = True
            continue
        if SETEXT_RE.match(raw) and cur and not cur_list:  # the paragraph above was a heading
            cur.clear()
            continue
        if BREAK_RE.match(line):  # thematic break
            flush()
            continue
        indented = raw.startswith("    ") or raw.startswith("\t")
        if not indented and not LIST_RE.match(line):
            in_list = in_list and bool(cur)
        is_code = indented and not cur and not in_list
        mdx = (not cur and re.match(r"^(import|export)\s.*(\bfrom\s+['\"]|[=;{]|['\"]\s*;?$)", line)) \
            or line.startswith(":::")
        if line.startswith(("|", "#", ">")) or line.count("|") >= 2 or is_code or mdx:
            flush()
            continue
        text = _clean(line)
        if not text:
            flush()
            continue
        if LIST_RE.match(line):
            flush()
            in_list = cur_list = True
            text = LIST_RE.sub("", text)
        elif not cur:
            cur_list = False
        cur.append((i + offset, text))
    flush()
    return out


def _sentences(body, offset=0):
    """(file line where the sentence starts, sentence)."""
    for para in _paragraphs(body, offset):
        yield from _para_sentences(para)


def _para_sentences(para):
    """The sentences of one `_paragraphs` paragraph, as (file line, sentence)."""
    text, starts = "", []
    for line, piece in para:
        if text:
            text += " "
        starts.append((len(text), line))
        text += piece

    def line_at(at):
        return max(ln for off, ln in starts if off <= at)

    start, out = 0, []
    for m in SENT_END_RE.finditer(text):
        piece = text[start:m.end()]
        if ABBREV_RE.search(piece):
            continue  # "e.g." ends no sentence
        if sum(piece.count(c) for c in QUOTE_OPEN) > sum(piece.count(c) for c in QUOTE_CLOSE):
            continue  # inside 「…」 dialogue
        out.append((start, m.end()))
        start = m.end()
    out.append((start, len(text)))
    for a, b in out:
        piece = text[a:b]
        if piece.strip():
            yield line_at(a + len(piece) - len(piece.lstrip())), piece.strip()


def _asides(sentence, lang):
    """Parenthetical asides, not counting glosses — they are content, not hedges:
    Japanese readings 空港(くうこう) in any language; in other languages also a translation
    right after Japanese/Chinese text or a 「」 quote (搭乗券(탑승권), 「はい」(네)) and Hanja
    after a word (한국어(韓國語))."""
    found = []
    for m in ASIDE_RE.finditer(sentence):
        inner = m.group(1).strip()
        before = sentence[:m.start()].rstrip()
        last = before[-1] if before else ""
        if last and KANA_ONLY_RE.match(inner) and KANJI_RE.match(last):
            continue
        if WEEKDAY_RE.match(inner):  # a date's weekday, 12월 6일(일)
            continue
        if lang not in ("ja", "zh") and last and (JA_CHAR_RE.match(last) or last in "」』" or JA_CHAR_RE.search(inner)):
            continue  # a gloss: Japanese/Chinese around it (搭乗券(탑승권), 음독(音読み), 한국어(韓國語))
        found.append(inner)
    return found


def _excerpt(s, n=40):
    return s if len(s) <= n else s[:n] + "…"


def _count(text, phrases, lang, regex=False):
    """{phrase: count} for the phrases in `text`, longest first, one place counted once, case
    ignored; English phrases match whole words. `regex`: the phrases are patterns, reported by
    pattern (their readable form)."""
    phrases = [p for p in phrases if p]
    if not phrases:
        return {}
    order = sorted(set(phrases), key=len, reverse=True)
    # named groups: a pattern's own groups never shift which phrase matched
    alts = ["(?P<p%d>%s)" % (n, p if regex else re.escape(p)) for n, p in enumerate(order)]
    body = "|".join(alts)
    pat = re.compile(r"(?<!\w)(?:%s)(?!\w)" % body if lang == "en" else body, re.I)
    out = {}
    for m in pat.finditer(text):
        i = int(m.lastgroup[1:])
        k = _readable(order[i]) if regex else order[i].lower()
        out[k] = out.get(k, 0) + 1
    return out


def _readable(pattern):
    """A translationese pattern as a reader sees it: ことで[^。！？]{0,30}可能 → ことで…可能."""
    return re.sub(r"\(\?=[^)]*\)", "", re.sub(r"\[[^\]]*\]\{[^}]*\}", "…", pattern)).replace("(?:", "(")


def _listing(counts, n=6):
    return ", ".join("%s ×%d" % (k, c) for k, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:n])


def _ending(s, lang):
    """The last characters of a sentence that ends with punctuation (closers dropped), or None:
    three for Japanese (します / ています), four for Korean (있습니다 / 것입니다)."""
    if not re.search(r"[.。!?！？][%s]*$" % re.escape(CLOSERS), s):
        return None
    core = s.rstrip(ENDING_CLOSERS)
    n = 4 if lang == "ko" else 3
    return core[-n:] if len(core) >= n else None


def _opens(s, lang):
    """The connective the sentence starts with, or None."""
    for o in sorted(OPENERS.get(lang, []), key=len, reverse=True):
        if lang == "en":
            if re.match(r"%s\b[ ,]" % re.escape(o), s, re.I):
                return o
        elif s.startswith(o):
            nxt = s[len(o):len(o) + 1]
            if nxt and nxt in (" ,，" if lang == "ko" else "、，,"):
                return o
    return None


def _hedged(s, lang):
    hs = HEDGES.get(lang, [])
    if lang == "en":
        low = s.lower()
        return any(re.search(r"\b%s\b" % re.escape(h), low) for h in hs)
    core = s.rstrip(ENDING_CLOSERS)
    return any(core.endswith(h) for h in hs)


def _raw_lines(body, offset=0):
    """(file line, raw line) outside code fences, HTML comments and script/style blocks."""
    fence, comment, block = None, False, None
    for i, raw in enumerate((body or "").replace("\r\n", "\n").split("\n"), 1):
        line = raw
        if comment:
            if "-->" not in line:
                continue
            comment, line = False, line.split("-->", 1)[1]
        if block:
            if re.search(r"</%s\s*>" % block, line, re.I):
                block = None
            continue
        fm = FENCE_RE.match(raw)
        if fence:
            if fm and fm.group(1)[0] == fence[0] and len(fm.group(1)) >= len(fence):
                fence = None
            continue
        if fm:
            fence = fm.group(1)
            continue
        line = re.sub(r"<!--.*?-->", "", line)
        if "<!--" in line:
            line, comment = line.split("<!--", 1)[0], True
        m = BLOCK_OPEN_RE.search(line)
        if m and not re.search(r"</%s\s*>" % m.group(1), line, re.I):
            block = m.group(1)
            continue
        yield i + offset, line


def _tells(body, sentences, sizes, lang, r, offset):
    """0.25.0: the generated-text patterns, as hint lines."""
    out = []
    n = len(sentences)
    text = " ".join(s for _, s in sentences)
    chars = len(re.sub(r"\s", "", text))
    scale = chars // 1000  # a long article may carry a few more before it reads as a habit
    # the same ending, sentence after sentence
    if lang in ("ko", "ja"):
        runs, cur, start, prev = [], 0, None, None
        for line, s in sentences + [(0, "")]:
            e = _ending(s, lang) if s else None
            if e is not None and e == prev:
                cur += 1
            else:
                if prev is not None and cur >= r["same_ending_run"]:
                    runs.append("line %d: %d in a row end «…%s»" % (start, cur, prev.strip()))
                cur, start = (1, line) if e is not None else (0, None)
            prev = e
        if runs:
            out.append("prose: the same sentence ending %d+ times in a row — vary the endings or merge "
                       "sentences (%s)" % (r["same_ending_run"], "; ".join(runs[:5])))
    # connectives opening sentence after sentence
    opened = {}
    for _, s in sentences:
        o = _opens(s, lang)
        if o:
            opened[o] = opened.get(o, 0) + 1
    k = sum(opened.values())
    if n and k >= 4 and 100 * k >= r["opener_percent"] * n:
        out.append("prose: %d of %d sentences open with a connective (%s) — let the order carry the link"
                   % (k, n, _listing(opened)))
    # hedged sentences
    hedged = [(line, s) for line, s in sentences if _hedged(s, lang)]
    if n and len(hedged) >= 3 and 100 * len(hedged) >= r["hedge_percent"] * n:
        out.append("prose: %d of %d sentences hedge — say it plainly, or give the reason for the doubt once (%s)"
                   % (len(hedged), n, "; ".join("line %d «%s»" % (ln, _excerpt(s)) for ln, s in hedged[:4])))
    # "not X but Y"
    pat = CONTRAST.get(lang)
    c = len(pat.findall(text)) if pat else 0
    if c >= max(r["max_contrast"], scale):
        out.append("prose: the \"not X but Y\" frame %d times — state what is, without the foil" % c)
    # translationese
    tr = _count(text, TRANSLATIONESE.get(lang, []), lang, regex=True)
    if sum(tr.values()) >= max(r["max_translationese"], scale):
        out.append("prose: translationese %d times (%s) — write the structure this language uses"
                   % (sum(tr.values()), _listing(tr)))
    # filler intensifiers repeated
    fill = {w: c for w, c in _count(text, FILLER.get(lang, []), lang).items() if c >= r["repeat_filler"]}
    if fill:
        out.append("prose: the same filler word again and again (%s) — a number, a name or a reason instead"
                   % _listing(fill))
    # even rhythm
    if len(sizes) >= 15:  # a short piece is too few sentences to judge its rhythm
        mean = sum(sizes) / len(sizes)
        sd = (sum((x - mean) ** 2 for x in sizes) / len(sizes)) ** 0.5
        if mean and 100 * sd < r["rhythm_percent"] * mean:
            out.append("prose: sentence lengths barely vary (%d sentences, mean %.0f, spread %d%% of the mean) — mix short "
                       "and longer sentences" % (len(sizes), mean, round(100 * sd / mean)))
    # dashes
    dashes = text.count("\u2014")
    if dashes >= r["max_dashes"] and (lang in ("ko", "ja", "zh") or 8 * dashes >= n):
        out.append("prose: %d em dashes (—) — a comma, a period or parentheses read more naturally" % dashes)
    # markdown habits
    labels, emoji, bolds, heads = [], [], 0, []
    for line, raw in _raw_lines(body, offset):
        raw = re.sub(r"(`+)[^`]*?\1", "", raw)  # inline code is not prose (`__init__` is no bold)
        h = HEADING_RE.match(raw)
        if h:
            heads.append(h.group(2).strip())
            if EMOJI_RE.search(h.group(2)):
                emoji.append(line)
            continue
        if BOLD_LABEL_RE.match(raw):
            labels.append(line)
        if LIST_RE.match(raw) and EMOJI_RE.match(LIST_RE.sub("", raw.strip())):
            emoji.append(line)
        if not raw.lstrip().startswith(("|", ">")):
            bolds += len(BOLD_RE.findall(raw))
    if len(labels) >= r["max_bold_labels"]:
        out.append("prose: %d list items start with a bold \"label:\" (lines %s) — plain items or a sentence"
                   % (len(labels), ", ".join(map(str, labels[:6]))))
    if bolds >= 6 and bolds * 400 >= max(chars, 1):
        out.append("prose: %d bold spans in %d characters — keep bold for the one thing the reader must not miss"
                   % (bolds, chars))
    if len(emoji) >= 2:
        out.append("prose: emoji on %d headings or list items (lines %s)" % (len(emoji), ", ".join(map(str, emoji[:6]))))
    q = [h for h in heads if QUESTION_HEADING_RE.search(h)]
    if len(heads) >= 4 and 10 * len(q) >= 6 * len(heads):
        out.append("prose: %d of %d headings are questions — name what the section gives the reader" % (len(q), len(heads)))
    return out


def prose_report(body, language="en", rules=None, offset=0):
    """`offset`: lines before `body` in the file (the frontmatter), so line numbers match the file."""
    r = _rules(rules)
    if not r["check"]:
        return {"warnings": [], "stats": {}}
    name = str(language or "en").strip().lower()
    lang = LANG_NAMES.get(name) or re.split(r"[-_\s]", name)[0]
    cjk = lang in CJK_LANGS
    limit = r["max_sentence"] or (CJK_LANGS[lang] if cjk else WORD_LIMIT)
    warnings, long_, packed, crowded, labels, sizes = [], [], [], [], {}, []
    sentences = list(_sentences(body or "", offset))
    for line, s in sentences:
        # CJK: characters, with each Latin word or number counted as one (GitHub, 2026)
        size = len(re.sub(r"\s", "", re.sub(r"[A-Za-z0-9][A-Za-z0-9._-]*", "x", s))) if cjk else len(s.split())
        sizes.append(size)
        if size > limit:
            long_.append("line %d (%d) «%s»" % (line, size, _excerpt(s)))
        asides = _asides(s, lang)
        for a in asides:
            labels[a] = labels.get(a, 0) + 1
        if len(asides) >= r["max_asides"]:
            crowded.append("line %d (%d) «%s»" % (line, len(asides), _excerpt(s)))
        nums = len(NUM_RE.findall(DATE_RE.sub("0", s)))
        if nums >= r["max_numbers"]:
            packed.append("line %d (%d) «%s»" % (line, nums, _excerpt(s)))
    unit = "chars" if cjk else "words"
    if long_:
        warnings.append("prose: %d sentence(s) over %d %s — %s" % (len(long_), limit, unit, "; ".join(long_[:5])))
    if crowded:
        warnings.append("prose: %d sentence(s) with %d+ parenthetical asides — %s"
                        % (len(crowded), r["max_asides"], "; ".join(crowded[:5])))
    if packed:
        warnings.append("prose: %d sentence(s) with %d+ numbers — %s"
                        % (len(packed), r["max_numbers"], "; ".join(packed[:5])))
    for label, c in sorted(labels.items(), key=lambda kv: -kv[1]):
        if c >= r["repeat_label"]:
            warnings.append("prose: the aside (%s) appears %d times — state it once for its section or table" % (label, c))
    # longest first, each place once (について見ていきましょう is not also 見ていきましょう);
    # English ones as whole words (seamless is not seamlessly)
    stock = _count(" ".join(s for _, s in sentences), STOCK.get(lang, []) + r["stock_phrases"], lang)
    for phrase in STOCK.get(lang, []) + r["stock_phrases"]:
        c = stock.pop(phrase.lower(), 0)
        if c:
            warnings.append("prose: stock phrase %r ×%d" % (phrase, c))
    tells = _tells(body or "", sentences, sizes, lang, r, offset) if r["tells"] else []
    warnings += tells
    return {"warnings": warnings,
            "stats": {"sentences": len(sentences), "long": len(long_), "limit": limit, "unit": unit,
                      "crowded": len(crowded), "packed": len(packed), "tells": len(tells)}}


def safe_report(body, language, rules, offset=0):
    """prose_report that can never break the gate: an unexpected error becomes one hint."""
    try:
        return prose_report(body, language, rules, offset)
    except Exception as e:  # noqa: BLE001 — hints must never fail the gate
        return {"warnings": ["prose: hints unavailable (%s: %s)" % (type(e).__name__, e)], "stats": {}}
