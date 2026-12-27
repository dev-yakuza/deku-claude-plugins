"""Gate tuples (00-plan §3.2; m0b1-plan §4)."""

ENGINE_VOICE = ("tts", "templates", "defaults_voice")
ENGINE_SCREEN = ("composer", "renderer", "ffmpeg", "defaults_presentation")

OWNER = {"brief_core": "1", "content": "1", "source_hash": "1",
         "voice": "2", "audio": "2", "presentation": "3", "render": "4a", "renders": "4b", "copy": "4b",
         "credits": "4b", "proxy_credits": "3", "notes": "1", "proxy_clips": "3", "clips_spec": "1",
         "clip_consent": "3"}
for _k in ENGINE_VOICE:
    OWNER["engine." + _k] = "2"
for _k in ENGINE_SCREEN:
    OWNER["engine." + _k] = "3"


def tuple_for(gate, cur, output=None, platform=None, platform_outputs=None):
    t = {}
    if gate in ("1",):
        t.update(brief_core=cur["brief_core"], content=cur["content"], source_hash=cur["source_hash"])
        if cur.get("notes") is not None:  # 0.1.2: the teaching notes (a script without them keeps the old tuple)
            t["notes"] = cur["notes"]
        if cur.get("clips_spec") is not None:  # 0.2.10: what the generated videos are made of (only with them)
            t["clips_spec"] = cur["clips_spec"]
        return t
    if gate == "4b":
        t.update(content=cur["content"], source_hash=cur["source_hash"],
                 renders={o: cur["render"].get(o) for o in (platform_outputs or [])},
                 copy=cur["copy"].get(platform),
                 credits=cur.get("credits"))  # the credit lines the copy shows (M1h review Y3)
        return t
    t.update(brief_core=cur["brief_core"], content=cur["content"], voice=cur["voice"], audio=cur["audio"])
    for k in ENGINE_VOICE:
        t["engine." + k] = cur["engine"].get(k)
    if gate == "2":
        return t
    t["presentation"] = cur["presentation"].get(output)
    if cur.get("proxy_credits"):  # only while a credit is the proxy's: other tuples stay as they were (J173)
        t["proxy_credits"] = cur["proxy_credits"]
    if cur.get("proxy_clips"):  # 0.2.9: a clip the proxy picked, as proxy_credits
        t["proxy_clips"] = cur["proxy_clips"]
    consent = (cur.get("clip_consent") or {}).get(output)
    if consent is not None:  # 0.2.10: an output that shows a generated video binds the consent record (D19)
        t["clip_consent"] = consent
    for k in ENGINE_SCREEN:
        t["engine." + k] = cur["engine"].get(k)
    if gate == "3":
        return t
    t["render"] = cur["render"].get(output)
    return t


def changed(recorded, current):
    keys = set(recorded) | set(current)
    return sorted(k for k in keys if recorded.get(k) != current.get(k))
