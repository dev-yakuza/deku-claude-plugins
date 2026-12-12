"""Engine tests (unittest, standard library only). Run: plugins/guild-plugin/tests/engine_test.sh."""

# 1.4.3: the engine's gh tries a GitHub hiccup again after 2·4·8 s (github.RETRY_WAITS_S). The fake gh answers at
# once, so in the tests the tries do not wait — the number of tries is the same. tests/test_gh_retry.py checks the
# waits themselves on a Gh of its own.
from gxengine import github as _github

_github.RETRY_WAITS_S = (0,) * len(_github.RETRY_WAITS_S)
