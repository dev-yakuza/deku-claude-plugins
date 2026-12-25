"""The document (and make.md section) of each stage (0.2.7, fix-0207-plan §1: F11, F12): `state.py next` prints it on
a `doc:` line and `state.py approve` names the next stage's, so a session that stopped finds the way on (cast, tts,
audition and ② are sections of make.md, not documents of their own; `commands/cast.md` is the actor commands).
Imported by state/cli.py and state/gates.py only — not by the modules the 0.0.26 backstop runs."""

# stage → (document under commands/, `## ` heading of make.md or None)
STAGE_DOC = {
    "source": ("source", None), "brief": ("brief", None), "script": ("script", None), "verify": ("verify", None),
    "1": ("verify", None),
    "cast": ("make", "cast"), "tts": ("make", "tts"), "audition": ("make", "audition"), "2": ("make", "Gate ②"),
    "board": ("board", None), "visual-check": ("board", None), "3": ("board", None),
    "render": ("render", None), "4a": ("render", None),
    "copy": ("copy", None), "4b": ("copy", None),
    "commit": ("make", "The video's commit"),
}
INTERNAL_END = ("make", "An internal video's end")

# the stage after each gate's approval (`next --enter` still decides: a re-approval after a loop may go elsewhere)
AFTER_GATE = {"1": "cast", "2": "board", "3": "render", "4a": "copy", "4b": "commit"}


def doc_of(stage, scope):
    """(doc, heading or None) for a stage; an internal video's commit stage is its end on this machine."""
    if stage == "commit" and scope == "internal":
        return INTERNAL_END
    return STAGE_DOC[stage]


def line(stage, scope):
    """`setup.py doc <doc>` and, for a make.md section, ` — section "<heading>"`."""
    doc, heading = doc_of(stage, scope)
    return "setup.py doc %s%s" % (doc, ' — section "%s"' % heading if heading else "")
