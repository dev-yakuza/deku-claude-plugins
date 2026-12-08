"""1.3.0 D1: the feed reads the tail of a large stream.jsonl only (v130/d1-dashboard-design.md §6, test_feed_bigfile)."""

import json
import os
import tempfile
import unittest
from unittest import mock

from gxengine import feed


class Counting:
    """Wraps feed._read_at: the bytes the feed read."""

    def __init__(self):
        self.total = 0
        self.real = feed._read_at

    def __call__(self, fd, offset, size):
        data = self.real(fd, offset, size)
        self.total += len(data)
        return data


def line(i, text):
    return json.dumps({"type": "assistant", "timestamp": f"2026-12-08T01:02:{i % 60:02d}.123Z",
                       "message": {"content": [{"type": "text", "text": text}]}}) + "\n"


class BigStream(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.path = os.path.join(self.home, "records", "acme", "app", "1", "runs", "implement", "1", "stream.jsonl")
        os.makedirs(os.path.dirname(self.path))

    def test_twelve_mb_stream_reads_at_most_64_kb_and_the_last_line_is_right(self):
        filler = "x" * 900
        with open(self.path, "w", encoding="utf-8") as f:
            n = 0
            while f.tell() < 12 * 1024 * 1024:
                f.write(line(n, filler))
                n += 1
            f.write(line(n, "the last thing it said"))
        count = Counting()
        with mock.patch.object(feed, "_read_at", count):
            got = feed.Reader(self.home).last_stream_line(self.path)
        self.assertLessEqual(count.total, feed.STREAM_TAIL)
        self.assertEqual(got, {"ts": f"2026-12-08T01:02:{n % 60:02d}Z", "type": "assistant", "tool": None,
                               "text": "the last thing it said", "truncated": False})

    def test_a_last_line_being_written_is_not_the_last_line(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(line(1, "whole") + '{"type": "assistant", "message": {"cont')
        self.assertEqual(feed.Reader(self.home).last_stream_line(self.path)["text"], "whole")

    def test_a_last_line_longer_than_the_read_is_truncated_without_text(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(line(1, "y" * (feed.STREAM_TAIL * 2)))
        self.assertEqual(feed.Reader(self.home).last_stream_line(self.path),
                         {"ts": None, "type": None, "tool": None, "text": None, "truncated": True})

    def test_a_tool_call_shows_the_tool_and_what_it_does_and_a_tool_output_shows_nothing(self):
        use = {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "pnpm test", "description": "run the tests"}}]}}
        out = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "secret output"}]}}
        r = feed.Reader(self.home)
        self.assertEqual(r.summarize_stream_line(use),
                         {"ts": None, "type": "assistant", "tool": "Bash", "text": "run the tests", "truncated": False})
        self.assertEqual(r.summarize_stream_line(out)["text"], None)

    def test_no_stream_is_none(self):
        self.assertIsNone(feed.Reader(self.home).last_stream_line(self.path))


class WhatIsOpened(unittest.TestCase):
    def test_feed_issue_never_opens_settings_srt_or_the_in_texts_but_issue_md(self):
        import io
        from gxengine import cli
        from tests import feed_world as W
        home = os.path.join(os.path.realpath(tempfile.mkdtemp()), "gld")
        W.build(home)
        opened, real = [], feed._open

        def spy(path, root):
            opened.append(path)
            return real(path, root)
        with mock.patch.object(feed, "_open", spy):
            for n in (1, 2, 3, 4, 5):
                self.assertEqual(cli.main(["feed", "issue", "--repo", W.REPO, "--issue", str(n), "--attempts", "all"],
                                          environ=W.env(home), out=io.StringIO()), 0)
        names = {os.path.basename(p) for p in opened}
        self.assertNotIn("settings.json", names)
        self.assertNotIn("srt.json", names)
        self.assertEqual({os.path.basename(p) for p in opened if "/in/" in p}, {"issue.md"})
        self.assertIn("stream.jsonl", names)


if __name__ == "__main__":
    unittest.main()
