"""The lines gate ④b's question must show (M1h review Y2, the V1 pattern of gate ②): every fact of the copy with the
excerpts it rests on — computed by `state.py shown <v> 4b --platform <p>` and kept in its shown record, so the guard
asks for exactly what was shown. Too many go to `work/<l>/gate4b-lines.<p>.txt` (P-STATE) with one line in their
place: its path, sha12 and count."""

import hashlib
import os

from ..commit.values import overflows
from . import factcheck


AI_LINE4B = "AI 클립: %d개 — 설명란에 AI 고지 줄, 업로드 때 플랫폼의 AI 생성(합성) 콘텐츠 고지 설정을 확인"


def lines(vdir, lang, platform, write):
    return _fact_lines(vdir, lang, platform, write) + ai_lines(vdir)


def ai_lines(vdir):
    """0.2.10: one fixed line when CREDITS.yaml has generated clips (`ai_generated` objects) — after the facts, never
    in their overflow file, so the question always shows it. [] otherwise (the shown record as before)."""
    from .. import credits
    entries, _why = credits.read(os.path.join(vdir, credits.FILE))
    n = sum(1 for e in (entries or {}).values() if isinstance(e.get("ai_generated"), dict))
    return [AI_LINE4B % n] if n else []


def _fact_lines(vdir, lang, platform, write):
    full = factcheck.fact_lines(vdir, lang, platform)
    name = "gate4b-lines.%s.txt" % platform
    p = os.path.join(vdir, "work", lang, name)
    if not full or not overflows(full, max(len(l) for l in full)):
        if os.path.exists(p):
            os.remove(p)
        return full
    text = "\n".join(full) + "\n"
    write(p, text)
    return ["④b 근거 목록 파일: %s (sha %s) · 사실 %d" % (os.path.join("work", lang, name),
                                                   hashlib.sha256(text.encode("utf-8")).hexdigest()[:12], len(full))]
