"""The local model's tasks — 1.3.0 L2 (v130/l1-local-llm-design.md §1, §2.1, §2.4).

Pure, no network and no write: the task table, the input of each task (made from what the feed already read and
redacted), the deterministic parts that come first (an Issue's head line, a red run's kind by data/llm/
run-failure-rules.json), the checks of a model answer (closed values, a quoted line that is really in the input,
numbers and `#N` the input has, no outcome words, length) and the cache key. A model answer that fails a check is
never shown: the caller takes the fallback (the head line alone, the rule's kind, no hint).

What a task's answer is used for is a display and a clue only (the dashboard, `metrics`, `evolve signals`): never a
judgement, a route, a GitHub write or a role's instruction (§1.1).
"""

import calendar
import fcntl
import hashlib
import json
import os
import re
import time

from . import defaults, fsafe, localprovider, paths as pathsmod

ENGINE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ENGINE_ROOT, "data", "llm")
SCHEMAS = os.path.join(ENGINE_ROOT, "schemas")

TASKS = {
    # S1: how an Issue went (a finished or stopped one), for the dashboard's Issue page and the board card
    "issue-story": {"built": True, "default": True, "prompt": "issue-story.md", "schema": "llm-issue-story",
                    "num_predict": 400, "input_max": 12000, "out_max": 240},
    # C1: the kind of a red run the rules leave `unknown`
    "run-failure-kind": {"built": True, "default": True, "prompt": "run-failure-kind.md",
                         "schema": "llm-run-failure-kind", "num_predict": 120, "input_max": 6144},
    # C2: a class hint for a stop `metrics` leaves unclassified (the table is a person's to change)
    "stop-class-hint": {"built": True, "default": False, "prompt": "stop-class-hint.md",
                        "schema": "llm-stop-class-hint", "num_predict": 120, "input_max": 4000},
    # C3: the kind of a person's review item on an engine PR (`evolve signals` — a clue, evolve's Claude decides)
    "review-item-kind": {"built": True, "default": False, "prompt": "review-item-kind.md",
                         "schema": "llm-review-item-kind", "num_predict": 120, "input_max": 2000},
    # S2: how a sprint went (its members' stories, where there are)
    "sprint-story": {"built": True, "default": False, "prompt": "sprint-story.md", "schema": "llm-sprint-story",
                     "num_predict": 600, "input_max": 12000, "out_max": 360},
    # K: K1's knowledge items (one line, search words) — after K1 (v130/k1-knowledge-design.md)
    "knowledge-hook": {"built": False, "default": False, "prompt": None, "schema": None, "num_predict": 120,
                       "input_max": 4000},
}
"""task → {built (this version has it), default (on in the machine settings' `tasks` when they name none), prompt
(data/llm/<file>), schema (schemas/<name>.schema.json), num_predict, input_max (characters of the input), out_max}."""

STORY_MIN_HANGUL = 0.3
"""A story's Hangul share of its letters (Hangul + Latin) — step ids are Latin, the sentence is Korean."""
OUTCOME_WORDS = ("머지", "병합", "merged", "merge", "완료", "승인됨", "승인되", "닫힘", "닫혔", "closed", "실패로 끝",
                 "배포", "released", "성공적으로")
"""Words of an ending or a state a story may not say (12-08: an in-review Issue's story said "PR #2145로 머지 완료됐다").
The head line says how it stands, from the records."""
LOG_TAIL_BYTES = 6144
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07|\x1b[@-Z\\-_]")
_NUM = re.compile(r"(?<![#0-9A-Za-z_.])([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]+))?(?![0-9A-Za-z_])")
"""A number: not a `#N`, not inside a Latin word or a version; a Korean particle may follow it (`3번`)."""
_REF = re.compile(r"#(\d+)")


# --- the task files ----------------------------------------------------------------------------------------------------

def _read(path):
    return fsafe.read_bytes(path)


def prompt_text(task):
    return _read(os.path.join(DATA, TASKS[task]["prompt"])).decode("utf-8")


def task_schema(task):
    return json.loads(_read(os.path.join(SCHEMAS, TASKS[task]["schema"] + ".schema.json")).decode("utf-8"))


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def prompt_sha(task):
    return sha(_read(os.path.join(DATA, TASKS[task]["prompt"])))


def schema_sha(task):
    return sha(_read(os.path.join(SCHEMAS, TASKS[task]["schema"] + ".schema.json")))


def options(task, num_ctx):
    """The model options of a task call — part of its cache key."""
    return {"temperature": 0, "seed": defaults.LOCAL_LLM_SEED, "num_ctx": num_ctx,
            "num_predict": TASKS[task]["num_predict"]}


def cache_key(task, input_text, model_digest, opts):
    """sha256 of (task, input, prompt sha, schema sha, model digest, options): a change of any one is a new key (the
    old entry is stale, never shown)."""
    return sha(json.dumps([task, input_text, prompt_sha(task), schema_sha(task), model_digest or "", opts],
                          sort_keys=True, ensure_ascii=False))


def cut(text, n):
    return text if len(text) <= n else text[: n - 1] + "…"


# --- S1 issue-story: the input and the head line ------------------------------------------------------------------------

STEP_NOTE_MAX = 300


def issue_input(src):
    """The input of issue-story: `src` = {issue, title, template, steps [{id, status, attempts, on_fail_count,
    verdict, note}], leader_calls [{situation, answer, reason}], followups [{key, kind, disposition, number}]} (texts
    already redacted). Outcome facts (column, PR, cost) are left out — the head line has them, the story may not."""
    lines = [f"Issue #{src['issue']}: {src.get('title') or ''}".rstrip()]
    if src.get("template"):
        lines.append(f"template: {src['template']}")
    lines.append("steps:")
    for s in src.get("steps") or ():
        bits = [s["status"], f"attempts {s.get('attempts') or 0}"]
        if s.get("on_fail_count"):
            bits.append(f"sent back {s['on_fail_count']}")
        if s.get("verdict"):
            bits.append(f"verdict {s['verdict']}")
        note = (s.get("note") or "").replace("\n", " ").strip()
        lines.append(f"- {s['id']}: {', '.join(bits)}" + (f" — {cut(note, STEP_NOTE_MAX)}" if note else ""))
    calls = src.get("leader_calls") or ()
    if calls:
        lines.append("leader decisions:")
        for c in calls:
            lines.append(f"- {c.get('situation') or '?'}: {c.get('answer') or 'no answer'}"
                         + (f" ({c['reason']})" if c.get("reason") else ""))
    fol = src.get("followups") or ()
    if fol:
        lines.append("follow-ups:")
        for f in fol:
            lines.append(f"- {f.get('kind') or '?'} {f.get('disposition') or ''}".rstrip()
                         + (f" #{f['number']}" if f.get("number") else ""))
    return cut("\n".join(lines), TASKS["issue-story"]["input_max"])


def _epoch(ts):
    try:
        return calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return None


def duration(a, b):
    """`3h 05m` / `12m` between two record times, '' when unknown."""
    x, y = _epoch(a), _epoch(b)
    if x is None or y is None or y < x:
        return ""
    m = int(y - x) // 60
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def issue_head(d):
    """The deterministic head line of an Issue (feed `issue.head`, always — no model): `#N · column · PR #n · $cost ·
    duration · 되돌아감 n회` from a feed IssueDetail `d`."""
    cost = d.get("cost") or {}
    total = cost.get("total") or 0.0
    back = sum(s.get("on_fail_count") or 0 for s in d.get("steps") or ())
    parts = [f"#{d['issue']}", d.get("column") or "?", f"PR #{d['pr']['number']}" if d.get("pr") else "PR 없음",
             f"${total:,.2f}" + (" (진행 중)" if cost.get("partial") else "")]
    took = duration(d.get("created_at"), d.get("updated_at"))
    if took:
        parts.append(took)
    parts.append(f"되돌아감 {back}회")
    return " · ".join(parts)


# --- S2 sprint-story -----------------------------------------------------------------------------------------------------

def sprint_head(d):
    """The deterministic head line of a sprint (feed `sprint.head`, always): `sprint #T · state · members n · 끝남 a ·
    멈춤 b · 막힘 c · $cost` from a feed Sprint `d`."""
    ms = d.get("members") or ()
    done = sum(1 for m in ms if m.get("outcome") in ("done", "closed"))
    blocked = sum(1 for m in ms if m.get("outcome") == "blocked")
    stopped = sum(1 for m in ms if m.get("outcome") not in (None, "done", "closed", "blocked"))
    cost = sum(m.get("cost_usd") or 0.0 for m in ms)
    state = (d.get("sprint") or {}).get("state") or "?"
    return " · ".join([f"sprint #{d['tracker']}", state + (" (감독 실행 중)" if d.get("running") else ""),
                       f"멤버 {len(ms)}", f"끝남 {done}", f"멈춤 {stopped}", f"막힘 {blocked}", f"${cost:,.2f}"])


def sprint_input(d, stories):
    """The input of sprint-story: the sprint's members (kind, outcome, why it stopped or was blocked) and the checked
    issue-story of each member that has one (`stories` {issue: text}). The sprint's state, PRs and cost are left out
    — the head line has them."""
    lines = [f"Sprint #{d['tracker']}", "members:"]
    for m in d.get("members") or ():
        bits = [m.get("kind") or "?", m.get("outcome") or "not finished"]
        if m.get("stop_reason"):
            bits.append(f"stop {m['stop_reason']}")
        if m.get("block"):
            bits.append(f"blocked {m['block']}" + (f" by #{m['cause']}" if m.get("cause") else ""))
        lines.append(f"- #{m['issue']}: {', '.join(bits)}")
        if stories.get(m["issue"]):
            lines.append(f"  story: {stories[m['issue']]}")
    return cut("\n".join(lines), TASKS["sprint-story"]["input_max"])


# --- C1 run-failure-kind: the rules, the input ----------------------------------------------------------------------------

_rules = None


def failure_rules():
    global _rules
    if _rules is None:
        _rules = json.loads(_read(os.path.join(DATA, "run-failure-rules.json")).decode("utf-8"))
        for r in _rules["rules"]:
            r["_rx"] = [re.compile(x, re.I | re.M) for x in r.get("log_any") or ()]
    return _rules


def failure_target(outcome):
    """True for an attempt outcome whose detail is one C1 classifies (run-nonzero, required-check-fail)."""
    return isinstance(outcome, dict) and outcome.get("detail") in failure_rules()["targets"]


def clean_log(data, n=LOG_TAIL_BYTES):
    """The last `n` bytes of a run log as text: ANSI escapes and carriage-return redraws removed, a cut first line
    dropped, at most `n` characters."""
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
    text = _ANSI.sub("", text).replace("\r\n", "\n")
    text = "\n".join(l.rsplit("\r", 1)[-1] for l in text.split("\n"))
    if len(text) > n:
        text = text[-n:]
        text = text.split("\n", 1)[1] if "\n" in text else text
    return text.strip("\n")


def failure_rule(step, name, run, log_text):
    """The rule kind of a red run attempt (`run` = facts.run): the first rule of data/llm/run-failure-rules.json
    whose conditions all hold, else `unknown`."""
    run = run if isinstance(run, dict) else {}
    names = {x for x in (step, name) if isinstance(x, str)}
    for r in failure_rules()["rules"]:
        if "timed_out" in r and run.get("timed_out") is not r["timed_out"]:
            continue
        if "exit_codes" in r and run.get("exit_code") not in r["exit_codes"]:
            continue
        if "names" in r and not names & set(r["names"]):
            continue
        if r["_rx"] and not any(rx.search(log_text or "") for rx in r["_rx"]):
            continue
        return r["kind"]
    return "unknown"


def failure_input(step, name, log_text):
    """The input of run-failure-kind: the step, the command and the cleaned log tail (already redacted)."""
    return f"step: {step}\ncommand: {name or '?'}\nlog (last lines):\n{log_text}"


def log_of(input_text):
    """The log part of a run-failure-kind input (what evidence_line must be a line of)."""
    return input_text.split("log (last lines):\n", 1)[1] if "log (last lines):\n" in input_text else ""


# --- the checks of an answer --------------------------------------------------------------------------------------------

def _numbers(text):
    """[(value, decimals, token)] of the numbers of a text (not a `#N`, not inside a word)."""
    out = []
    for m in _NUM.finditer(text):
        whole = m.group(1).replace(",", "")
        dec = m.group(2) or ""
        out.append((float(whole + ("." + dec if dec else "")), len(dec), m.group(0)))
    return out


def grounded_number(value, decimals, token, source_nums):
    """A number of an answer is in the input: the same token, or an input number rounded to its decimals (≤ 2)."""
    for v, _, t in source_nums:
        if t == token or v == value:
            return True
        if decimals <= 2 and round(v, decimals) == value:
            return True
    return False


def hangul_share(text):
    h = sum(1 for c in text if "가" <= c <= "힣")
    lat = sum(1 for c in text if c.isascii() and c.isalpha())
    return h / (h + lat) if h + lat else 0.0


def check_story(story, source, max_len):
    """The problems of a story (empty = it passes): empty, too-long, outcome-word, ungrounded-number, ungrounded-ref,
    not-korean."""
    if not isinstance(story, str) or not story.strip():
        return ["empty"]
    out = []
    if len(story) > max_len:
        out.append("too-long")
    low = story.lower()
    if any(w.lower() in low for w in OUTCOME_WORDS):
        out.append("outcome-word")
    src_nums = _numbers(source)
    if any(not grounded_number(v, d, t, src_nums) for v, d, t in _numbers(story)):
        out.append("ungrounded-number")
    refs = set(_REF.findall(source))
    if any(r not in refs for r in _REF.findall(story)):
        out.append("ungrounded-ref")
    if hangul_share(story) < STORY_MIN_HANGUL:
        out.append("not-korean")
    return out


def check_closed(value, allowed):
    return [] if value in allowed else ["not-closed"]


def check_line(line, text):
    """evidence_line is one line of `text`, character for character (surrounding spaces aside)."""
    if not isinstance(line, str) or not line.strip():
        return ["no-evidence"]
    return [] if line.strip() in {l.strip() for l in text.split("\n")} else ["evidence-not-in-input"]


def check_quote(quote, text, min_len=4):
    """A quote is a part of `text` as it is."""
    if not isinstance(quote, str) or len(quote.strip()) < min_len:
        return ["no-quote"]
    return [] if quote.strip() in text else ["quote-not-in-input"]


# --- C2 stop-class-hint ----------------------------------------------------------------------------------------------

NOTE_MAX = 2000
NOT_A_HINT = ("unclassified",)
"""Classes a hint may not name (a hint says which class it could be)."""


def mask_paths(text, pairs):
    """`text` with each (absolute path, word) written as the word, the longest path first (both its forms)."""
    forms = []
    for path, word in pairs:
        if isinstance(path, str) and os.path.isabs(path) and os.path.normpath(path) != "/":
            forms += [(f, word) for f in {os.path.normpath(path), os.path.realpath(path)}]
    for f, word in sorted(forms, key=lambda x: -len(x[0])):
        text = re.sub(re.escape(f) + r"(?=/|\Z|[^A-Za-z0-9_.\-])", word, text)
    return text


def stop_hint_input(code, to, step, note, classes):
    """The input of stop-class-hint: the stop line's code, to, step and note (already redacted, cut to 2000) and the
    classes of data/measure/stop-classes.json a hint may name ({class: label})."""
    lines = [f"code: {code}", f"to: {to}", f"step: {step or '-'}", "note:", cut((note or "").strip(), NOTE_MAX),
             "classes:"]
    lines += [f"- {c}: {label}" for c, label in classes.items() if c not in NOT_A_HINT]
    return cut("\n".join(lines), TASKS["stop-class-hint"]["input_max"])


def _between(text, start, end):
    if start not in text:
        return ""
    rest = text.split(start, 1)[1]
    return rest.split(end, 1)[0] if end in rest else rest


def hint_classes(input_text):
    """The classes a stop-class-hint input offers."""
    return [l[2:].split(":", 1)[0] for l in input_text.split("\nclasses:\n", 1)[-1].split("\n") if l.startswith("- ")]


# --- C3 review-item-kind ---------------------------------------------------------------------------------------------

BODY_MAX = 1000


def review_kinds():
    """The closed kinds of review-item-kind — its schema's enum (data, not engine code: some are step names)."""
    return task_schema("review-item-kind")["properties"]["kind"]["enum"]


def review_item_input(path, body):
    """The input of review-item-kind: the file the item is on (or none) and its body (redacted, cut to 1000)."""
    return cut(f"path: {path or '-'}\nbody:\n" + cut((body or "").strip(), BODY_MAX),
               TASKS["review-item-kind"]["input_max"])


def check(task, output, input_text):
    """The problems of one task answer (empty = shown); the schema itself was checked by localllm."""
    if task == "review-item-kind":
        return (check_closed(output.get("kind"), review_kinds())
                + check_quote(output.get("quote"), input_text.split("\nbody:\n", 1)[-1], min_len=2))
    if task == "stop-class-hint":
        return (check_closed(output.get("class"), hint_classes(input_text))
                + check_quote(output.get("quote"), _between(input_text, "\nnote:\n", "\nclasses:\n")))
    if task in ("issue-story", "sprint-story"):
        return check_story(output.get("story"), input_text, TASKS[task]["out_max"])
    if task == "run-failure-kind":
        return (check_closed(output.get("kind"), failure_rules()["kinds"])
                + check_line(output.get("evidence_line"), log_of(input_text)))
    raise KeyError(f"no check for task {task!r}")


# --- the cache (read only here — llmwork writes it) --------------------------------------------------------------------

LLM_DIR = "llm"
CACHE_DIR = "cache"


def llm_dir(home):
    return os.path.join(home, LLM_DIR)


def cache_path(home, task, repo, key):
    """<home>/llm/cache/<task>/<owner>/<repo>/<key>.json"""
    if task not in TASKS or not re.fullmatch(r"[0-9a-f]{64}", key or ""):
        raise ValueError(f"bad cache entry name {task!r} {key!r}")
    owner, name = pathsmod.split_repo(repo)
    return os.path.join(llm_dir(home), CACHE_DIR, task, owner, name, key + ".json")


def read_cache(home, task, repo, key):
    """The cache entry of a key, or None (absent, unreadable, not this key's)."""
    try:
        obj = json.loads(fsafe.read_bytes(cache_path(home, task, repo, key), root=home, max_bytes=1 << 20))
    except (FileNotFoundError, fsafe.UnsafePath, OSError, ValueError, UnicodeDecodeError):
        return None
    return obj if isinstance(obj, dict) and obj.get("key") == key and obj.get("task") == task else None


# --- the machine settings <home>/llm.json (read here — `llm setup` writes them) -----------------------------------------

CONFIG_FILE = "llm.json"
MODES = ("idle", "between")
SINCE_DAYS = 14
"""issue-story / run-failure-kind: the Issues finished or stopped in the last SINCE_DAYS days (§2.4)."""
FAILURE_RETRY_S = 24 * 3600
"""A failed key is tried again once, this long after its failure (R7)."""
CACHE_KEEP_DAYS = 30


def config_path(home):
    return os.path.join(home, CONFIG_FILE)


def default_config():
    return {"format": 1, "enabled": False, "base_url": defaults.LOCAL_LLM_BASE_URL, "model": defaults.LOCAL_LLM_MODEL,
            "model_digest": None, "ollama_version": None, "num_ctx": defaults.LOCAL_LLM_NUM_CTX,
            "call_timeout_s": defaults.LOCAL_LLM_CALL_TIMEOUT_S, "batch_max_s": defaults.LOCAL_LLM_BATCH_MAX_S,
            "batch_max_calls": defaults.LOCAL_LLM_BATCH_MAX_CALLS, "mode": "idle", "since_days": SINCE_DAYS,
            "tasks": {t: s["default"] for t, s in TASKS.items() if s["built"]}, "set_at": None}


def check_config(cfg):
    """ValueError for settings the engine will not run with: num_ctx above the cap (R4), a mode it does not know,
    a non-positive limit (the address is checked by localllm)."""
    if not isinstance(cfg.get("num_ctx"), int) or not 1024 <= cfg["num_ctx"] <= defaults.LOCAL_LLM_NUM_CTX_MAX:
        raise ValueError(f"num_ctx must be 1024..{defaults.LOCAL_LLM_NUM_CTX_MAX}: {cfg.get('num_ctx')!r}")
    if cfg.get("mode") not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}: {cfg.get('mode')!r}")
    for k in ("call_timeout_s", "batch_max_s", "batch_max_calls", "since_days"):
        v = cfg.get(k)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
            raise ValueError(f"{k} must be above 0: {v!r}")
    if not isinstance(cfg.get("tasks"), dict):
        raise ValueError("tasks must be an object {task: true|false}")
    return cfg


def read_config(home):
    """(settings, problem): <home>/llm.json over the defaults — (None, None) when there is no file (the machine has
    not turned the local model on), (None, why) when it cannot be used."""
    try:
        raw = fsafe.read_bytes(config_path(home), root=home, max_bytes=1 << 16)
    except FileNotFoundError:
        return None, None
    except (fsafe.UnsafePath, OSError) as e:
        return None, f"unreadable {CONFIG_FILE} ({type(e).__name__})"
    try:
        got = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, f"{CONFIG_FILE} is not JSON"
    if not isinstance(got, dict):
        return None, f"{CONFIG_FILE} is not a JSON object"
    cfg = default_config()
    cfg.update({k: v for k, v in got.items() if k in cfg})
    if isinstance(got.get("review"), dict):     # 1.5.6 L2 A3: kept as written — localprovider.review_of checks it
        cfg["review"] = got["review"]
    cfg["tasks"] = dict(default_config()["tasks"], **(got.get("tasks") if isinstance(got.get("tasks"), dict) else {}))
    try:
        check_config(cfg)
    except ValueError as e:
        return None, f"{CONFIG_FILE}: {e}"
    return cfg, None


def review_settings(home, environ):
    """1.5.6 L2 A3/A4: (review, why-not) — llm.json's `review` block when this machine may run a local review session
    (`llm setup --review`'s smoke, the replay variant provider:local and, 1.5.11 R2, an engine run's local seat —
    localseat.plan): GLD_LLM not off, the block there and
    valid, enabled — else (None, the reason). Reads the file only."""
    if localprovider.env_off(environ):
        return None, f"{localprovider.ENV_SWITCH}=off"
    raw, problem = read_config(home)
    if problem:
        return None, problem
    if raw is None:
        return None, f"no {CONFIG_FILE} in the engine home (engine.py llm setup --review)"
    r, why = localprovider.review_of(raw)
    if r is None:
        return None, why or f"{CONFIG_FILE} has no review block (engine.py llm setup --review)"
    if not r["enabled"]:
        return None, f"{CONFIG_FILE} review.enabled is false"
    return r, None


env_off = localprovider.env_off
"""GLD_LLM=off in the environment (localprovider.env_off — the same variable, one reading)."""


def machine_settings(home, environ):
    """(settings, why-not): the settings when this machine uses the local model — llm.json there, enabled, and not
    GLD_LLM=off — else (None, the reason). The feed shows an answer only then (turned off: the pages as before)."""
    if env_off(environ):
        return None, f"{defaults.LOCAL_LLM_ENV}=off"
    cfg, problem = read_config(home)
    if problem:
        return None, problem
    if cfg is None:
        return None, f"no {CONFIG_FILE} in the engine home (engine.py llm setup)"
    if not cfg.get("enabled"):
        return None, f"{CONFIG_FILE} has enabled false"
    return cfg, None


CALLS_FILE = "calls.jsonl"
CALLS_TAIL = 1 << 20


def read_calls(home, since_epoch):
    """The lines of <home>/llm/calls.jsonl at or after `since_epoch` (its last MB; broken lines left out)."""
    path = os.path.join(llm_dir(home), CALLS_FILE)
    try:
        data = fsafe.read_bytes(path, root=home)
    except (FileNotFoundError, fsafe.UnsafePath, OSError):
        return []
    data = data[-CALLS_TAIL:]
    out = []
    for raw in data.split(b"\n"):
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        at = _epoch(obj.get("at")) if isinstance(obj, dict) else None
        if at is not None and at >= since_epoch:
            out.append(obj)
    return out


def task_on(cfg, task):
    """A task runs on this machine: built, and on in the settings' `tasks`."""
    return bool(TASKS.get(task, {}).get("built")) and bool((cfg or {}).get("tasks", {}).get(task))


def entry_view(entry):
    """What a display shows of a cache entry: {text-or-output, status, model, at} — None for no entry."""
    if not entry:
        return None
    return {"status": entry.get("status"), "code": entry.get("code"), "output": entry.get("output")
            if entry.get("status") == "ok" else None, "model": entry.get("model"), "at": entry.get("at")}


# --- the worker (llmwork runs it; a dashboard watcher only looks whether it runs) ----------------------------------------

WORKER_PID = "worker.pid"
"""<home>/llm/worker.pid: held (flock) by the one `llm worker` of an engine home for as long as it lives."""
WORKER_INTERVAL_S = 120
WORKER_IDLE_EXIT_MIN = 30
WORKER_LOG, WORKER_RC = "worker.log", "worker.rc"


def worker_start(home, interval=WORKER_INTERVAL_S, idle_exit=WORKER_IDLE_EXIT_MIN):
    """(engine.py arguments, log file, rc file, cwd) of a detached `llm worker` of this engine home — llmwork's
    `--detach` and a dashboard watcher start it the same way (lifecycle.spawn_detached)."""
    d = llm_dir(home)
    return (["llm", "worker", "--interval", f"{interval:g}", "--idle-exit", f"{idle_exit:g}", "--home", home],
            os.path.join(d, WORKER_LOG), os.path.join(d, WORKER_RC), d)


def worker_pid_path(home):
    return os.path.join(llm_dir(home), WORKER_PID)


def lock_holder(path):
    """{pid, at, …} written in a lock file that a live process holds (flock), else None — a shared non-blocking try,
    released at once; nothing is written."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            try:
                return json.loads(os.pread(fd, 4096, 0).decode() or "{}") or {"pid": None}
            except ValueError:
                return {"pid": None}
        fcntl.flock(fd, fcntl.LOCK_UN)
        return None
    finally:
        os.close(fd)
