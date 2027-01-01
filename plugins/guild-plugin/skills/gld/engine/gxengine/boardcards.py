"""The sprint board's cards, moved by the engine — 1.5.7 B (the user's decision of 12-24: the sprint run and the flow
both move the cards of the GitHub Projects board `/gld sprint board --setup` made; features.board-cards, on by default —
nothing happens in a repository whose .claude/guild/harness.json has no `sprint.board`).

The board is a view (03-sprint-board.md D1): the labels and the tracking Issue stay the truth, nothing here is read
back to decide anything, and a card write that fails never stops a run — it is written down in the ledger and tried
again at the next chance (the next member or item, the next boundary, the next run) up to BOARD_WRITE_TRIES, then
given up and counted. Written: the column field (`column_field`) and, when `owned` has it, the `Needs human` field
(`fields.needs_human`) — nothing else (Order, Depends on and Sprint stay `sprint plan`'s; Status and every other field
stay the person's). A card the board does not have is added (item-add, as board_write.py does: it answers the card
the project has, so never a second one). Never: an item-list read, a card value read, an archive, a delete, a field
created.

The columns the engine knows (03-sprint-board.md §4.4 / §5.2 P1–P6, as the supervisor sees the moments):

  a member / item starts (dev, resume, rerun)              in_progress   Needs human cleared
  it stopped for a person                                   blocked       needs-human
  it failed / was refused after it started                  blocked       failed:<code> / refused:<code>
  it could not start for a person's reason (HUMAN_BLOCKS)   blocked       <block>
  done with its pull request                                in_review     cleared
  done, its pull request not known                          in_review     pr-unknown
  closed (completed)                                        done          cleared
  its pull request merged (sweep — In review cards)         done          cleared

A dependency wait (1.5.7 P5: a stop `prerequisite-wait` too — codes.WAITING_STOPS; 1.5.13 D: an epic member that
ended `epic-waiting` too), the quota, another engine on the
Issue, an unresolved base: no write — the card stays where it is (§4.4: Blocked holds only what never moves without a
person). 1.5.10 M: a member that ended needs_leader too (the leader is called again) — its card stays In progress,
where its start put it, as a prerequisite-wait's does.

The ledger: <the supervisor's records folder>/board.json (schemas/board-cards) — written whole after a change.
"""

import json
import os

from . import codes, defaults, features as featuresmod, fsafe, github, store

SWITCH = "board-cards"
LEDGER_NAME = "board.json"
SCHEMA = "board-cards"
COLUMNS = ("in_progress", "blocked", "in_review", "done")
"""The column tokens the engine writes (config.sprint.board.columns: token → the board's display name)."""
IN_PROGRESS, BLOCKED, IN_REVIEW, DONE = COLUMNS
O, B = codes.MemberOutcome, codes.MemberBlock
HUMAN_BLOCKS = (B.ATTENDED_RUN.value, B.REMOTE_BRANCH_EXISTS.value, B.UNSUPPORTED_EPIC.value)
"""Blocks that never clear without a person (§4.1 Blocked); every other block is a wait the run clears itself."""
STOP_CODES = frozenset({"rate-limited", "forbidden", "unauthorized"})
"""A write failing with one of these ends this chance (the next ones would fail the same way)."""
HARNESS_MAX = 1024 * 1024


class Unreadable(Exception):
    """The ledger is there and does not read — no card is written in this run (never overwritten)."""


# --- the board settings (harness.json sprint.board, written by `/gld sprint board --setup`) --------------------------

def board_config(checkout):
    """(board, problem) of the checkout's .claude/guild/harness.json: board None and problem None when no board is set
    up (no file, `sprint.board` null or absent); board None and a problem when it is set and cannot be used. board =
    {owner, number, field, columns: {token: name} of COLUMNS, reason: the Needs human field or None}."""
    path = os.path.join(checkout, defaults.HARNESS_SETTINGS)
    try:
        raw = json.loads(fsafe.read_bytes(path, root=checkout, max_bytes=HARNESS_MAX).decode("utf-8"))
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError, fsafe.UnsafePath) as e:
        return None, f"{defaults.HARNESS_SETTINGS} does not read ({type(e).__name__})"
    sprint = raw.get("sprint") if isinstance(raw, dict) else None
    b = sprint.get("board") if isinstance(sprint, dict) else None
    if b is None:
        return None, None
    if not isinstance(b, dict):
        return None, "sprint.board is not an object"
    owner, number, field = b.get("owner"), b.get("number"), b.get("column_field")
    if not isinstance(owner, str) or not owner:
        return None, "sprint.board.owner is missing"
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        return None, "sprint.board.number is missing"
    if not isinstance(field, str) or not field:
        return None, "sprint.board.column_field is missing"
    cols = b.get("columns") if isinstance(b.get("columns"), dict) else {}
    missing = [t for t in COLUMNS if not isinstance(cols.get(t), str) or not cols[t]]
    if missing:
        return None, "sprint.board.columns has no " + ", ".join(missing)
    owned = b.get("owned")
    if owned is not None and (not isinstance(owned, list) or field not in owned):
        return None, f"sprint.board.owned does not name the column field `{field}`"
    reason = (b.get("fields") or {}).get("needs_human") if isinstance(b.get("fields"), dict) else None
    if not isinstance(reason, str) or not reason or (owned is not None and reason not in owned):
        reason = None                                           # columns only (D1: a field not owned is never written)
    return {"owner": owner, "number": number, "field": field, "columns": {t: cols[t] for t in COLUMNS},
            "reason": reason}, None


# --- what a row comes to ---------------------------------------------------------------------------------------------

def _code(text):
    out = "".join(c if c.isascii() and (c.isalnum() or c == "-") else "-" for c in str(text or "").lower())
    return out.strip("-")[:40] or "engine"


def column_of(row, stop_status=None, stop_escalated=False):
    """(column token, Needs human token or None) of a member / item row at its end, or None (no write). 1.5.10 M:
    `stop_status` = the status of the stop the member ended on (MemberRunner.stop_status — member-end
    data.stop_status): a stop that waits for no person (needs_leader, or of WAITING_STOPS) is no write
    (codes.ended_waiting_for_person; None: the stop reason alone, as before)."""
    out, block = row.get("outcome"), row.get("block")
    if block == B.QUOTA.value:
        return None
    if out == O.DONE.value:
        pr = row.get("pr")
        return IN_REVIEW, (None if isinstance(pr, int) and not isinstance(pr, bool) else "pr-unknown")
    if out == O.CLOSED.value:
        return DONE, None
    if out == O.STOPPED.value:
        if not codes.ended_waiting_for_person({"stop_reason": row.get("stop_reason"), "stop_status": stop_status,
                                               "stop_escalated": stop_escalated}):
            return None                         # 1.5.7 P5: a prerequisite wait asks nobody; 1.5.10 M: nor needs_leader
        return BLOCKED, "needs-human"
    if out == O.FAILED.value:
        return BLOCKED, "failed:" + _code(row.get("stop_reason"))
    if out == O.REFUSED.value and row.get("started"):
        return BLOCKED, "refused:" + _code(row.get("stop_reason"))
    if out == O.BLOCKED.value and block in HUMAN_BLOCKS:
        return BLOCKED, block
    return None


# --- the ledger ------------------------------------------------------------------------------------------------------

def ledger_path(sp):
    return os.path.join(sp.dir, LEDGER_NAME)


def empty(repo, board):
    return {"format": defaults.FORMAT, "repo": repo, "owner": board["owner"], "number": board["number"], "cards": {},
            "writes": 0, "failed": 0, "gave_up": 0, "last_write": None, "off": None, "errors": []}


def load(sp):
    """The ledger, or None when there is none. Unreadable when it is there and does not read."""
    try:
        return store.read_record(sp, ledger_path(sp), SCHEMA)
    except (store.CorruptFile, store.FormatMismatch, ValueError, OSError, fsafe.UnsafePath) as e:
        raise Unreadable(f"{LEDGER_NAME}: {e}") from None


def save(sp, led):
    fsafe.make_dirs(sp.dir, root=store._root(sp))
    return store.write_record(sp, ledger_path(sp), led, SCHEMA)


def new_card():
    return {"want": None, "why": None, "have": None, "have_why": None, "pr": None, "item": None, "tries": 0,
            "gave_up": False, "error": None, "at": None, "checked": None}


def error_code(e):
    """A short code of a failed card call (the ledger's — never the error text)."""
    if isinstance(e, ValueError):
        return "refused"
    text = str(getattr(e, "stderr", "") or e)
    low = text.lower()
    if "rate limit" in low or "http 429" in low:
        return "rate-limited"
    if "HTTP 403" in text or "scope" in low:
        return "forbidden"
    if "HTTP 401" in text or "bad credentials" in low or "gh auth login" in low:
        return "unauthorized"
    if "HTTP 404" in text or "not found" in low:
        return "not-found"
    if github.transient(e):
        return "github-unavailable"
    return "gh-error"


# --- the cards of one run --------------------------------------------------------------------------------------------

class Cards:
    """One supervisor run's card writer (see the module text). Its methods never raise into the run."""

    def __init__(self, gh, sp, board, led, *, now, say):
        self.gh, self.sp, self.b, self.led, self.now, self.say = gh, sp, board, led, now, say
        self.ids = None                    # (project id, {field: id}, {option name: id}) once read in this run
        self.resolve_fails = 0
        self.next_sweep = None

    # -- records --
    def error(self, code, issue=None):
        self.led["errors"] = (self.led["errors"] + [{"at": store.now_ts(self.now()), "code": code,
                                                      "issue": issue}])[-defaults.BOARD_ERRORS_MAX:]

    def save(self):
        try:
            save(self.sp, self.led)
        except (OSError, ValueError, fsafe.UnsafePath) as e:
            self.say(f"board: the ledger was not written ({type(e).__name__}: {e})"[:300])

    def turn_off(self, code, text):
        self.led["off"] = code
        self.error(code)
        self.say(f"warning: board #{self.b['number']}: {text} — no card is moved in this run (`/gld sprint board`)")

    # -- the intent and the writes --
    def want(self, issue, column, why=None, pr=None):
        """Card `issue` should be in `column` (a COLUMNS token) with Needs human `why` (None = cleared); tried now."""
        card = self.led["cards"].setdefault(str(issue), new_card())
        if isinstance(pr, int) and not isinstance(pr, bool):
            if card["want"] == DONE and column == IN_REVIEW and card["pr"] == pr:
                column, why = DONE, None            # a later run's `done` of a merged member: its pull request stays merged
            card["pr"] = pr
        if (card["want"], card["why"]) != (column, why):
            card.update(want=column, why=why, tries=0, gave_up=False, error=None)
        self.flush()

    def pending(self):
        return [(int(n), c) for n, c in sorted(self.led["cards"].items(), key=lambda kv: int(kv[0]))
                if c["want"] is not None and not c["gave_up"] and (c["want"], c["why"]) != (c["have"], c["have_why"])]

    def resolve(self):
        """The project's ids, read once a run. False when they could not be read (the next chance reads again, up to
        BOARD_RESOLVE_TRIES) or the board does not match its settings (off for the run)."""
        if self.ids is not None:
            return True
        b = self.b
        try:
            pid, fields, options = github.project_ids(self.gh, b["owner"], b["number"], b["field"])
        except (github.GhError, ValueError) as e:
            self.resolve_fails += 1
            self.error(error_code(e))
            if self.resolve_fails >= defaults.BOARD_RESOLVE_TRIES:
                self.turn_off("unreadable", f"the project was not read {self.resolve_fails} times ({error_code(e)})")
            return False
        if b["field"] not in fields:
            self.turn_off("mismatch", f"the column field `{b['field']}` is not on the board")
            return False
        gone = [b["columns"][t] for t in COLUMNS if b["columns"][t] not in options]
        if gone:
            self.turn_off("mismatch", f"the column(s) {', '.join(f'`{n}`' for n in gone)} are not on `{b['field']}`")
            return False
        if b["reason"] is not None and b["reason"] not in fields:
            self.say(f"board #{b['number']}: the field `{b['reason']}` is not on the board — columns only")
            b["reason"] = None
        self.ids = (pid, fields, options)
        return True

    def flush(self):
        """Write every card whose column differs from what was written (the newest wish), until a write fails with a
        STOP_CODES code. Failures are counted per card; past BOARD_WRITE_TRIES the card is given up."""
        if self.led["off"] is not None:
            return
        todo = self.pending()
        if not todo:
            return
        if not self.resolve():
            self.save()
            return
        pid, fields, options = self.ids
        b = self.b
        for issue, card in todo:
            try:
                if not card["item"]:
                    card["item"] = github.project_item_add(self.gh, b["owner"], b["number"], issue)
                github.project_item_set(self.gh, pid, card["item"], fields[b["field"]],
                                        option_id=options[b["columns"][card["want"]]])
                if b["reason"] is not None:
                    github.project_item_set(self.gh, pid, card["item"], fields[b["reason"]], text=card["why"])
            except (github.GhError, ValueError) as e:
                code = error_code(e)
                card.update(tries=card["tries"] + 1, error=code)
                self.led["failed"] += 1
                self.error(code, issue)
                if card["tries"] >= defaults.BOARD_WRITE_TRIES:
                    card["gave_up"] = True
                    self.led["gave_up"] += 1
                    self.say(f"board: #{issue} → {card['want']} given up after {card['tries']} tries (`{code}`)")
                if code in STOP_CODES:
                    break
                continue
            at = store.now_ts(self.now())
            card.update(have=card["want"], have_why=card["why"], tries=0, error=None, at=at)
            self.led["writes"] += 1
            self.led["last_write"] = at
        self.save()

    # -- merged pull requests (P5 / P6) --
    def sweep(self, force=False):
        """In review cards whose pull request merged → Done (at most every BOARD_SWEEP_S unless `force`,
        BOARD_SWEEP_READS_MAX reads, the longest unchecked first); then the pending writes again."""
        now = self.now()
        if self.led["off"] is None and (force or self.next_sweep is None or now >= self.next_sweep):
            self.next_sweep = now + defaults.BOARD_SWEEP_S
            rows = [(int(n), c) for n, c in self.led["cards"].items()
                    if c["want"] == IN_REVIEW and c["have"] == IN_REVIEW and isinstance(c["pr"], int)]
            rows.sort(key=lambda r: (r[1]["checked"] or "", r[0]))
            for issue, card in rows[:defaults.BOARD_SWEEP_READS_MAX]:
                try:
                    got = self.gh.api("GET", self.gh.path("pulls", card["pr"]))
                except (github.GhError, ValueError) as e:
                    code = error_code(e)
                    self.error(code, issue)
                    if code in STOP_CODES:
                        break
                    continue
                card["checked"] = store.now_ts(now)
                if isinstance(got, dict) and isinstance(got.get("merged_at"), str) and got["merged_at"]:
                    card.update(want=DONE, why=None, tries=0, gave_up=False, error=None)
            self.save()
        self.flush()

    def summary(self):
        return summary(self.led)


def summary(led):
    """The ledger's numbers (sprint status, flow facts)."""
    cards = led["cards"].values()
    on = {t: sum(1 for c in cards if c["have"] == t) for t in COLUMNS}
    return {"number": led["number"], "last_write": led["last_write"], "writes": led["writes"], "failed": led["failed"],
            "gave_up": led["gave_up"], "off": led["off"],
            "pending": sum(1 for c in cards if c["want"] is not None and not c["gave_up"]
                           and (c["want"], c["why"]) != (c["have"], c["have_why"])),
            "columns": on}


def facts(sp):
    """The board block of `sprint status` / `flow facts`, or None without a ledger; {error} when it does not read."""
    try:
        led = load(sp)
    except Unreadable as e:
        return {"error": str(e)[:200]}
    return None if led is None else summary(led)


def facts_line(f):
    """One text line of facts(…) ("" for None)."""
    if f is None:
        return ""
    if f.get("error"):
        return f"board: ledger unreadable ({f['error']})"
    cols = " · ".join(f"{t} {n}" for t, n in f["columns"].items() if n)
    return (f"board #{f['number']}: last write {f['last_write'] or '—'} · writes {f['writes']} · failed {f['failed']}"
            + (f" · given up {f['gave_up']}" if f["gave_up"] else "") + (f" · pending {f['pending']}" if f["pending"]
                                                                          else "")
            + (f" · off ({f['off']})" if f["off"] else "") + (f" · {cols}" if cols else ""))


def open_cards(gh, sp, checkout, config, *, now, say):
    """The run's Cards, or None — the switch off (features.board-cards in the base's settings), no board set up, a
    board that cannot be used (said once), a ledger that does not read (said once). A ledger of another board starts
    over; the `off` of an earlier run is forgotten (every run tries again)."""
    if not featuresmod.enabled(config, SWITCH):
        return None
    board, problem = board_config(checkout)
    if board is None:
        if problem:
            say(f"warning: {problem} — no card is moved in this run")
        return None
    try:
        led = load(sp)
    except Unreadable as e:
        say(f"warning: board: {e} — no card is moved in this run")
        return None
    if led is None or (led["owner"], led["number"]) != (board["owner"], board["number"]):
        led = empty(gh.repo, board)
    led["off"] = None
    return Cards(gh, sp, board, led, now=now, say=say)
