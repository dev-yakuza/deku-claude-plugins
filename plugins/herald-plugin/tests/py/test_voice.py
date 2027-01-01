"""0.25.0 — prose that reads as a person's: the generated-text patterns in the `prose` hints and
the voice guides the writer, editor and translator read (design/herald/17-natural-voice.md)."""

import os
import re
import unittest

from helpers import SCRIPTS  # noqa: F401  (sys.path set up by helpers)
from hrdlib.prose import prose_report

SKILL = os.path.dirname(SCRIPTS)


def hints(body, lang, rules=None):
    return " | ".join(prose_report(body, lang, rules)["warnings"])


KO_AI = """## 시간 관리란?

오늘은 시간 관리에 대해 정리합니다.

시간 관리는 단순히 일을 빨리 하는 것이 아니라 중요한 일을 먼저 하는 것입니다. 또한 시간 관리를 통해 다양한 효과를 얻을 수 있습니다. 또한 업무에 있어서 생산성이 높아지는 것으로 보입니다. 따라서 계획을 세우는 것이 중요한 출발점이라고 할 수 있습니다. 그리고 휴식을 통해 다양한 에너지를 얻을 수 있습니다. 즉, 균형을 통해 다양한 성과를 얻을 수 있습니다. 결국 작은 습관이 큰 변화를 만드는 것으로 보입니다. 결과는 습관에 의해 결정되어집니다.

- **계획**: 하루를 미리 설계합니다.
- **집중**: 한 번에 한 가지만 합니다.
- **휴식**: 중간에 쉽니다.

## 왜 중요할까?

꾸준함이 아니라 방향입니다. 결과가 아니라 과정입니다. 성공은 속도가 아니라 지속입니다. 시간 관리는 중요한 도구입니다 — 그것은 삶을 바꿉니다 — 그리고 중요한 습관입니다 — 분명히.

## 어떻게 시작할까?

## 무엇을 준비할까?
"""

JA_AI = """時間管理は重要です。さらに、効率化において欠かせません。また、計画することで成果が可能になります。加えて、休憩も重要だと考えられます。さらに、習慣化も重要と言えるでしょう。また、集中が鍵となります。つまり、重要なのは継続ではないでしょうか。そして、振り返りが成功につながると考えられます。
"""

EN_AI = """Additionally, planning matters. Moreover, it is arguably the first step. Furthermore, rest may potentially help. Ultimately, habits tend to be what lasts. It's not just speed, it's direction. Success is not about effort — it's about focus — and rhythm — always.
"""

KO_HUMAN = """신청은 3월 14일 오후 6시에 마감됩니다. 접수 창구가 두 곳뿐이라, 마감 30분 전이면 줄이 건물 밖까지 늘어서요.

서류가 한 장이라도 빠지면 그날은 접수가 안 됩니다. 여권 사본은 두 장 챙기세요. 창구에서 한 장을 가져가고, 나머지 한 장은 사진을 붙이는 데 씁니다.

점심시간인 12시부터 1시까지는 한 곳만 엽니다. 그 시간에 가면 기다리는 시간이 두 배쯤 된다고 보면 됩니다. 가장 한산한 시간은 오전 9시 직후입니다.

결과는 문자로 옵니다. 보통 2주 안에 오지만, 3월에는 신청이 몰려 한 달 가까이 걸린 해도 있었습니다. 3주가 지나도 소식이 없다면 접수증 번호로 조회하면 됩니다. 조회 페이지는 주말에도 열려 있고, 접수증 번호 열두 자리만 있으면 됩니다.

수수료는 현금으로만 받습니다. 근처 편의점 ATM은 줄이 길어서 미리 뽑아 두는 편이 낫습니다. 잔돈은 거슬러 주지만 만 원권 이상은 받지 않는 창구도 있습니다.

처음이라면 안내 데스크부터 들르세요. 번호표와 함께 빠진 서류가 없는지 봐 줍니다.
"""

JA_HUMAN = """申請の締め切りは3月14日の18時です。窓口は二つしかないので、締め切りの30分前には建物の外まで列ができます。

書類が一枚でも足りないと、その日は受け付けてもらえません。パスポートのコピーは二枚持っていきましょう。一枚は窓口に出し、もう一枚は写真を貼るのに使います。

昼休みの12時から13時は、窓口が一つだけになります。この時間に行くと、待ち時間はおよそ倍です。いちばん空いているのは朝9時の開庁直後。

結果はメールで届きます。ふつうは2週間以内ですが、3月は申請が集中し、1か月近くかかった年もありました。3週間たっても連絡がなければ、受付票の番号で照会できます。照会ページは週末も開いていて、受付票の12桁の番号があれば足ります。

手数料は現金のみ。近くのコンビニのATMは混むので、前日に下ろしておくと安心です。

初めてなら、まず案内カウンターへ。番号札を渡すついでに、書類がそろっているかを見てくれます。
"""


class VoicePatternCase(unittest.TestCase):
    def test_korean_generated_patterns_are_hinted(self):
        h = hints(KO_AI, "ko")
        self.assertIn("open with a connective", h)
        self.assertIn("또한 ×2", h)
        self.assertIn("sentences hedge", h)
        self.assertIn("translationese", h)
        self.assertIn("에 의해 ×1", h)
        self.assertNotIn("을 통해", h)  # a means is ordinary Korean (review R2 n3)
        self.assertIn("filler word", h)
        self.assertIn("중요한 ×4", h)
        self.assertIn("em dashes", h)
        self.assertIn('bold "label:"', h)
        self.assertIn("4 of 4 headings are questions", h)
        self.assertIn('"not X but Y" frame', h)

    def test_japanese_generated_patterns_are_hinted(self):
        h = hints(JA_AI, "ja")
        self.assertIn("open with a connective", h)
        self.assertIn("さらに ×2", h)
        self.assertIn("sentences hedge", h)
        self.assertIn("重要 ×4", h)
        self.assertEqual(hints("本記事では詳しく解説します。いかがでしたか。", "ja").count("stock phrase"), 3)
        # longest first, each place once
        self.assertEqual(hints("について見ていきましょう。", "ja").count("stock phrase"), 1)
        self.assertEqual(hints("함께 알아보겠습니다.", "ko").count("stock phrase"), 1)

    def test_english_generated_patterns_are_hinted(self):
        h = hints(EN_AI, "en")
        self.assertIn("open with a connective", h)
        self.assertIn("sentences hedge", h)
        self.assertIn("em dashes", h)

    def test_human_like_prose_stays_quiet(self):
        for body, lang in ((KO_HUMAN, "ko"), (JA_HUMAN, "ja")):
            rep = prose_report(body, lang)
            self.assertEqual(rep["warnings"], [], (lang, rep["warnings"]))
            self.assertGreaterEqual(rep["stats"]["sentences"], 15, lang)
            self.assertEqual(rep["stats"]["tells"], 0)

    def test_same_ending_run(self):
        run = "".join("항목 %d은 따로 확인할 수 있습니다. " % i for i in range(6))
        self.assertIn("6 in a row end «…있습니다»", hints(run, "ko"))
        self.assertNotIn("in a row", hints(run, "ko", {"same_ending_run": 7}))
        mixed = "첫째 날은 쉽니다. 둘째 날은 걷습니다. 셋째 날에 시험이 있어요. 넷째 날은 비었습니다. 다섯째 날은 쉽니다."
        self.assertNotIn("in a row", hints(mixed, "ko"))
        ja = "".join("項目%dを確認しています。" % i for i in range(5))
        self.assertIn("5 in a row end «…います»", hints(ja, "ja"))
        self.assertNotIn("in a row", hints(ja, "en"))  # English has no ending check

    def test_even_rhythm_needs_enough_sentences(self):
        even = "이 문장은 길이가 거의 같습니다. " * 16
        self.assertIn("lengths barely vary", hints(even, "ko"))
        self.assertNotIn("lengths barely vary", hints("이 문장은 길이가 거의 같습니다. " * 14, "ko"))
        self.assertNotIn("lengths barely vary", hints(even, "ko", {"tells": False}))

    def test_openers_need_a_boundary(self):
        # 또한 as a word, また only before 、 — 또한다 / またの are not openers
        self.assertNotIn("connective", hints("또한다면 좋습니다. " * 6, "ko"))
        self.assertNotIn("connective", hints("またの機会にします。" * 6, "ja"))
        self.assertIn("connective", hints("また、来ます。" * 6, "ja"))
        self.assertNotIn("connective", hints("Thusly named. " * 6, "en"))

    def test_markdown_habits_skip_code_tables_and_quotes(self):
        body = ("```\n- **a**: b\n- **c**: d\n- **e**: f\n## 🚀 x?\n```\n\n"
                "| **a** | **b** | **c** | **d** | **e** | **f** |\n\n"
                "> **q** **w** **e** **r** **t** **y**\n\nPlain text here.\n")
        self.assertEqual(prose_report(body, "en")["warnings"], [])
        emoji = "## ✅ Start\n\n- 👉 one\n- two\n"
        self.assertIn("emoji on 2", hints(emoji, "en"))
        bold = " ".join("**w%d**" % i for i in range(6)) + " end."
        self.assertIn("bold spans", hints(bold, "en"))

    def test_rules_tune_and_turn_off_only_the_tells(self):
        self.assertNotIn("connective", hints(KO_AI, "ko", {"opener_percent": 90}))
        self.assertNotIn("translationese", hints(KO_AI, "ko", {"max_translationese": 30}))
        off = hints(KO_AI + "\n\n결론적으로 끝입니다.\n", "ko", {"tells": False})
        self.assertIn("'결론적으로'", off)  # stock phrases stay
        for key in ("connective", "hedge", "translationese", "filler", "em dashes", "label", "headings"):
            self.assertNotIn(key, off)
        for bad in ({"opener_percent": 0}, {"opener_percent": 101}, {"hedge_percent": "15"},
                    {"same_ending_run": 2}, {"max_dashes": True}, {"tells": "no"}):
            self.assertIn("open with a connective", hints(KO_AI, "ko", bad), bad)

    def test_long_articles_allow_a_few_more(self):
        filler = "시장 상황과 관계없이 일정은 변하지 않았고 창구 운영 시간도 그대로 유지되었습니다. " * 40
        few = "이 제도는 장점을 가지고 있습니다. 심사관에 의해 정해집니다. 서류가 제출되어집니다. 업무에 있어서 빠릅니다. "
        self.assertIn("translationese", hints(few, "ko"))
        self.assertNotIn("translationese", hints(filler * 4 + few, "ko"))


class VoiceFalsePositiveCase(unittest.TestCase):
    """Review R1: ordinary native prose the first catalogs misread."""

    def test_korean_locative_and_conditionals(self):
        loc = "열쇠는 책상 위에 있어요. 우산은 현관에 있어요. 지갑은 가방 안에 있고요. 표는 서랍에 있어요."
        self.assertNotIn("translationese", hints(loc, "ko"))
        cond = ("필수가 아니라면 빼도 됩니다. 본인이 아니라면 위임장이 필요합니다. 학생이 아니라면 할인은 없습니다. "
                "주말이 아니라면 문을 엽니다. 그가 아니라고 말했습니다.")
        self.assertNotIn("not X but Y", hints(cond, "ko"))
        self.assertIn("translationese", hints("업무에 있어서는 빠릅니다. 관리에 있어서도 같습니다. 심사관에 의해 정해집니다. "
                                              "서류가 제출되어집니다.", "ko"))

    def test_japanese_native_technical_prose(self):
        ja = ("キャッシュを有効にすることで応答が速くなります。本番環境においては設定を分けます。CI においても同じ手順を使います。"
              "ログを確認することで原因がわかります。設定ファイルに関しては後で触れます。")
        self.assertNotIn("translationese", hints(ja, "ja"))
        self.assertIn("ことで…可能 ×4", hints("計画を立てることで、効率的な学習が可能になります。" * 4, "ja"))

    def test_attribution_is_not_a_hedge(self):
        ja = "富士山は日本一高い山とされています。" * 3 + "登山道は四つあると言われています。" * 2
        self.assertNotIn("hedge", hints(ja, "ja"))

    def test_inline_code_is_not_bold_and_english_stock_needs_whole_words(self):
        py = "Call `__init__` then `__name__` and `__main__` plus `__all__`, `__doc__`, `__file__` here."
        self.assertEqual(prose_report(py, "en")["warnings"], [])
        self.assertNotIn("bold", hints("`__init__`와 `__name__`, `__main__`, `__all__`, `__doc__`, `__file__`를 봅니다.", "ko"))
        tech = "Unlock the screen. It serves as a wrapper, seamlessly integrated. 프로그래밍 패러다임을 봅니다."
        self.assertEqual(prose_report(tech, "en")["warnings"], [])
        self.assertIn("'seamless' ×1", hints("A seamless flow.", "en"))
        self.assertIn("'delving' ×1", hints("Delving deeper.", "en"))
        self.assertNotIn("stock", hints("A deep dive into the logs.", "en"))
        self.assertNotIn("translationese", hints("하이코리아를 통해 합니다. 문자를 통해 옵니다. 앱을 통해 냅니다. 우편을 통해 보냅니다.", "ko"))


class VoiceGuideCase(unittest.TestCase):
    def read(self, *p):
        with open(os.path.join(SKILL, *p), encoding="utf-8") as f:
            return f.read()

    def test_guides_exist_with_the_sections_roles_rely_on(self):
        for lang, marks in (("ko", ["## 0.", "## 2.", "## 3.", "## 4."]),
                            ("ja", ["## 0.", "## 2.", "## 3.", "## 4."]),
                            ("en", ["## 0.", "## 2.", "## 3.", "## 4."])):
            text = self.read("scripts", "voice", "%s.md" % lang)
            for m in marks:
                self.assertIn(m, text, (lang, m))
            self.assertIn("0.25.0", text)

    def test_roles_read_the_guide_and_never_invent_experience(self):
        for role in ("writer", "editor", "translator"):
            text = self.read("templates", "agents", "%s.md" % role)
            persona = text.split("<!-- herald:persona:start -->")[1].split("<!-- herald:persona:end -->")[0]
            self.assertIn(".claude/herald/scripts/voice/<lang>.md", persona, role)
            self.assertNotIn("{{", persona, role)
        self.assertIn("invented experience", self.read("templates", "agents", "writer.md"))
        for lang in ("ko", "ja", "en"):
            guide = self.read("scripts", "voice", "%s.md" % lang)
            self.assertTrue(re.search(r"research\.md", guide), lang)

    def test_style_marker_matches_update(self):
        tmpl = self.read("templates", "editorial", "style-guide.md.tmpl")
        upd = self.read("commands", "update.md")
        v = re.search(r"<!-- herald:style ([0-9.]+) -->", tmpl).group(1)
        self.assertIn("(now `%s`)" % v, upd)
        self.assertEqual(v, "0.25.0")

    def test_gate_rules_comment_names_every_prose_key(self):
        from hrdlib.prose import DEFAULTS
        text = self.read("templates", "editorial", "gate-rules.json.tmpl")
        for key in DEFAULTS:
            self.assertIn(key, text, key)


if __name__ == "__main__":
    unittest.main()
