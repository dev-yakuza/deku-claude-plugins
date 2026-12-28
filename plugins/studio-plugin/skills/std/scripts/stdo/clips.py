"""AI video clips (s2v 0.18 `::video{gen=…}`): the repository's consent, each pick key's state and the board's clip
rules. Read-only: nothing here writes (state.py's clip commands record, the checks judge).

0.2.9 shipped the foundations dark (`CONSENT_COMMAND` off). 0.2.10 turns them on: the person consents with
`setup.py config video-consent` (the lines below — the license summary of the pinned model and Studio's conditions,
fixed translations in the repository's language — and the `영상동의 <h12>` answer), and `consent_state` judges the
committed record against the lock in this machine's s2v checkout (`videogen.lock.json`, `lock_from_file`). The guard
and lock.py judge a clip build with `build_argv_problem`; ① binds the clips' spec, ③ the consent record.

A pick key (16 hex, s2v inspect `clips[].key`) is what a clip is a picture of: the prompt, the `from=` file, length,
size and seed. Two blocks with the same inputs share one key and one record. `state.clips` holds the person's record
per key: `{clip_ids, round, choice: pick|fallback|pending, pick, clip_sha256, h12, answer, approved_by, at}` —
`pending` is a redo waiting for its new round (no decision: the board check does not pass it)."""

import json
import os
import re

from .state.hashes import hash_of

# on since 0.2.10 (`setup.py config video-consent`); a test switches it off to check that every path closes
CONSENT_COMMAND = True
# the version of Studio's own conditions shown at consent: raise it when their wording changes (asks again)
CONSENT_TERMS = 1
CONSENT_FIELDS = ("license", "license_url", "license_sha256", "model", "model_revision")
MIN_S2V = (0, 18, 0)
# a failed candidate with one of these exits may come out on a plain rerun: 73 machine busy, 75 memory limit,
# 76 disk low, 130 interrupted (s2v README "Exit codes")
RETRY_EXITS = frozenset((73, 75, 76, 130))
STATES = ("recorded", "need-pick", "need-build", "failed")
CHOICES = ("pick", "fallback", "pending")
KEY_RE = re.compile(r"^[0-9a-f]{16}$")
PICK_RE = re.compile(r"^r(\d{1,4})-([1-4])$")
PICKED_RE = re.compile(r"^clips/([0-9a-f]{16})\.mp4$")
TAKES_MAX = 2  # takes= 1–2: the pick question has room for every candidate
PROMPT_MAX = 400  # gen="…": English in plain ASCII, at most this many characters (0.2.10, D16)

OFF_WHY = "AI video generation cannot be turned on in this version of Studio"
NO_CONSENT = "this repository has no person's consent to AI video generation (setup.py config video-consent)"
NO_LOCK = "s2v names no pinned video model (videogen.lock.json) — the consent cannot be checked"
UNKNOWN_LICENSE = "this s2v pins a license Studio has no summary for — update Studio"

# s2v's pinned video model: <s2v>/videogen.lock.json (s2v clip-status.ts lockOf)
LOCK_FILE = "videogen.lock.json"
LOCK_MAX = 1 << 20

# ---------- the consent's lines (D18: per license_sha256 and per language, fixed — never translated again) ----------

LANGS = ("ko", "en", "ja")
# the LTX-2 Community License Agreement as s2v 0.18.0 pins it (the model's LICENSE file, dated 2026-08-11)
LTX2_LICENSE_SHA256 = "f73a218c7d5acb02e607d6ac3b1ae11f26b346f08674e0cbad3f0f0e600244e1"
# the label prefix `영상동의` stays Korean in every language (the label is fixed, D5)
HEAD = {
    "ko": ("영상동의 모델: %s @ %s", "영상동의 라이선스: %s — %s", "영상동의 LICENSE sha256: %s"),
    "en": ("영상동의 model: %s @ %s", "영상동의 license: %s — %s", "영상동의 LICENSE sha256: %s"),
    "ja": ("영상동의 モデル: %s @ %s", "영상동의 ライセンス: %s — %s", "영상동의 LICENSE sha256: %s"),
}
QUESTION = {"ko": "AI 영상 생성 동의 · hash %s", "en": "AI video generation consent · hash %s",
            "ja": "AI動画生成の同意 · hash %s"}
# the license's summary: only for a LICENSE Studio has read (raise CONSENT_TERMS when the conditions' wording changes)
# each entry also names the license as that LICENSE calls itself (`license`) and the form of its address
# (`license_url`: a pattern over the lock's own repo and revision) — consent_lines refuses a lock whose name or address
# for this sha is another (the lock file is a file on this machine; its first two lines must be the license read here)
LICENSE_TERMS = {
    LTX2_LICENSE_SHA256: {
        "license": "LTX-2 Community License Agreement",
        "license_url": r"https://huggingface\.co/{repo}/(?:blob|resolve)/{revision}/LICENSE",
        "ko": [
            '라이선스 요약 1: 연매출 US$1천만 이상 단체(자회사·계열사·공동 지배 회사 합산)는 좁은 비상업 목적(직간접 대가 없이, 개인의 상업과 무관한 학습·취미 또는 비운영 환경의 '
            '시험·평가·비상업 연구개발) 밖의 모든 이용에 라이선스 소유자(Lightricks)의 유료 라이선스가 필요하다 — 최종 사용자에게 영향을 주는 이용(영상 공개)이나 수익 활동은 '
            '비상업 목적이 아니다',
            '라이선스 요약 2: 생성물을 쓸 때 기계 생성임을 분명히 밝힌다(부속서 A 5항), 본인 동의 없이 실존 인물을 사칭하지 않는다(7항 — Studio는 더 엄격하게 실존 인물을 '
            '아예 그리지 않는다, 조건 1), AI 규제(EU AI Act 등)를 지키고 워터마크·메타데이터·출처 표시를 지우거나 우회하지 않는다(6조, 19항), 다른 모델의 상업적 학습과 '
            '라이선스 소유자의 상업 제품과 직접 경쟁하는 제품에 쓰지 않는다(18·20항), 부속서 A의 다른 금지 이용(속이려는 거짓 정보 3항, 의료 조언 12항 등)도 모두 지킨다',
            '라이선스 요약 3: 허용 이용 정책(AUP)은 라이선스 밖 문서로 갱신될 수 있고 이용 시점의 판이 적용된다 — 이 동의(해시)는 AUP를 묶지 않으니 쓸 때마다 최신 판을 '
            '따른다. 이 요약은 원문을 대신하지 않는다',
        ],
        "en": [
            'License summary 1: an entity with annual revenue of US$10M or more (counting subsidiaries, '
            'affiliates and companies under common control) needs a paid license from the license owner '
            '(Lightricks) for any use outside the narrow non-commercial purpose (with no direct or indirect '
            'payment: personal learning or hobby use unrelated to business, or testing, evaluation or '
            'non-commercial R&D outside production) — use that affects end users (publishing a video) or earns '
            'revenue is not non-commercial',
            'License summary 2: when you use the output, clearly disclose that it is machine-generated '
            '(Attachment A item 5); do not impersonate a real person without their consent (item 7 — Studio is '
            'stricter and never depicts real people, condition 1); follow AI regulations (EU AI Act and others) '
            'and do not remove or circumvent watermarks, metadata or provenance marks (section 6, item 19); do '
            'not use it to train other models for commercial use or in products that compete directly with the '
            "license owner's commercial products (items 18 and 20); follow every other prohibited use in "
            'Attachment A too (deceptive false information item 3, medical advice item 12, and others)',
            'License summary 3: the Acceptable Use Policy (AUP) is a document outside the license, may be '
            'updated, and the version in effect at the time of use applies — this consent (hash) does not pin '
            'the AUP, so follow the latest version each time. This summary does not replace the original text',
        ],
        "ja": [
            'ライセンス要約 1: 年間売上US$1,000万以上の団体(子会社・関連会社・共同支配下の会社を合算)は、狭い非商用目的(直接・間接の対価なしに、事業と無関係な個人の学習・趣味、または本番環境外でのテ'
            'スト・評価・非商用の研究開発)以外のすべての利用にライセンス所有者(Lightricks)の有料ライセンスが必要 — エンドユーザーに影響する利用(動画の公開)や収益活動は非商用目的ではない',
            'ライセンス要約 2: 生成物を使うときは機械生成であることを明示する(付属書A 第5項)、本人の同意なく実在の人物になりすまさない(第7項 — '
            'Studioはより厳しく実在の人物をそもそも描かない、条件1)、AI規制(EU AI '
            'Actなど)を守り、透かし・メタデータ・出所表示を削除・回避しない(第6条、第19項)、他のモデルの商用学習や、ライセンス所有者の商用製品と直接競合する製品に使わない(第18・20項)、付属書Aのそ'
            'の他の禁止利用(欺くための虚偽情報 第3項、医療助言 第12項など)もすべて守る',
            'ライセンス要約 3: 許容利用ポリシー(AUP)はライセンス外の文書で更新されることがあり、利用時点の版が適用される — '
            'この同意(ハッシュ)はAUPを固定しないため、使うたびに最新版に従う。この要約は原文に代わるものではない',
        ],
    },
}
CONDITIONS = {
    "ko": [
        'Studio 조건 1: 실존 인물·얼굴, 상표·로고·제품, 특정 건물이나 장소, 화면 글자·숫자·UI를 생성하지 않고, 그런 것이 보이는 그림을 from=으로 쓰지 '
        '않는다(작가·fact-checker·고르기 질문이 확인)',
        'Studio 조건 2: 고른 클립마다 CREDITS에 AI 생성 항목, 모든 플랫폼 설명란에 AI 고지 줄, 업로드 때 플랫폼의 AI 생성 고지 설정을 확인한다',
        'Studio 조건 3: 이 저장소의 영상을 내는 단체(자회사·계열사·공동 지배 회사 합산)는 연매출 US$1천만 미만이거나 라이선스 소유자와 유료 계약이 있다',
        'Studio 조건 4: 동의는 이 저장소 전체에 적용되고 harness 커밋으로 남는다. 포크·복제한 저장소는 이 기록을 물려받지만 다른 단체일 수 있다 — 그 단체가 조건 3을 '
        '다시 판단한다. 모델·라이선스·조건이 바뀌면 다시 묻는다. 끄기: config set video_generation off',
    ],
    "en": [
        'Studio condition 1: do not generate real people or faces, trademarks, logos or products, specific '
        'buildings or places, or on-screen text, numbers or UI, and do not use a picture showing any of '
        'these as from= (checked by the writer, the fact-checker and the pick question)',
        'Studio condition 2: for every picked clip, an AI-generated entry in CREDITS, an AI disclosure line '
        "in every platform description, and the platform's AI-generated disclosure setting checked at upload",
        "Studio condition 3: the entity publishing this repository's videos (counting subsidiaries, "
        'affiliates and companies under common control) has annual revenue under US$10M or a paid agreement '
        'with the license owner',
        'Studio condition 4: the consent applies to this whole repository and is kept as a harness commit. A '
        'forked or copied repository inherits this record but may belong to a different entity — that entity '
        'decides condition 3 again. You are asked again when the model, license or conditions change. Turn '
        'off: config set video_generation off',
    ],
    "ja": [
        'Studio 条件 1: 実在の人物・顔、商標・ロゴ・製品、特定の建物や場所、画面上の文字・数字・UIを生成せず、それらが写った画像をfrom=に使わない(作家・fact-checker・選択の質問が'
        '確認)',
        'Studio 条件 2: 選んだクリップごとにCREDITSへAI生成の項目、すべてのプラットフォームの説明欄にAI告知の行、アップロード時にプラットフォームのAI生成告知設定を確認する',
        'Studio 条件 3: このリポジトリの動画を公開する団体(子会社・関連会社・共同支配下の会社を合算)は年間売上US$1,000万未満であるか、ライセンス所有者と有料契約がある',
        'Studio 条件 4: 同意はこのリポジトリ全体に適用され、harnessコミットとして残る。フォーク・複製したリポジトリはこの記録を引き継ぐが別の団体かもしれない — '
        'その団体が条件3を改めて判断する。モデル・ライセンス・条件が変われば再度確認する。オフにする: config set video_generation off',
    ],
}


class UnknownLicense(ValueError):
    """The lock pins a LICENSE Studio has no summary for (or none): no consent lines (update Studio)."""


def consent_lang(lang):
    return lang if lang in LANGS else "en"


def license_mismatch(lock, terms):
    """The lock's license name and address against what Studio read for its LICENSE sha256 (LICENSE_TERMS): the
    reason they differ, else None."""
    sha12 = str(lock.get("license_sha256"))[:12]
    if lock.get("license") != terms.get("license"):
        return "the lock names the license %r, but the LICENSE (sha %s) Studio read is %r — update Studio or s2v" % (
            lock.get("license"), sha12, terms.get("license"))
    pat = terms.get("license_url") or ""
    url = pat.replace("{repo}", re.escape(str(lock.get("model") or ""))).replace(
        "{revision}", re.escape(str(lock.get("model_revision") or "")))
    if not isinstance(lock.get("license_url"), str) or not re.fullmatch(url, lock["license_url"]):
        return "the lock's license address %s is not the model's own LICENSE at its revision (sha %s) — update " \
               "Studio or s2v" % (lock.get("license_url"), sha12)
    return None


def consent_lines(lock, lang):
    """The ten lines the person agrees to, in the repository's language (ko, en or ja; any other: en): three from the
    lock, the license's summary (by its sha256), Studio's conditions. Raises UnknownLicense (no lock, a license
    Studio has not summarized, or a license name or address that is not the one Studio read for that sha). Every line is bound by consent_h12 (the lock's fields and CONSENT_TERMS)."""
    if not isinstance(lock, dict):
        raise UnknownLicense(NO_LOCK)
    terms = LICENSE_TERMS.get(lock.get("license_sha256")) if isinstance(lock.get("license_sha256"), str) else None
    if terms is None:
        raise UnknownLicense(UNKNOWN_LICENSE)
    why = license_mismatch(lock, terms)
    if why:
        raise UnknownLicense(why)
    lang = consent_lang(lang)
    h = HEAD[lang]
    return [h[0] % (lock.get("model"), str(lock.get("model_revision") or "")[:12]),
            h[1] % (lock.get("license"), lock.get("license_url")),
            h[2] % lock["license_sha256"][:12]] + list(terms[lang]) + list(CONDITIONS[lang])


def consent_header(h12, lang):
    return QUESTION[consent_lang(lang)] % h12


# ---------- the lock ----------

def lock_from_file(s2v_path):
    """`<s2v>/videogen.lock.json` read by s2v's own rule (clip-status.ts lockOf) as the dict `clip status --json`
    gives in `lock` — or None (no path, missing, unreadable, over 1 MiB, not JSON, a required string empty). `files` is
    any JSON object or array (JS `typeof === 'object'`); `license_sha256` is files.LICENSE.sha256 when that is a
    string, else None. The guard, setup.py, state.py, the checks and lock.py all judge the consent with this (D6)."""
    if not isinstance(s2v_path, str) or not s2v_path or "\0" in s2v_path:
        return None
    try:
        with open(os.path.join(s2v_path, LOCK_FILE), "rb") as f:
            raw = f.read(LOCK_MAX + 1)
    except OSError:
        return None
    if len(raw) > LOCK_MAX:
        return None

    def no_constant(name):
        raise ValueError(name)  # NaN and Infinity are not JSON (JS JSON.parse refuses them)
    try:
        lock = json.loads(raw.decode("utf-8"), parse_constant=no_constant)
    except (ValueError, UnicodeDecodeError):
        return None
    m = lock.get("model") if isinstance(lock, dict) else None
    runner = lock.get("runner") if isinstance(lock, dict) else None

    def text(v):
        return isinstance(v, str) and v != ""
    if not isinstance(m, dict) or not all(text(m.get(k)) for k in ("name", "repo", "revision", "license",
                                                                   "license_url")):
        return None
    files = m.get("files")
    if not isinstance(files, (dict, list)) or not isinstance(runner, dict) or not text(runner.get("revision")):
        return None
    lic = files.get("LICENSE") if isinstance(files, dict) else None
    sha = lic.get("sha256") if isinstance(lic, dict) else None
    return {"present": True, "model": m["repo"], "model_revision": m["revision"], "license": m["license"],
            "license_url": m["license_url"], "license_sha256": sha if isinstance(sha, str) else None,
            "runner_revision": runner["revision"]}


# ---------- consent ----------

def consent_h12(lock):
    """The consent's hash over what it agreed to, in a form that does not depend on the repository's language: the
    pinned model and license (lock_from_file) and Studio's conditions' version. The license's summary is a function
    of license_sha256, so it is bound too. The runner revision is recorded only (a new runner keeps the consent)."""
    lock = lock if isinstance(lock, dict) else {}
    return hash_of({"lock": {k: lock.get(k) for k in CONSENT_FIELDS}, "terms": CONSENT_TERMS})[:12]


def consent_record(cfg):
    v = (cfg or {}).get("video_generation") if isinstance(cfg, dict) else None
    c = v.get("consent") if isinstance(v, dict) else None
    return c if isinstance(c, dict) else None


def consent_state(cfg, lock):
    """(`ok` | `off` | `stale`, why or None). `lock`: lock_from_file's dict (None: unknown). The order is fixed:
    no record → off; no lock → stale; another h12 → stale naming the fields that differ (or Studio's conditions
    version); a license Studio has no summary for → stale; else ok."""
    if not CONSENT_COMMAND:
        return "off", OFF_WHY
    rec = consent_record(cfg)
    if rec is None:
        return "off", NO_CONSENT
    if not isinstance(lock, dict):
        return "stale", NO_LOCK
    if rec.get("preview_h12") != consent_h12(lock):
        diff = [k for k in CONSENT_FIELDS if rec.get(k) != lock.get(k)]
        return "stale", "the consent is for another model, license or Studio conditions (%s) — consent again" % (
            ", ".join(diff) if diff else "Studio conditions version %s → %d" % (rec.get("terms"), CONSENT_TERMS))
    if lock.get("license_sha256") not in LICENSE_TERMS:
        return "stale", UNKNOWN_LICENSE
    return "ok", None


def read_config(repo):
    try:
        with open(os.path.join(repo, ".claude", "studio", "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def repo_consent(repo, s2v_path):
    """consent_state of the repository's config against the lock file of this machine's s2v (machine.json's path)."""
    if not CONSENT_COMMAND:
        return "off", OFF_WHY
    return consent_state(read_config(repo), lock_from_file(s2v_path))


def record_consent(repo):
    """The video commit's consent (D19): the repository's committed record judged by itself — whole (its hash is its
    own fields' with Studio's conditions now) and for a license Studio knows — never this machine's lock (a
    colleague's other s2v still commits clips already picked). (`ok` | `off` | `stale`, why or None)."""
    if not CONSENT_COMMAND:
        return "off", OFF_WHY
    rec = consent_record(read_config(repo))
    if rec is None:
        return "off", NO_CONSENT
    if rec.get("preview_h12") != consent_h12(rec):
        return "stale", "the AI video consent is for another version of Studio's conditions (%s) — /std config " \
                        "consents again" % rec.get("terms")
    if rec.get("license_sha256") not in LICENSE_TERMS:
        return "stale", "this Studio does not know the consented license (sha %s) — update Studio" % (
            str(rec.get("license_sha256"))[:12])
    return "ok", None


# ---------- this machine (s2v clip status --json) ----------

def setup_command(s2v_path):
    """The person's own terminal command that downloads the model (the download is the license's acceptance)."""
    import shlex
    return "node %s clip setup --accept-ltx-license" % shlex.quote(
        os.path.join(s2v_path or "<s2v>", "packages", "cli", "dist", "main.js"))


def machine_why(status, s2v_path=None):
    """Why this machine cannot make clips now (None when s2v says ready) — one wording for clip-status, the consent
    preview and the writer's `clips:` line (plan §6.2)."""
    st = status if isinstance(status, dict) else {}
    if st.get("ready") is True:
        return None
    if not st.get("platform_ok"):
        return "this machine cannot make clips: AI video clips need macOS on Apple silicon — keep the fallback"
    if not st.get("ram_ok"):
        return "this Mac has %s GB of memory; AI video clips need 32 GB (48 GB recommended) — keep the fallback" % (
            st.get("ram_gb"),)
    if not isinstance(st.get("lock"), dict):
        return "s2v's videogen.lock.json is missing or unreadable — update s2v (yarn build)"
    if not st.get("model_set_up"):
        return "the model is not set up: the person runs %s in a terminal (downloads about 46 GB; needs about 54 GB " \
               "free; see s2v's README \"AI video clips\" for accepting the model license and logging in)" % (
                   setup_command(s2v_path),)
    return "s2v says this machine is not ready for clips (s2v clip status)"


def writer_value(repo, s2v_path, clip_status):
    """What `next --enter script` tells the writer after `clips: ` (plan §5.1) — None when the repository has no
    consent record (the output stays 0.2.9's). `clip_status`: a function () → s2v's clip status, called only when
    the consent is ok. "on" (the model not set up still counts: the person can fix that), "off — <why>",
    "no-machine — <why>" or "unknown — s2v clip status failed"."""
    if consent_record(read_config(repo)) is None:
        return None
    state, why = repo_consent(repo, s2v_path)
    if state != "ok":
        return "off — %s" % why
    try:
        st = clip_status()
    except Exception:  # noqa: BLE001 — any failure: the writer writes no gen block
        return "unknown — s2v clip status failed"
    if not isinstance(st, dict):
        return "unknown — s2v clip status failed"
    if st.get("platform_ok") is True and st.get("ram_ok") is True:
        return "on"
    return "no-machine — %s" % machine_why(st, s2v_path)


# ---------- the build's form (the guard and lock.py judge it with the same function) ----------

BUILD_FORM = ("in a Studio repository clip build runs only as `node <this machine's s2v>/packages/cli/dist/main.js "
              "clip build …` under lock.py — no node options, no environment prefix, options go after `clip build`, "
              "not from inside the s2v checkout")
# what a node process reads from its environment before s2v's code: lock.py drops them for a clip build's child
NODE_ENV = ("NODE_OPTIONS", "NODE_PATH")


def _inside(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def is_path_node(word, cwd, path=None):
    """`word` (a command's program) is the node on PATH: the word `node` itself, or a path that resolves (realpath)
    to the node PATH finds (`path`: the PATH to search, the process's when None). Any other file named `node` — a
    script the agent wrote — is not."""
    if word == "node":
        return True
    if not isinstance(word, str) or os.path.basename(word) != "node" or "/" not in word:
        return False
    import shutil
    found = shutil.which("node", path=path)
    if not found:
        return False
    if not os.path.isabs(word):
        if not cwd:
            return False
        word = os.path.join(cwd, word)
    return os.path.realpath(word) == os.path.realpath(found)


def build_argv_problem(argv, s2v_path, cwd, path=None):
    """None when `argv` (run in `cwd`) is exactly `node <s2v_path>/packages/cli/dist/main.js clip build …`: the
    program is the node on PATH (is_path_node), no node option before main.js, main.js resolves (realpath) to this
    machine's s2v's, `clip build` comes right after it, and the folder it runs in is not inside the s2v checkout (its
    node_modules and settings are never picked up). Else the reason. The guard and lock.py call this one function
    (plan §4.1); `path`: the PATH node is found in (the guard: the hook's; None: this process's)."""
    argv = list(argv or [])
    if any(not isinstance(a, str) for a in argv):
        return "a word of the command line cannot be read"
    if not s2v_path:
        return "this machine's s2v path is not set (machine.json)"
    if not cwd:
        return "the folder it runs in cannot be told"
    if len(argv) < 4 or not is_path_node(argv[0], cwd, path):
        return "not `node <s2v main.js> clip build …` (the program is `node` from PATH)"
    if argv[1].startswith("-"):
        return "a node option (%s) before main.js" % argv[1]
    main = os.path.realpath(os.path.join(s2v_path, "packages", "cli", "dist", "main.js"))
    if os.path.realpath(os.path.join(cwd, argv[1])) != main:
        return "%s is not this machine's s2v main.js (%s)" % (argv[1], main)
    if argv[2:4] != ["clip", "build"]:
        return "an option before `clip build` (%s)" % " ".join(argv[2:4])
    if _inside(os.path.realpath(cwd), os.path.realpath(s2v_path)):
        return "it runs inside the s2v checkout (%s)" % cwd
    return None


def build_env_problem(names, cleared=False):
    """The guard only: a clip build line that sets or clears environment variables (`NODE_OPTIONS=… node …`, `env X=…
    node …`, before lock.py or before its child) — the reason, else None. lock.py drops NODE_ENV itself."""
    names = sorted(set(n for n in names or () if n))
    if cleared:
        return "it runs with an emptied environment"
    if names:
        return "it sets or clears %s for the call" % ", ".join(names)
    return None


# ---------- inspect's clips ----------

def semver(text):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def s2v_too_old(ins):
    """The problem line when the s2v that inspected the script is older than 0.18.0 (or says no version)."""
    v = semver((ins or {}).get("s2v_version")) if isinstance(ins, dict) else None
    if v is None or v < MIN_S2V:
        return "AI clips need s2v %s or later (this s2v is %s)" % (
            ".".join(map(str, MIN_S2V)), (ins or {}).get("s2v_version") if isinstance(ins, dict) else None)
    return None


def entries(ins):
    """inspect's `clips` (dicts only; [] for an older s2v or a script without generated videos)."""
    c = (ins or {}).get("clips") if isinstance(ins, dict) else None
    return [x for x in c if isinstance(x, dict)] if isinstance(c, list) else []


def visible(items, output=None):
    """The entries an output shows (any output when None)."""
    out = []
    for x in items:
        outs = x.get("outputs") if isinstance(x.get("outputs"), list) else []
        if (outs if output is None else output in outs):
            out.append(x)
    return out


def by_key(items):
    """{key: [entries]} in script order; entries without a key (their from= file is missing) are left out."""
    out = {}
    for x in items:
        k = x.get("key")
        if isinstance(k, str) and KEY_RE.match(k):
            out.setdefault(k, []).append(x)
    return out


def find_key(items, key8):
    """The one key starting with key8 (8 or 16 hex), or None."""
    found = [k for k in by_key(items) if k == key8 or (len(key8) == 8 and k.startswith(key8))]
    return found[0] if len(found) == 1 else None


def round_over(x):
    """s2v's rule: the current round ends with a pick from it or when it was closed (`clip redo --cancel`)."""
    rnd = x.get("round")
    pick = x.get("pick")
    m = PICK_RE.match(pick) if isinstance(pick, str) else None
    return (m is not None and int(m.group(1)) == rnd) or (x.get("closed") is not None and x.get("closed") == rnd)


def record_counts(rec, proxy):
    """Whether a record is a decision this session counts: a person's, or the proxy's inside the proxy session."""
    if not isinstance(rec, dict) or rec.get("choice") not in ("pick", "fallback"):
        return False
    return rec.get("approved_by") == "human" or (proxy and rec.get("approved_by") == "proxy")


def key_state(xs, rec, proxy=False):
    """recorded | need-pick | need-build | failed of one key (its inspect entries `xs`, its record `rec`), the first
    that holds:
    1. recorded — a decision this session counts, and s2v shows it: picked with the recorded clip's sha256, or the
       fallback;
    2. need-pick — the current round has a candidate (a failure beside it does not matter; a closed round has none),
       or the round is over with nothing to make (a person decides: keep, redo or fallback);
    3. need-build — no candidate, and no failure or only failures a rerun may fix (RETRY_EXITS); a pending redo's new
       round before its candidates too;
    4. failed — no candidate and a failure of another exit (the same inputs and seed would likely fail again)."""
    x = xs[0]
    if record_counts(rec, proxy):
        if rec["choice"] == "pick" and x.get("state") == "picked" and x.get("clip_sha256") and \
                x.get("clip_sha256") == rec.get("clip_sha256"):
            return "recorded"
        if rec["choice"] == "fallback" and x.get("state") == "fallback":
            return "recorded"
    if x.get("candidates"):
        return "need-pick"
    failed = [f for f in x.get("failed") or [] if isinstance(f, dict)]
    if failed and any(f.get("exit") not in RETRY_EXITS for f in failed):
        return "failed"
    if round_over(x) and not failed:
        # a round closed with nothing to pick and no failure (closed by hand in a terminal): the plan's §4.2-3 says
        # need-build; Studio asks the person instead (keep the fallback or redo), which never builds unasked
        return "need-pick"
    return "need-build"


def state_problem(st, key, xs, rec, proxy, video):
    """The board check's line for a key that is not `recorded`."""
    ids = ", ".join(x.get("clip_id") or "?" for x in xs)
    where = "clip %s (%s)" % (key[:8], ids)
    if isinstance(rec, dict) and rec.get("approved_by") not in (None, "human") and not proxy:
        return "%s: picked by the proxy — the person picks it again (state.py clip-pick-preview %s %s, ask, " \
               "clip-pick)" % (where, video, key[:8])
    if st == "need-build":
        return "%s: build first (the board's clip step: state.py clip-status %s)" % (where, video)
    if st == "need-pick":
        return "%s: pick the clip first (the board's clip step: state.py clip-pick-preview %s %s, ask, clip-pick)" % (
            where, video, key[:8])
    return "%s: the clip failed — redo it or keep the fallback (state.py clip-pick-preview %s %s, ask, clip-pick)" % (
        where, video, key[:8])


OTHER_MODEL = "made with another model revision — redo or keep the fallback"


def board_problems(state, ins, output, proxy=False, vdir=None, record=None):
    """Every key the output shows must be `recorded` (the board's clip step); with `vdir`, a recorded pick also made
    with the model revision the consent record names (`record`: the video commit's comparison, model_problem)."""
    recs = state.get("clips") if isinstance(state.get("clips"), dict) else {}
    out = []
    for key, xs in by_key(visible(entries(ins), output)).items():
        rec = recs.get(key)
        st = key_state(xs, rec, proxy)
        if st != "recorded":
            out.append(state_problem(st, key, xs, rec, proxy, state.get("video")))
        elif vdir is not None and rec.get("choice") == "pick":
            why = model_problem(vdir, key, record)
            if why:
                out.append("clip %s (%s): %s (%s) — state.py clip-pick-preview %s %s, ask, clip-pick" % (
                    key[:8], ", ".join(x.get("clip_id") or "?" for x in xs), OTHER_MODEL, why, state.get("video"),
                    key[:8]))
    return out


def proxy_records(state):
    """The keys whose record is the proxy's (sorted)."""
    recs = state.get("clips") if isinstance(state.get("clips"), dict) else {}
    return sorted(k for k, r in recs.items() if isinstance(r, dict) and r.get("approved_by") != "human")


def clip_images(ins):
    """The pictures a generated video shows besides the clip: its `from=` file (the first frame) always, its
    fallback while nothing is picked — as inspect `files` entries (kind image), for the picture rules."""
    have = set(f.get("path") for f in (ins or {}).get("files") or [] if isinstance(f, dict))
    out = []
    for x in entries(ins):
        if not x.get("outputs"):
            continue
        for p, sha in ((x.get("from"), x.get("from_sha256")),
                       (x.get("fallback") if x.get("state") != "picked" else None, None)):
            if isinstance(p, str) and p and p not in have:
                have.add(p)
                out.append({"path": p, "sha256": sha, "kind": "image"})
    return out


# ---------- the generation's attributes (① binds them) and a translation's clips ----------

SPEC_FIELDS = ("clip_id", "key", "prompt_sha256", "from", "from_sha256", "fallback", "takes")


def spec_of(ins):
    """The hash of what the shown generated videos are made of (inspect's clips, by clip id): the prompt, the from=
    picture's path and bytes, the fallback, takes, and through the key the length, size, seed and an I2V bg= — None
    without generated videos. ① binds it (collect's `clips_spec`)."""
    items = sorted((dict((k, x.get(k)) for k in SPEC_FIELDS) for x in visible(entries(ins))),
                   key=lambda d: str(d.get("clip_id")))
    return hash_of(items) if items else None


def shown_keys(ins):
    """The keys of the shown generated videos in script order (None for an inspect without a clips list)."""
    if not isinstance((ins or {}).get("clips"), list):
        return None
    return [x.get("key") for x in visible(entries(ins))]


TRANSLATION_WHY = ("a translation keeps every `::video{gen=…}` line as it is — the clips are shared by every "
                   "language")


def translation_problem(ins, source_ins):
    """A translated script's generated videos must be the source language's (the same keys in the same order; only
    fallback= may differ — it is not in the key). The line, or None."""
    mine, theirs = shown_keys(ins), shown_keys(source_ins)
    if mine is None or theirs is None or mine == theirs:
        return None
    return "%s (this script: %d generated video(s), the source language's: %d, or other prompts or pictures)" % (
        TRANSLATION_WHY, len(mine), len(theirs))


def translation_problems(vdir, state, lang, ctx, providers, ins):
    """[the line] when `lang` is not the source language and its generated videos are not the source script's."""
    src = state.get("source_lang")
    if not src or lang == src:
        return []
    try:
        src_ins = inspect_of(vdir, dict(ctx, lang=lang), providers)(src)
    except Exception as e:  # noqa: BLE001 — the source language's script cannot be inspected: closed
        return ["%s (the source language's script cannot be read: %s)" % (TRANSLATION_WHY, e)]
    why = translation_problem(ins, src_ins)
    return [why] if why else []


def consent_value(cfg):
    """③'s `clip_consent` for an output that shows a generated video: the committed record's preview_h12, or "off" —
    never this machine's lock (a colleague's other s2v does not send the video back to board, D19)."""
    rec = consent_record(cfg)
    h = rec.get("preview_h12") if rec else None
    return h if isinstance(h, str) and h else "off"


def committed_consent_problem(record, vdir, picks):
    """The video commit's check (no s2v, no machine.json, D19): with a picked clip, the committed consent record is
    there and whole (its hash is its own fields' with Studio's conditions now), names a license Studio knows, and
    every picked clip was made with the model revision it names. The line, or None (nothing picked: no check)."""
    if not picks:
        return None
    if not CONSENT_COMMAND:
        return "AI video consent is off: %s" % OFF_WHY
    if not isinstance(record, dict):
        return "AI video consent is off — /std config"
    if record.get("preview_h12") != consent_h12(record):
        return "the AI video consent is for another version of Studio's conditions (%s) — /std config consents " \
               "again" % record.get("terms")
    if record.get("license_sha256") not in LICENSE_TERMS:
        return "this Studio does not know the consented license (sha %s) — update Studio" % (
            str(record.get("license_sha256"))[:12])
    for key in sorted(picks):
        why = model_problem(vdir, key, record)
        if why:
            return "clip %s was %s — /std board" % (key[:8], why)
    return None


def model_problem(vdir, key, record):
    """A picked clip made with another model revision than the consent record names (clips.json picked_from.model;
    unknown is refused, D14): "made with <rev12>, the consent names <rev12>", else None. The video commit, board's
    check and clip-status compare with this one function."""
    want = record.get("model_revision") if isinstance(record, dict) else None
    made = picked_model(vdir, key)
    if made is not None and made == want:
        return None
    return "made with %s, the consent names %s" % (made[:12] if made else "an unknown model revision",
                                                   str(want)[:12])


# ---------- the model revision a clip was made with (D14: unknown is refused) ----------

def _json_file(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def picked_model(vdir, key):
    """clips/clips.json `clips[key].picked_from.model` (s2v copies the candidate record's lock revision), or None."""
    data = _json_file(os.path.join(vdir, "clips", "clips.json"))
    c = data.get("clips") if data else None
    e = c.get(key) if isinstance(c, dict) else None
    pf = e.get("picked_from") if isinstance(e, dict) else None
    m = pf.get("model") if isinstance(pf, dict) else None
    return m if isinstance(m, str) and m else None


def candidate_model(vdir, key, name):
    """The `model` of a candidate's record clips/.work/<key>-<rN-n>.json, or None."""
    if not (isinstance(key, str) and KEY_RE.match(key) and isinstance(name, str) and PICK_RE.match(name)):
        return None
    data = _json_file(os.path.join(vdir, "clips", ".work", "%s-%s.json" % (key, name)))
    m = data.get("model") if data else None
    return m if isinstance(m, str) and m else None


# ---------- AI credits (stdo/credits.py's ai_generated entries) ----------

class ViewUnknown(Exception):
    """What every language shows cannot be told (an s2v older than 0.18.0, or an inspect without clips)."""


def active_langs(state):
    """The languages whose videos show clips: every one not aborted (a done language's video still shows its clips).
    One helper for credit-prune, board and the video commit."""
    return sorted(l for l, L in (state.get("langs") or {}).items()
                  if isinstance(L, dict) and L.get("status") != "aborted")


def inspect_of(vdir, ctx, providers):
    """A function lang → that language's inspect (its script beside the given language's)."""
    def of(lang):
        if lang == ctx.get("lang"):
            return providers.inspect(ctx)
        return providers.inspect(dict(ctx, lang=lang, script=os.path.join(vdir, "script.%s.md" % lang)))
    return of


def view(state, ins_of):
    """(picked, present): the keys some current output of some active language shows picked now, and the keys any
    output of any active language shows at all — the union over the languages (review M3), so one language never
    undoes another's. Raises ViewUnknown when a language's inspect cannot tell (no clips array, s2v < 0.18.0)."""
    from .state import schema
    picked, present = set(), set()
    for lang in active_langs(state):
        ins = ins_of(lang)
        old = s2v_too_old(ins)
        if old or not isinstance((ins or {}).get("clips"), list):
            raise ViewUnknown("[%s] %s" % (lang, old or "s2v's inspect lists no clips"))
        for o in schema.current_outputs(state, lang):
            for k, xs in by_key(visible(entries(ins), o)).items():
                present.add(k)
                if xs[0].get("state") == "picked":
                    picked.add(k)
    return picked, present


def prune_targets(cred, picked):
    """The CREDITS paths of generated-clip entries whose clip no language shows picked now (`picked` from view):
    the key left the script, or s2v shows the fallback for it (a kept fallback, an unpick). A clip still picked stays
    (a redo's pending round shows the earlier clip), and so does one whose bytes changed (board asks for its credit
    again)."""
    from . import credits
    return sorted(p for p, e in (cred or {}).items() if credits.ai_key(p) and isinstance(e, dict) and
                  isinstance(e.get("ai_generated"), dict) and credits.ai_key(p) not in picked)


def stale_records(state, present):
    """The keys of state.clips no output of any active language shows any more (a prompt edit changed the key): their
    records are history and go with credit-prune (review M2)."""
    recs = state.get("clips") if isinstance(state.get("clips"), dict) else {}
    return sorted(k for k in recs if k not in present)


def credit_problems(vdir, state, lang, ins, output, consent, proxy=False, ins_of=None):
    """0.2.9 board: every clip the output shows picked by a person has an approved CREDITS entry of its bytes; no
    `ai_generated` object outside a generated clip's path; no entry of a clip no longer shown (credit-prune)."""
    from . import credits
    from .state.hashes import file_sha
    cred, why = credits.read(os.path.join(vdir, credits.FILE))
    if why:
        return []  # picture_problems reports it
    cred = cred or {}
    approved = state.get("credits") if isinstance(state.get("credits"), dict) else {}
    recs = state.get("clips") if isinstance(state.get("clips"), dict) else {}
    out = []
    for key, xs in by_key(visible(entries(ins), output)).items():
        rec = recs.get(key)
        if xs[0].get("state") != "picked" or not isinstance(rec, dict) or rec.get("choice") != "pick":
            continue
        p = "clips/%s.mp4" % key
        e = cred.get(p)
        if e is None:
            out.append("%s has no CREDITS entry (state.py credit-preview %s %s, ask, credit)" % (
                p, state.get("video"), p))
            continue
        a = approved.get(p)
        if not isinstance(a, dict) or a.get("hash") != credits.entry_hash(e):
            out.append("%s: its CREDITS entry is not the one the person approved — credit-preview, ask, credit" % p)
        elif a.get("approved_by") != "human" and not proxy:
            out.append("%s: its credit was approved in the proxy mode — the person runs `state.py credit` for it "
                       "again" % p)
        if e.get("sha256") != file_sha(os.path.join(vdir, p)):
            out.append("%s: the file is not the one its CREDITS entry was approved for" % p)
        u = credits.unsupported(e, consent)
        if u:
            out.append("%s: %s" % (p, u))
    for p, e in sorted(cred.items()):
        if isinstance(e, dict) and isinstance(e.get("ai_generated"), dict) and not credits.ai_key(p):
            out.append("%s: an ai_generated entry is a generated clip only (clips/<key>.mp4)" % p)
    try:
        picked, present = view(state, ins_of or (lambda l: ins))
    except ViewUnknown as e:
        out.append("cannot tell which clips the languages show: %s" % e)
        return out
    gone = prune_targets(cred, picked)
    old = stale_records(state, present)
    if gone or old:
        out.append("%s — run state.py credit-prune %s" % ("; ".join(
            x for x in ("CREDITS entries of clips no longer shown: %s" % ", ".join(gone) if gone else "",
                        "records of clips no longer in the script: %s" % ", ".join(k[:8] for k in old)
                        if old else "") if x), state.get("video")))
    return out
