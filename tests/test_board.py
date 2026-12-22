"""The live board: file lookup, the Markdown model, layout, viewport, input, the editor, the board
block in Rex and the command line.

Rex is always a FakeRex or a fake `rex` executable in the private test directory. The TUI itself runs
in a pseudo terminal of its own.
"""
import contextlib
import io
import json
import os
import select
import stat
import struct
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

if sys.platform != "win32":
    import fcntl
    import pty
    import termios

from tests.helpers import Completed, FakeRex, IsolatedCase

from ah01 import board, config, core, host_rex, i18n, progress, protocol, runs

BOARD = """# Release

<!-- a comment
over two lines -->
## Today
- [ ] Ship the **installer**
- [x] Tag the release
- [?] Which licence text?

### Later
- Write the changelog
  - [ ] Nested step
"""


class BoardCase(IsolatedCase):
    def board(self, text=BOARD, name="board.md"):
        return self.write(os.path.join(self.tmp, "project", name), text)

    def read(self, path):
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()

    @staticmethod
    def marker_script(marker, index):
        if sys.platform == "win32":
            return f'@echo off\n>"{marker}" <nul set /p "=%~{index}"\n'
        return f'#!/bin/sh\nprintf "%s" "${index}" > "{marker}"\n'

    def german(self):
        os.environ["AH01_LANG"] = "de"
        i18n.set_language(None)


# ---------------------------------------------------------------------------
# Where the file is
# ---------------------------------------------------------------------------

class ResolvePathTest(BoardCase):
    def setUp(self):
        super().setUp()
        self.cwd = os.path.join(self.tmp, "work")
        os.makedirs(self.cwd)

    def run_dir(self, window="window:1", name="board.md"):
        run_id, bus = runs.create_run(self.state, "demo")
        ctx = {"session_id": "session:1", "window_id": window, "block_id": "block:1"}
        runs.write_manifest(bus, runs.new_manifest(run_id, "demo", "demo", None, ctx, self.tmp, "claude", time.time()))
        runs.write_binding(self.state, window, run_id, bus, "session:1")
        self.write(os.path.join(bus, name), "# Board\n")
        return bus

    def test_explicit_file_wins_over_everything(self):
        os.environ["AH01_BOARD_FILE"] = os.path.join(self.tmp, "env.md")
        os.environ["BUS_DIR"] = self.run_dir()
        self.write(os.path.join(self.cwd, "TODO.md"), "# Todo\n")
        named = os.path.join(self.tmp, "named.md")
        self.assertEqual(board.resolve_path(named, cwd=self.cwd), named)
        self.assertFalse(os.path.exists(named))  # only create=True creates it
        self.assertEqual(board.resolve_path(named, create=True, cwd=self.cwd), named)
        self.assertEqual(self.read(named), "# Board\n")

    def test_environment_file_comes_second(self):
        os.environ["AH01_BOARD_FILE"] = os.path.join(self.tmp, "env.md")
        os.environ["BUS_DIR"] = self.run_dir()
        self.assertEqual(board.resolve_path(cwd=self.cwd), os.path.join(self.tmp, "env.md"))

    def test_board_of_the_inherited_run(self):
        bus = self.run_dir()
        os.environ["BUS_DIR"] = bus
        self.write(os.path.join(self.cwd, "TODO.md"), "# Todo\n")
        self.assertEqual(board.resolve_path(cwd=self.cwd), os.path.join(bus, "board.md"))

    def test_board_of_the_run_bound_to_the_window(self):
        bus = self.run_dir(window="window:7")
        os.environ["REX_WINDOW_ID"] = "window:7"
        self.assertEqual(board.resolve_path(cwd=self.cwd), os.path.join(bus, "board.md"))
        os.environ["REX_WINDOW_ID"] = "window:other"
        self.assertEqual(board.resolve_path(cwd=self.cwd), os.path.join(self.state, "boards", "default.md"))

    def test_window_is_asked_from_rex_only_inside_a_rex_block(self):
        bus = self.run_dir(window="window:9")
        fake = FakeRex({("whoami",): {"session_id": "session:1", "window_id": "window:9", "block_id": "block:4"}})
        host = host_rex.RexHost(env=os.environ, run=fake)
        self.assertNotEqual(board.resolve_path(cwd=self.cwd, host=host), os.path.join(bus, "board.md"))
        self.assertEqual(fake.calls, [])  # outside of Rex nothing is asked
        os.environ["REX_BLOCK"] = "block:4"
        self.assertEqual(board.resolve_path(cwd=self.cwd, host=host), os.path.join(bus, "board.md"))
        self.assertEqual(len(fake.sent("whoami")), 1)

    def test_german_named_board_of_an_older_run(self):
        bus = self.run_dir(name="offen.md")
        os.environ["BUS_DIR"] = bus
        self.assertEqual(board.resolve_path(cwd=self.cwd), os.path.join(bus, "offen.md"))

    def test_run_without_a_board_file_falls_through(self):
        bus = self.run_dir()
        os.unlink(os.path.join(bus, "board.md"))
        os.environ["BUS_DIR"] = bus
        self.write(os.path.join(self.cwd, "TODO.md"), "# Todo\n")
        self.assertEqual(board.resolve_path(cwd=self.cwd), os.path.join(self.cwd, "TODO.md"))

    def test_local_files_in_their_order(self):
        for name in ("offen.md", "TODO.md"):
            self.write(os.path.join(self.cwd, name), "# x\n")
            self.assertEqual(os.path.basename(board.resolve_path(cwd=self.cwd)), name)
        self.write(os.path.join(self.cwd, "board.md"), "# x\n")
        self.assertEqual(os.path.basename(board.resolve_path(cwd=self.cwd)).lower(), "board.md")

    def test_default_board_in_a_private_folder(self):
        path = board.resolve_path(cwd=self.cwd)
        self.assertEqual(path, os.path.join(self.state, "boards", "default.md"))
        self.assertFalse(os.path.exists(path))
        os.makedirs(os.path.dirname(path), mode=0o755)
        os.chmod(os.path.dirname(path), 0o755)
        self.assertEqual(board.resolve_path(create=True, cwd=self.cwd), path)
        self.assertEqual(self.read(path), "# Board\n")
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)


# ---------------------------------------------------------------------------
# The Markdown model
# ---------------------------------------------------------------------------

class ParseTest(BoardCase):
    def test_parked_summary_uses_board_syntax_and_counts_beyond_preview(self):
        path = self.board("# Overview\n## Work\n<!-- - hidden -->\n<!--\n+ [ ] hidden\n-->\n"
                          "- [x] done ⟳\n* [X] done\n+ [?] waiting ⟳\n- [ ] active ⟳\n* ⟳ running\n"
                          "  * [ ] One <!-- ⟳ -->\n+ Two\n- [ ] Three long words\n+ [ ] Four\n")
        self.assertEqual(protocol.board_counts(path), (2, 4))
        self.assertEqual(protocol.parked_board_summary(path, max_items=3, max_chars=6),
                         (4, ["One", "Two", "Three…"]))
        self.assertEqual(protocol.parked_board_items(path), ["One", "Two", "Three long words", "Four"])
        self.assertEqual(protocol.parked_board_summary(path, max_items=0), (4, []))
        self.assertEqual(protocol.parked_board_summary(path + ".missing"), (0, []))
        self.assertEqual(protocol.board_counts(path + ".missing"), (0, 0))
        with mock.patch("builtins.open", side_effect=PermissionError):
            self.assertEqual(protocol.board_counts(path), (0, 0))

    def test_counts_include_complete_items_through_first_mib(self):
        first = "- active ⟳\n- parked\n"
        last = "- final ⟳"
        # Exactly one MiB, last line complete at EOF even without a newline.
        padding = 1024 * 1024 - len((first + "\n" + last).encode())
        full = first + "." * padding + "\n" + last
        path = self.board(full)
        self.assertEqual(protocol.board_counts(path), (2, 1))
        self.board(full + " continues\n- outside\n")
        self.assertEqual(protocol.board_counts(path), (1, 1))

    def test_parked_summary_limits_bytes_and_handles_bad_utf8(self):
        path = self.board("")
        with open(path, "wb") as handle:
            handle.write(b"- bad \xff\n")
        self.assertEqual(protocol.parked_board_items(path), ["bad �"])
        with mock.patch.object(protocol, "BOARD_SCAN_BYTES", 24):
            for tail in ("<!--\n- hidden\nmore -->\n", "- incomplete task with ⟳\n"):
                self.board("- first\n" + tail)
                self.assertEqual(protocol.parked_board_summary(path), (1, ["first"]))
                self.assertEqual(protocol.board_counts(path), (0, 1))

    def test_sections_items_and_exact_line_numbers(self):
        path = self.board()
        entries, items, sections = board.parse(path)
        self.assertEqual(sections, ["Today", "Later"])
        self.assertEqual([entry[0] for entry in entries], ["head", "item", "item", "head", "item", "item"])
        self.assertEqual([(i["line_idx"], i["text"], i["done"], i["question"], i["level"]) for i in items], [
            (5, "Ship the **installer**", False, False, 0),
            (7, "Which licence text?", False, True, 0),
            (10, "Write the changelog", False, False, 0),
            (11, "Nested step", False, False, 1)])
        lines = self.read(path).splitlines()
        for item in items:
            self.assertIn(item["text"], lines[item["line_idx"]])
        self.assertEqual([item["section"] for item in items], ["Today", "Today", "Later", "Later"])

    def test_done_items_only_on_request(self):
        _, items, _ = board.parse(self.board(), show_done=True)
        self.assertEqual([(i["text"], i["done"]) for i in items][1], ("Tag the release", True))
        self.assertEqual(len(items), 5)
        _, upper, _ = board.parse(self.board("## A\n- [X] big x\n"), show_done=True)
        self.assertTrue(upper[0]["done"])

    def test_comment_inside_a_line_and_across_lines_keeps_numbers(self):
        path = self.board("## A\n- [ ] one <!-- hidden -->\n<!--\n- [ ] not an item\n-->\n- [ ] two\n")
        _, items, _ = board.parse(path)
        self.assertEqual([(i["line_idx"], i["text"]) for i in items], [(1, "one"), (5, "two")])

    def test_windows_line_endings(self):
        path = self.board("## A\r\n<!-- x\r\ny -->\r\n- [ ] one\r\n- [?] two\r\n")
        _, items, _ = board.parse(path)
        self.assertEqual([(i["line_idx"], i["text"]) for i in items], [(3, "one"), (4, "two")])

    def test_items_before_the_first_heading_are_shown_without_one(self):
        entries, items, sections = board.parse(self.board("# Board\n- [ ] bare\n* [ ] starred\n\n## A\n- [ ] in a\n"))
        self.assertEqual(sections, ["A"])
        self.assertEqual([entry[0] for entry in entries], ["item", "item", "head", "item"])
        self.assertEqual([item["section"] for item in items], [None, None, "A"])

    def test_empty_section_stays_visible_and_a_finished_one_disappears(self):
        entries, _, _ = board.parse(self.board("## Fresh\n\n## Finished\n- [x] done\n"))
        self.assertEqual(entries, [("head", "Fresh"), ("empty", "Fresh")])

    def test_unreadable_file_is_an_error_entry(self):
        entries, items, sections = board.parse(os.path.join(self.tmp, "missing.md"))
        self.assertEqual((entries[0][0], items, sections), ("error", [], []))
        self.assertIn("missing.md", entries[0][1])


class ToggleTest(BoardCase):
    def test_every_kind_of_item(self):
        path = self.board("## A\n- [ ] open\n- [?] question\n- [x] done\n- plain\n* star\n")
        for line, expected in ((1, "- [x] open\n"), (2, "- [x] question\n"), (3, "- [ ] done\n"),
                               (4, "- [x] plain\n"), (5, "- [x] star\n")):
            index, old, new = board.toggle_item_in_file(path, line)
            self.assertEqual((index, new), (line, expected))
            self.assertNotEqual(old, new)
        self.assertEqual(self.read(path), "## A\n- [x] open\n- [x] question\n- [ ] done\n- [x] plain\n- [x] star\n")
        self.assertIsNone(board.toggle_item_in_file(path, 0))   # a heading is no item
        self.assertIsNone(board.toggle_item_in_file(path, 99))

    def test_write_is_atomic_and_keeps_mode_line_endings_and_a_symlink(self):
        real = self.board("## A\r\n- [ ] open\r\n")
        os.chmod(real, 0o640)
        link = os.path.join(self.tmp, "link.md")
        os.symlink(real, link)
        self.assertIsNotNone(board.toggle_item_in_file(link, 1))
        self.assertTrue(os.path.islink(link))
        self.assertEqual(self.read(real), "## A\r\n- [x] open\r\n")
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(real).st_mode), 0o640)
        self.assertEqual(os.listdir(os.path.dirname(real)), ["board.md"])  # no temp file is left

    def test_item_is_found_again_when_the_file_changed_since_the_parse(self):
        path = self.board("## A\n- [ ] first\n- [ ] second\n")
        _, items, _ = board.parse(path)
        second = items[1]
        self.write(path, "## A\n- [ ] new on top\n- [ ] first\n- [ ] second\n")  # an agent added a line
        index, _, new = board.toggle_item_in_file(path, second["line_idx"], second["text"])
        self.assertEqual((index, new), (3, "- [x] second\n"))
        self.assertEqual(self.read(path), "## A\n- [ ] new on top\n- [ ] first\n- [x] second\n")
        self.write(path, "## A\n- [ ] something else\n")
        self.assertIsNone(board.toggle_item_in_file(path, 1, "second"))  # gone: nothing else is ticked
        self.assertEqual(self.read(path), "## A\n- [ ] something else\n")

    def test_item_with_a_comment_in_its_line_can_be_ticked(self):
        path = self.board("## A\n- [ ] one <!-- x --> two\n")
        _, items, _ = board.parse(path)
        self.assertIsNotNone(board.toggle_item_in_file(path, items[0]["line_idx"], items[0]["text"]))
        self.assertEqual(self.read(path), "## A\n- [x] one <!-- x --> two\n")

    def test_undo_restores_the_line_and_never_overwrites_an_edit(self):
        path = self.board("## A\n- [?] question\n")
        index, old, new = board.toggle_item_in_file(path, 1)
        self.assertTrue(board.restore_line_in_file(path, index, old, new))
        self.assertEqual(self.read(path), "## A\n- [?] question\n")
        index, old, new = board.toggle_item_in_file(path, 1)
        self.write(path, "## A\n- [ ] added above\n- [x] question\n")
        self.assertTrue(board.restore_line_in_file(path, index, old, new))  # found one line further down
        self.assertEqual(self.read(path), "## A\n- [ ] added above\n- [?] question\n")
        self.write(path, "## A\n- [x] rewritten by somebody\n")
        self.assertFalse(board.restore_line_in_file(path, index, old, new))
        self.assertEqual(self.read(path), "## A\n- [x] rewritten by somebody\n")

    def test_item_is_only_found_again_by_its_whole_text_in_its_section(self):
        path = self.board("## A\n- [ ] Angebot zurückziehen\n")
        self.assertIsNone(board.toggle_item_in_file(path, 1, "Angebot"))        # a part of the text is no match
        self.assertIsNone(board.toggle_item_in_file(path, 5, "Angebot"))
        self.assertEqual(self.read(path), "## A\n- [ ] Angebot zurückziehen\n")
        text = "## A\n- [ ] new\n- [ ] same\n## B\n- [ ] same\n"
        path = self.board(text)
        self.assertIsNone(board.toggle_item_in_file(path, 1, "same"))           # two fit: none is taken
        self.assertEqual(board.toggle_item_in_file(path, 1, "same", section="B")[0], 4)
        self.assertIsNone(board.toggle_item_in_file(path, 1, "same", section="C"))
        self.assertEqual(self.read(path), "## A\n- [ ] new\n- [ ] same\n## B\n- [x] same\n")
        # Undo with a section: the equal line of the other section is never the one to put back.
        self.write(path, "## A\n- [x] same, edited\n## B\n- [x] same\n")
        self.assertFalse(board.restore_line_in_file(path, 1, "- [ ] same\n", "- [x] same\n", "A"))
        self.assertEqual(self.read(path), "## A\n- [x] same, edited\n## B\n- [x] same\n")
        self.write(path, "## A\n- [x] same\n- [x] same\n")
        self.assertFalse(board.restore_line_in_file(path, 7, "- [ ] same\n", "- [x] same\n", "A"))  # two fit

    def test_invalid_utf8_is_never_rewritten(self):
        path = self.board("")
        with open(path, "wb") as handle:
            handle.write(b"## A\n- [ ] caf\xe9\n")
        self.assertIsNone(board.toggle_item_in_file(path, 1))
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), b"## A\n- [ ] caf\xe9\n")


class LockTest(BoardCase):
    """Every change holds the lock of the board around its whole read, change and replace."""

    def test_windows_lock_ignores_extended_path_prefix(self):
        import ntpath
        with mock.patch.object(board._platform, "IS_WINDOWS", True), \
                mock.patch.object(board.os, "path", ntpath), mock.patch.object(ntpath, "realpath", lambda p: p):
            for plain, extended in ((r"C:\Work\board.md", r"\\?\c:\work\board.md"),
                                    (r"\\host\share\board.md", r"\\?\UNC\host\share\board.md")):
                self.assertEqual(board.lock_file(plain), board.lock_file(extended))

    def big_board(self, count=250):
        lines = ["# Big\n", "## Work\n"] + [f"- [ ] Point {number:03d}.\n" for number in range(count)]
        return self.board("".join(lines))

    def test_twelve_parallel_checks_all_arrive(self):
        path = self.big_board()
        picked = [number * 20 + 7 for number in range(12)]
        env = self.clean_env()
        procs = [subprocess.Popen([sys.executable, "-m", "ah01", "--board", "check", "-f", path, f"Point {number:03d}."],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=self.tmp)
                 for number in picked]
        results = [(proc.communicate(timeout=60), proc.returncode) for proc in procs]
        self.assertEqual([code for _, code in results], [0] * 12, [out for out, _ in results])
        ticked = [line for line in self.read(path).splitlines() if line.startswith("- [x] ")]
        self.assertEqual(ticked, [f"- [x] Point {number:03d}." for number in picked])   # not one is lost
        self.assertEqual(self.read(path).count("\n"), 252)

    def test_parallel_add_check_and_uncheck_keep_every_change(self):
        path = self.board("## Work\n" + "".join(f"- [{'x' if n % 2 else ' '}] Point {n:03d}.\n" for n in range(40)))
        env = self.clean_env()
        jobs = ([["check", "-f", path, f"Point {n:03d}."] for n in (0, 10, 20, 30)]
                + [["uncheck", "-f", path, f"Point {n:03d}."] for n in (1, 11, 21, 31)]
                + [["add", "-f", path, f"Added {n}"] for n in range(4)])
        procs = [subprocess.Popen([sys.executable, "-m", "ah01", "--board", *job], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, env=env, cwd=self.tmp) for job in jobs]
        results = [(proc.communicate(timeout=60), proc.returncode) for proc in procs]
        self.assertEqual([code for _, code in results], [0] * 12, [out for out, _ in results])
        text = self.read(path)
        for n in (0, 10, 20, 30):
            self.assertIn(f"- [x] Point {n:03d}.\n", text)
        for n in (1, 11, 21, 31):
            self.assertIn(f"- [ ] Point {n:03d}.\n", text)
        self.assertEqual(sorted(line for line in text.splitlines() if "Added" in line),
                         [f"- [ ] Added {n}" for n in range(4)])
        self.assertEqual(len(text.splitlines()), 45)

    def test_check_waits_for_the_lock_and_then_reads_the_file_as_it_is(self):
        path = self.board("## A\n- [ ] first\n- [ ] second\n")
        with board.locked(path):
            proc = subprocess.Popen([sys.executable, "-m", "ah01", "--board", "check", "-f", path, "second"],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.clean_env(),
                                    cwd=self.tmp)
            with self.assertRaises(subprocess.TimeoutExpired):
                proc.communicate(timeout=1.0)            # it waits while somebody else changes the board
            self.assertEqual(self.read(path), "## A\n- [ ] first\n- [ ] second\n")
            self.write(path, "## A\n- [ ] on top\n- [x] first\n- [ ] second\n")   # that change, under the lock
        out, err = proc.communicate(timeout=30)
        self.assertEqual((proc.returncode, err), (0, ""), out)
        self.assertEqual(self.read(path), "## A\n- [ ] on top\n- [x] first\n- [x] second\n")

    def test_lock_file_is_private_and_never_in_the_folder_of_the_board(self):
        real = self.board("## A\n- [ ] open\n")
        link = os.path.join(self.tmp, "link.md")
        os.symlink(real, link)
        lock = board.lock_file(real)
        self.assertEqual(board.lock_file(link), lock)   # a link and its target share one lock
        self.assertNotEqual(board.lock_file(self.board("## B\n", "other.md")), lock)
        folder = os.path.join(self.state, "boards")
        self.assertEqual(os.path.dirname(lock), folder)
        self.assertRegex(os.path.basename(lock), r"^lock-[0-9a-f]{64}\.lock$")
        old_umask = os.umask(0o022)
        try:
            self.assertIsNotNone(board.toggle_item_in_file(link, 1))
            self.assertTrue(board.add_item_to_file(real, "more"))
        finally:
            os.umask(old_umask)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(lock).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)
        self.assertEqual(sorted(os.listdir(os.path.dirname(real))), ["board.md", "other.md"])
        self.assertEqual(sorted(os.listdir(self.tmp)), sorted(["bin", "home", "link.md", "project", "state"]))

    def test_change_gives_up_when_the_lock_stays_taken(self):
        path = self.board("## A\n- [ ] open\n")
        with mock.patch.object(board, "LOCK_TIMEOUT_S", 0.05), board.locked(path):
            self.assertIsNone(board.toggle_item_in_file(path, 1))
            self.assertFalse(board.restore_line_in_file(path, 1, "- [x] open\n"))
            with self.assertRaises(TimeoutError):
                board.add_item_to_file(path, "more")
            with self.assertRaises(TimeoutError):
                board.match_and_set(path, "open", out=io.StringIO(), err=io.StringIO())
        self.assertEqual(self.read(path), "## A\n- [ ] open\n")           # nothing was written without the lock
        self.assertIsNotNone(board.toggle_item_in_file(path, 1))        # and the lock is free again

    def test_expected_state_protects_a_tick_somebody_else_set(self):
        path = self.board("## A\n- [ ] open\n")
        self.write(path, "## A\n- [x] open\n")                        # an agent ticked it in between
        self.assertIsNone(board.toggle_item_in_file(path, 1, "open", expect_done=False))
        self.assertEqual(self.read(path), "## A\n- [x] open\n")
        self.assertIsNotNone(board.toggle_item_in_file(path, 1, "open", expect_done=True))
        self.assertEqual(self.read(path), "## A\n- [ ] open\n")


class AddTest(BoardCase):
    def test_first_section_named_section_and_a_new_one(self):
        path = self.board("# B\n\n## Now\n- [ ] a\n\n## Later\n- [ ] b\n")
        self.assertTrue(board.add_item_to_file(path, "  to   now "))
        self.assertTrue(board.add_item_to_file(path, "to later", "later"))
        self.assertTrue(board.add_item_to_file(path, "to new", "Ideas"))
        self.assertEqual(self.read(path), "# B\n\n## Now\n- [ ] a\n- [ ] to now\n\n## Later\n- [ ] b\n"
                                          "- [ ] to later\n\n## Ideas\n- [ ] to new\n")
        self.assertFalse(board.add_item_to_file(path, "   "))

    def test_board_without_sections_stays_a_bare_list(self):
        path = self.board("# Board\n")
        board.add_item_to_file(path, "one")
        board.add_item_to_file(path, "two")
        self.assertEqual(self.read(path), "# Board\n- [ ] one\n- [ ] two\n")
        _, items, _ = board.parse(path)
        self.assertEqual([item["text"] for item in items], ["one", "two"])

    def test_missing_file_and_missing_final_newline(self):
        path = os.path.join(self.tmp, "new", "board.md")
        board.add_item_to_file(path, "first", "Plan")
        self.assertEqual(self.read(path), "# Board\n\n## Plan\n- [ ] first\n")
        path = self.board("## A\n- [ ] a")
        board.add_item_to_file(path, "b")
        self.assertEqual(self.read(path), "## A\n- [ ] a\n- [ ] b\n")

    def test_new_section_is_named_in_the_active_language(self):
        path = self.board("# B\n\n## A\n")
        self.german()
        board.add_item_to_file(self.board("# B\n", "second.md"), "x")
        board.add_item_to_file(path, "y", None)
        self.assertEqual(self.read(path), "# B\n\n## A\n- [ ] y\n")


# ---------------------------------------------------------------------------
# Text and layout
# ---------------------------------------------------------------------------

class TextTest(BoardCase):
    def test_width_counts_wide_characters_twice(self):
        self.assertEqual(board.width("abc"), 3)
        self.assertEqual(board.width("日本"), 4)

    def test_wrap_at_spaces_and_inside_overlong_words(self):
        self.assertEqual(board.wrap("one two three", 7), ["one two", "three"])
        self.assertEqual(board.wrap("see https://example.org/a/very/long/path now", 10),
                         ["see", "https://ex", "ample.org/", "a/very/lon", "g/path now"])
        self.assertEqual(board.wrap("日本語日本語", 4), ["日本", "語日", "本語"])
        self.assertEqual(board.wrap("", 10), [""])
        for line in board.wrap("a " * 40 + "https://example.org/" + "x" * 90, 17):
            self.assertLessEqual(board.width(line), 17)

    def test_clip_never_reaches_the_last_column(self):
        clipped = board.clip_terminal_line(board.HEAD + "x" * 50 + board.RESET, 20)
        self.assertEqual(board.width(board.ANSI.sub("", clipped)), 19)
        self.assertTrue(clipped.endswith(board.RESET + "\x1b[K"))
        self.assertEqual(board.clip_terminal_line("short", 20), "short")

    def test_fit_and_inline(self):
        self.assertEqual(board.fit("ABCDEFGH", 5), "ABCD…")
        self.assertEqual(board.fit("ABC", 5), "ABC")
        self.assertEqual(board.inline("a **b** c"), f"a {board.BOLD}b{board.RESET} c")
        self.assertEqual(board.inline("a **b** c", board.QUESTION),
                         f"{board.QUESTION}a {board.BOLD}b{board.RESET}{board.QUESTION} c{board.RESET}")
        for text in ("a **b** c", "**a b** c", "a ** b", "plain", ""):
            for base in ("", board.QUESTION):
                self.assertEqual(board.wrap_inline(text, 40, base), [board.inline(" ".join(text.split()), base)],
                                 (text, base))
        # A span at the end of the line: one reset, without the empty colour run inline() leaves there.
        self.assertEqual(board.wrap_inline("a **b**", 40, board.QUESTION),
                         [f"{board.QUESTION}a {board.BOLD}b{board.RESET}"])
        self.assertEqual(board.wrap_inline("a **b**", 40), [board.inline("a **b**")])

    def test_wrap_inline_keeps_a_bold_span_across_lines(self):
        lines = board.wrap_inline("one **two three** four", 10, board.ACTIVE)
        self.assertEqual(lines, [f"{board.ACTIVE}one {board.BOLD}two{board.RESET}",
                                 f"{board.ACTIVE}{board.BOLD}three{board.RESET}{board.ACTIVE} four{board.RESET}"])
        self.assertEqual([board.ANSI.sub("", line) for line in board.wrap_inline("a **" + "x" * 12 + "**", 5)],
                         ["a", "xxxxx", "xxxxx", "xx"])   # the marks take no columns, a long word is cut hard
        self.assertEqual(board.wrap("a  b\tc " + "x" * 7, 3), ["a b", "c", "xxx", "xxx", "x"])


class RenderTest(BoardCase):
    def lines(self, text, colw=40, selected=None, show_done=False):
        entries, _, _ = board.parse(self.board(text), show_done=show_done)
        return board.render_lines(entries, colw, selected)

    def test_marks_colours_and_the_open_count(self):
        lines, open_count = self.lines(BOARD, show_done=True)
        text = [board.ANSI.sub("", line[1]) for line in lines]
        self.assertEqual(text, ["TODAY", "□ Ship the installer", "✓ Tag the release", "? Which licence text?", "",
                                "LATER", "□ Write the changelog", "  □ Nested step"])
        self.assertEqual(open_count, 4)  # the question counts as open, the done item does not
        by_text = dict(zip(text, lines))
        self.assertEqual(by_text["TODAY"][0], board.HIGHLIGHT)   # "today" is an urgent section
        self.assertEqual(by_text["LATER"][0], board.HEAD)
        self.assertIn(board.HIGHLIGHT + "? " + board.RESET + board.QUESTION, by_text["? Which licence text?"][1])
        self.assertEqual(by_text["✓ Tag the release"][1],
                         board.DONE + "✓ " + board.RESET + board.DIM + board.STRIKE + "Tag the release" + board.RESET)
        self.assertIn(board.BOX + "□ " + board.RESET, by_text["□ Write the changelog"][1])
        self.assertIn(board.BOLD + "installer" + board.RESET, by_text["□ Ship the installer"][1])

    def test_urgent_words_of_both_languages(self):
        for title, colour in (("Urgent fixes", board.HIGHLIGHT), ("today", board.HIGHLIGHT),
                              ("Heute", board.HIGHLIGHT), ("DRINGEND", board.HIGHLIGHT), ("Backlog", board.HEAD)):
            lines, _ = self.lines(f"## {title}\n- [ ] x\n")
            self.assertEqual(lines[0][0], colour, title)

    def test_selection_marker_and_wrapped_lines_share_the_item(self):
        lines, _ = self.lines("## A\n- [ ] " + "word " * 12 + "\n- [ ] b\n", colw=30, selected=0)
        first = [line for line in lines if line[2] == 0]
        self.assertGreater(len(first), 1)
        self.assertIn("▸ ", first[0][1])
        self.assertTrue(first[1][1].startswith("  "))
        for line in lines:
            self.assertLessEqual(board.width(board.ANSI.sub("", line[1])), 30)

    def item_lines(self, text, item_id=0, **kwargs):
        lines, _ = self.lines(text, **kwargs)
        return [line[1] for line in lines if line[2] == item_id]

    def test_active_item_gets_the_amber_mark_once_and_keeps_its_colour_when_wrapped(self):
        shown = self.item_lines("## A\n- [ ] ⟳ Release **bauen** with `uv build` " + "word " * 10 + "\n",
                                colw=30)
        self.assertGreater(len(shown), 1)
        plain = [board.ANSI.sub("", line) for line in shown]
        self.assertEqual(" ".join(part.strip() for part in plain),
                         "⟳ Release bauen with `uv build` " + "word " * 9 + "word")
        self.assertNotIn("⟳ ⟳", " ".join(plain))
        self.assertNotIn("□", " ".join(plain))
        self.assertTrue(shown[0].startswith(board.ACTIVE_BULLET + "⟳ " + board.RESET + board.ACTIVE))
        self.assertIn(board.BOLD + "bauen" + board.RESET + board.ACTIVE, shown[0])   # back to amber after **…**
        for line in shown[1:]:
            self.assertTrue(line.startswith("  " + board.ACTIVE), line)
            self.assertTrue(line.endswith(board.RESET), line)

    def test_bold_span_broken_by_the_wrap_stays_bold_and_amber(self):
        source = "- [ ] ⟳ Release vorbereiten **Build prüfen** und freigeben\n"
        shown = self.item_lines(source, colw=29)
        self.assertEqual(shown, [
            board.ACTIVE_BULLET + "⟳ " + board.RESET + board.ACTIVE + "Release vorbereiten "
            + board.BOLD + "Build" + board.RESET,
            "  " + board.ACTIVE + board.BOLD + "prüfen" + board.RESET + board.ACTIVE + " und freigeben" + board.RESET])
        out = io.StringIO()
        board.paint(self.board(source), size=(31, 10), out=out)
        rows = [board.ANSI.sub("", row) for row in out.getvalue().split("\r\n")]
        self.assertIn(" ⟳ Release vorbereiten Build", rows)
        self.assertIn("   prüfen und freigeben", rows)
        self.assertNotIn("**", out.getvalue())

    def test_text_colours_come_from_the_terminal_palette(self):
        # A theme palette (Rex: Use Theme Palette) maps RGB onto its nearest colour: amber and red
        # ended up the same. Palette colours stay apart in every light and dark theme.
        expected = {"HEAD": "\x1b[2;36m", "ACCENT": "\x1b[1;36m", "HIGHLIGHT": "\x1b[1;31m",
                    "QUESTION": "\x1b[31m", "ACTIVE_BULLET": "\x1b[1;33m", "ACTIVE": "\x1b[33m",
                    "BOX": "\x1b[90m", "DONE": "\x1b[32m"}
        for name, code in expected.items():
            self.assertEqual(getattr(board, name), code, name)
            self.assertNotIn("38;2;", code, name)
        self.assertEqual(len({board.HEAD, board.ACCENT, board.HIGHLIGHT, board.QUESTION, board.ACTIVE_BULLET,
                              board.ACTIVE, board.BOX, board.DONE}), 8)
        self.assertEqual(board.SELECTED, "\x1b[48;2;45;52;70m")   # the selection bar is a background

    def test_repeated_leading_marks_fold_into_the_one_bullet(self):
        for text, expected in (("⟳ ⟳ Text", "⟳ Text"), ("⟳⟳ Text", "⟳ Text"), ("⟳ \t⟳  Text ⟳", "⟳ Text ⟳"),
                               ("⟳ ⟳", "⟳ ⟳"), ("⟳⟳⟳", "⟳ ⟳")):
            shown = self.item_lines(f"- [ ] {text}\n")
            self.assertEqual(board.ANSI.sub("", shown[0]), expected, text)
        _, items, _ = board.parse(self.board("- [ ] ⟳ ⟳ Text\n"))
        self.assertEqual(items[0]["text"], "⟳ ⟳ Text")   # only the view folds them

    def test_a_mark_inside_or_at_the_end_stays_in_the_text(self):
        for text, expected in (("Release bauen ⟳", "⟳ Release bauen ⟳"),
                               ("Release ⟳ bauen", "⟳ Release ⟳ bauen"),
                               ("⟳", "⟳ ⟳")):            # nothing but the mark: never an empty line
            shown = self.item_lines(f"- [ ] {text}\n")
            self.assertEqual(board.ANSI.sub("", shown[0]), expected, text)
            self.assertTrue(shown[0].startswith(board.ACTIVE_BULLET + "⟳ " + board.RESET + board.ACTIVE), text)

    def test_done_and_question_win_over_the_active_mark(self):
        lines, _ = self.lines("- [x] ⟳ Tag it\n- [?] ⟳ Which licence?\n- [ ] plain\n", show_done=True)
        done, question, plain = (line[1] for line in lines)
        self.assertEqual(board.ANSI.sub("", done), "✓ ⟳ Tag it")
        self.assertIn(board.DIM + board.STRIKE + "⟳ Tag it", done)
        self.assertEqual(board.ANSI.sub("", question), "? ⟳ Which licence?")
        self.assertIn(board.HIGHLIGHT + "? " + board.RESET + board.QUESTION, question)
        self.assertEqual(plain, board.BOX + "□ " + board.RESET + "plain")
        for line in (done, question, plain):
            self.assertNotIn(board.ACTIVE, line)

    def test_selected_active_item_keeps_the_selection_marker_and_the_amber_text(self):
        shown = self.item_lines("- [ ] ⟳ Release bauen\n", selected=0)
        self.assertEqual(shown[0], board.ACCENT + "▸ " + board.RESET + board.ACTIVE + "Release bauen" + board.RESET)
        path = self.board("- [ ] ⟳ Release bauen\n- [ ] next\n")
        out = io.StringIO()
        board.paint(path, selected_id=0, size=(60, 8), out=out)
        row = next(line for line in out.getvalue().split("\r\n") if "Release bauen" in line)
        self.assertIn(board.SELECTED + board.ACCENT + "▸ " + board.RESET + board.SELECTED + board.ACTIVE + "Release bauen",
                      row)

    def test_the_leading_mark_is_only_left_out_on_screen(self):
        source = "## A\n- [ ] ⟳ Release bauen\n"
        path = self.board(source)
        _, items, _ = board.parse(path)
        self.assertEqual(items[0]["text"], "⟳ Release bauen")
        self.assertEqual(board.active_signature(items), ("⟳ Release bauen",))
        self.assertEqual(board.shown_text(items[0]), "Release bauen")
        self.assertEqual(board._locate(source.splitlines(keepends=True), 1, items[0]["text"]), 1)
        self.assertEqual(board.toggle_item_in_file(path, items[0]["line_idx"], items[0]["text"], expect_done=False),
                         (1, "- [ ] ⟳ Release bauen\n", "- [x] ⟳ Release bauen\n"))
        self.assertEqual(self.read(path), "## A\n- [x] ⟳ Release bauen\n")

    def test_empty_section_notice_in_both_languages(self):
        self.assertEqual(self.lines("## Fresh\n")[0][1][1].strip(), "(empty)")
        self.german()
        self.assertEqual(self.lines("## Fresh\n")[0][1][1].strip(), "(leer)")


class LayoutTest(BoardCase):
    THREE = "## A\n- [ ] a1\n\n## B\n- [ ] b1\n\n## C\n- [ ] c1\n"

    def layout(self, text, cols, rows=20):
        entries, _, _ = board.parse(self.board(text))
        return board.compute_layout(entries, cols, rows)

    def test_one_two_or_three_columns_by_width(self):
        for cols, expected in ((30, 1), (49, 1), (50, 2), (149, 2), (150, 3), (200, 3)):
            self.assertEqual(self.layout(self.THREE, cols)["ncols"], expected, cols)
        self.assertEqual(self.layout("## A\n- [ ] only\n", 200)["ncols"], 1)  # never more columns than sections

    def test_sections_side_by_side_and_packed_when_there_are_more_than_columns(self):
        layout = self.layout(self.THREE, 160)
        self.assertEqual([column[0][1] for column in layout["columns"]], ["A", "B", "C"])
        layout = self.layout(self.THREE, 100)
        self.assertEqual([[line[1] for line in column if line[2] is None and line[1]] for column in layout["columns"]],
                         [["A", "B"], ["C"]])

    def test_long_section_continues_in_the_next_column_with_a_mark(self):
        text = "## Backlog\n" + "".join(f"- [ ] item {n}\n" for n in range(30))
        layout = self.layout(text, 160, rows=12)
        self.assertEqual(layout["ncols"], 3)
        heads = [column[0][1] for column in layout["columns"]]
        self.assertEqual(heads, ["BACKLOG", "BACKLOG (CONT.)", "BACKLOG (CONT.)"])
        self.assertEqual(sum(1 for column in layout["columns"] for line in column if line[2] is not None), 30)
        self.assertEqual(layout["max_scroll"], layout["total_rows"] - 10)
        self.german()
        self.assertEqual(self.layout(text, 160, rows=12)["columns"][1][0][1], "BACKLOG (WEITER)")

    def test_wrapped_item_is_never_torn_between_columns(self):
        text = "## A\n" + "".join(f"- [ ] item {n} " + "word " * 14 + "\n" for n in range(12))
        layout = self.layout(text, 100, rows=9)
        seen = {}
        for ci, column in enumerate(layout["columns"]):
            for line in column:
                if line[2] is not None:
                    seen.setdefault(line[2], set()).add(ci)
        self.assertTrue(seen)
        self.assertTrue(all(len(columns) == 1 for columns in seen.values()), seen)

    def test_item_rows_cover_the_wrapped_lines(self):
        layout = self.layout("## A\n- [ ] " + "word " * 30 + "\n- [ ] short\n", 40)
        ci, first, last = layout["item_rows"][0]
        self.assertEqual((ci, first), (0, 1))
        self.assertGreater(last, first)
        self.assertEqual(layout["item_rows"][1], (0, last + 1, last + 1))
        self.assertEqual(layout["item_positions"][1], (0, last + 1))


class ViewportTest(BoardCase):
    LONG = "## One\n" + "".join(f"- [ ] item {n}\n" for n in range(40))

    def paint(self, path, **kwargs):
        out = io.StringIO()
        state = board.paint(path, size=kwargs.pop("size", (60, 12)), out=out, **kwargs)
        return state, out.getvalue()

    def test_header_stays_and_the_body_is_cut_to_the_block(self):
        state, text = self.paint(self.board(self.LONG))
        self.assertTrue(text.startswith("\x1b[?2026h\x1b[H\x1b[2J"))
        self.assertTrue(text.endswith("\x1b[?2026l"))
        rows = text.split("\r\n")
        self.assertEqual(len(rows), 12)
        plain = [board.ANSI.sub("", row) for row in rows]
        self.assertIn("board · 40 open · updated ", plain[0])
        self.assertEqual(plain[1], "")
        self.assertEqual(state["body_rows"], 10)
        self.assertEqual(board.HEADER_ROWS, 2)

    def test_scroll_indicator_is_right_aligned_and_names_the_visible_lines(self):
        state, text = self.paint(self.board(self.LONG), scroll_offset=5)
        header = board.ANSI.sub("", text.split("\r\n")[0])
        total = state["total_rows"]
        self.assertTrue(header.endswith(f"↕ 6-15/{total}"), header)
        self.assertEqual(board.width(header), 59)
        _, short = self.paint(self.board("## A\n- [ ] one\n", "short.md"))
        self.assertNotIn("↕", short)

    def test_offset_is_clamped_and_long_lines_never_wrap(self):
        path = self.board("## A\n- [ ] " + "x" * 300 + "\n" + "".join(f"- [ ] item {n}\n" for n in range(30)))
        state, text = self.paint(path, scroll_offset=10 ** 6, size=(40, 8))
        self.assertEqual(state["scroll_offset"], state["max_scroll"])
        for row in text.split("\r\n"):
            self.assertLessEqual(board.width(board.ANSI.sub("", row)), 39)

    def test_tiny_block_gets_no_more_lines_than_it_has(self):
        _, text = self.paint(self.board(self.LONG), size=(20, 1))
        self.assertEqual(len(text.split("\r\n")), 1)
        state, text = self.paint(self.board(self.LONG), size=(20, 2))
        self.assertEqual((len(text.split("\r\n")), state["body_rows"]), (2, 0))

    def test_header_flags_hints_and_flash(self):
        path = self.board()
        _, text = self.paint(path, show_done=True, size=(100, 12))
        self.assertIn("[incl. done]", text)
        _, text = self.paint(path, selected_id=0, size=(100, 12))
        self.assertIn("(Space: check · u: undo · e: edit · Esc)", text)
        _, text = self.paint(path, selected_id=0, size=(60, 12))
        self.assertNotIn("Space: check", text)  # too narrow for the hint
        _, text = self.paint(path, selected_id=0, flash_msg="✓ Checked", size=(100, 12))
        self.assertIn("✓ Checked", text)
        self.assertNotIn("Space: check", text)
        self.german()
        _, text = self.paint(path, show_done=True, selected_id=0, size=(140, 12))
        self.assertIn("[inkl. erledigt]", text)
        self.assertIn("(Leertaste: abhaken · u: rückgängig · e: bearbeiten · Esc)", text)
        self.assertIn(" offen · Stand ", board.ANSI.sub("", text))

    def header(self, path, **kwargs):
        _, text = self.paint(path, **kwargs)
        return text.split("\r\n")[0]

    def assert_fits(self, row, cols):
        self.assertLessEqual(board.width(board.ANSI.sub("", row)), cols - 1, board.ANSI.sub("", row))

    def test_header_legend_full_form_in_colour_in_a_wide_block(self):
        path = self.board()
        row = self.header(path, size=(100, 12))
        plain = board.ANSI.sub("", row)
        self.assertTrue(plain.endswith("   ⟳ active · ? question · □ open · ✓ done (x)"), plain)
        sep = board.DIM + " · " + board.RESET
        self.assertIn(board.ACTIVE_BULLET + "⟳" + board.RESET + " " + board.ACTIVE + "active" + board.RESET + sep
                      + board.HIGHLIGHT + "?" + board.RESET + " " + board.QUESTION + "question" + board.RESET + sep
                      + board.BOX + "□" + board.RESET + " " + board.DIM + "open" + board.RESET + sep
                      + board.DONE + "✓" + board.RESET + " " + board.DIM + "done (x)" + board.RESET, row)
        self.assert_fits(row, 100)
        plain = board.ANSI.sub("", self.header(path, show_done=True, size=(100, 12)))
        self.assertTrue(plain.endswith("[incl. done]   ⟳ active · ? question · □ open · ✓ done"), plain)

    def test_header_legend_falls_back_to_the_short_form_and_then_to_nothing(self):
        path = self.board()
        for cols, tail in ((75, "   ⟳ active · ? question · □ open"), (45, "updated")):
            row = self.header(path, size=(cols, 12))
            plain = board.ANSI.sub("", row)
            self.assertIn(tail, plain, cols)
            self.assertNotIn("✓", plain, cols)
            self.assert_fits(row, cols)
        self.assertNotIn("⟳", board.ANSI.sub("", self.header(path, size=(45, 12))))
        # Exactly as wide as the block allows: the last column stays free.
        title = board.ANSI.sub("", self.header(self.board("## A\n- [ ] one\n", "one.md"), size=(200, 12)))
        short = board.ANSI.sub("", board.legend()[1])
        just = title.split("   ⟳")[0]
        for cols, shown in ((board.width(just) + 3 + board.width(short) + 1, True),
                            (board.width(just) + 3 + board.width(short), False)):
            plain = board.ANSI.sub("", self.header(self.board("## A\n- [ ] one\n", "one.md"), size=(cols, 12)))
            self.assertEqual(plain.endswith(short), shown, (cols, plain))

    def test_header_legend_gives_way_to_the_key_hint_and_the_flash(self):
        path = self.board()
        plain = board.ANSI.sub("", self.header(path, selected_id=0, size=(100, 12)))
        self.assertIn("(Space: check · u: undo · e: edit · Esc)", plain)
        self.assertNotIn("⟳", plain)
        row = self.header(path, flash_msg="✓ Checked (u = undo)", size=(100, 12))
        self.assertIn(board.ACCENT + "✓ Checked (u = undo)" + board.RESET, row)
        self.assertNotIn("⟳", board.ANSI.sub("", row))

    def test_header_legend_leaves_room_for_the_scroll_indicator(self):
        path = self.board(self.LONG)
        for cols in range(40, 121):
            state, text = self.paint(path, scroll_offset=5, size=(cols, 12))
            row = text.split("\r\n")[0]
            plain = board.ANSI.sub("", row)
            self.assertGreater(state["max_scroll"], 0)
            self.assertTrue(plain.endswith(f"↕ 6-15/{state['total_rows']}"), (cols, plain))
            self.assertEqual(board.width(plain), cols - 1, cols)
            if "⟳" in plain:
                self.assertRegex(plain, r"(□ open|✓ done \(x\)) +↕ ", cols)   # never cut, at least one space
        self.assertIn("✓ done (x)", board.ANSI.sub("", self.paint(path, size=(120, 12))[1].split("\r\n")[0]))

    def test_header_legend_in_german(self):
        path = self.board()
        self.german()
        plain = board.ANSI.sub("", self.header(path, size=(100, 12)))
        self.assertTrue(plain.endswith("   ⟳ aktiv · ? Rückfrage · □ offen · ✓ erledigt (x)"), plain)
        plain = board.ANSI.sub("", self.header(path, size=(70, 12)))
        self.assertTrue(plain.endswith("   ⟳ aktiv · ? Frage · □ offen"), plain)
        self.assertLessEqual(board.width(plain), 69)
        plain = board.ANSI.sub("", self.header(path, show_done=True, size=(120, 12)))
        self.assertTrue(plain.endswith("[inkl. erledigt]   ⟳ aktiv · ? Rückfrage · □ offen · ✓ erledigt"), plain)
        self.assertNotIn("⟳", board.ANSI.sub("", self.header(path, size=(45, 12))))

    def test_hit_map_knows_screen_lines_of_the_visible_part(self):
        state, _ = self.paint(self.board(self.LONG), scroll_offset=3)
        self.assertEqual(state["hit_map"][(3, 0)], 2)    # screen line 3 is the first body line: item 2
        self.assertEqual(state["hit_map"][(12, 0)], 11)
        self.assertNotIn((2, 0), state["hit_map"])

    def test_reveal_keeps_the_section_heading_in_view(self):
        entries, _, _ = board.parse(self.board("## One\n- [ ] a\n\n## Two\n" + "".join(
            f"- [ ] item {n}\n" for n in range(30))))
        layout = board.compute_layout(entries, 40, 12)
        first_of_two = layout["item_rows"][1][1]
        self.assertEqual(board.reveal_offset(layout, 1, 20), first_of_two - 1)  # the heading "TWO" above it
        last = layout["item_rows"][30][1]
        self.assertEqual(board.reveal_offset(layout, 30, 0), last - 10 + 1)
        self.assertEqual(board.reveal_offset(layout, 5, layout["item_rows"][5][1]), layout["item_rows"][5][1])
        self.assertEqual(board.reveal_offset(layout, 999, 4), 4)

    def test_page_scroll_moves_the_selection_into_view(self):
        state, _ = self.paint(self.board(self.LONG))
        offset, selected = board.page_scroll(state, 0, 1)
        self.assertEqual(offset, 9)
        self.assertEqual(state["item_rows"][selected][1], 9)
        self.assertEqual(board.page_scroll(state, None, 1), (9, None))
        self.assertEqual(board.page_scroll(dict(state, scroll_offset=9), selected, -1), (0, selected))

    def test_column_neighbor_wraps_around(self):
        text = "## A\n- [ ] a1\n- [ ] a2\n\n## B\n- [ ] b1\n- [ ] b2\n- [ ] b3\n"
        state, _ = self.paint(self.board(text), size=(100, 12))
        self.assertEqual(state["ncols"], 2)
        self.assertEqual(board.column_neighbor(state, 1, 1), 3)   # a2 -> b2, the same height
        self.assertEqual(board.column_neighbor(state, 4, 1), 1)   # b3 -> wraps to the nearest in A
        self.assertEqual(board.column_neighbor(state, 0, -1), 2)
        one, _ = self.paint(self.board(text, "one.md"), size=(40, 12))
        self.assertEqual(board.column_neighbor(one, 1, 1), 1)

    def test_selection_survives_a_new_parse(self):
        items = [{"id": 0, "line_idx": 3, "text": "a"}, {"id": 1, "line_idx": 9, "text": "b"},
                 {"id": 2, "line_idx": 12, "text": "a"}]
        self.assertEqual(board.match_item(items, (11, "a"), 0), 2)   # the same text in the nearest line
        self.assertEqual(board.match_item(items, (3, "gone"), 7), 2)  # otherwise the old position, clamped
        self.assertIsNone(board.match_item(items, (3, "a"), None))
        self.assertIsNone(board.match_item([], (3, "a"), 1))
        self.assertEqual(board.item_key(items, 1), (9, "b"))
        self.assertIsNone(board.item_key(items, 5))


class AutoFollowTest(BoardCase):
    def items(self, active=()):
        return "## Work\n" + "".join(f"- [ ] item {n}{' ⟳' if n in active else ''}\n" for n in range(40))

    def repaint(self, ui):
        return board.repaint(ui, size=(60, 12), out=io.StringIO())

    def visible(self, state, item):
        first = state["item_rows"][item][1]
        return state["scroll_offset"] <= first < state["scroll_offset"] + state["body_rows"]

    def test_signature_ignores_line_numbers_and_done_items(self):
        items = [{"id": 0, "line_idx": 1, "text": "a ⟳", "done": False},
                 {"id": 1, "line_idx": 2, "text": "b ⟳", "done": True},
                 {"id": 2, "line_idx": 3, "text": "c", "done": False}]
        self.assertEqual(board.active_signature(items), ("a ⟳",))
        self.assertEqual(board.active_signature([dict(items[0], line_idx=50)]), ("a ⟳",))
        self.assertEqual(board.follow_target(items, None), 0)
        self.assertIsNone(board.follow_target(items, ("a ⟳",)))
        self.assertIsNone(board.follow_target([items[2]], None))
        self.assertEqual(board.ACTIVE_MARK, "⟳")

    def test_view_jumps_to_a_new_active_item_and_pauses_after_manual_navigation(self):
        path = self.board(self.items())
        ui = board.new_ui(path)
        state = self.repaint(ui)
        self.assertEqual(state["scroll_offset"], 0)

        self.write(path, self.items(active={30}))
        state = self.repaint(ui)
        self.assertTrue(self.visible(state, 30))
        self.assertEqual(ui["follow"], {"sig": ("item 30 ⟳",), "manual": False})

        # The user scrolls away with the wheel: the view stays there, also over further repaints.
        board.handle_event(ui, state, ("mouse", (64, 5, 5, "M")))
        for _ in range(8):
            state = self.repaint(ui)
            board.handle_event(ui, state, ("mouse", (64, 5, 5, "M")))
        state = self.repaint(ui)
        self.assertEqual(state["scroll_offset"], 0)
        self.assertTrue(ui["follow"]["manual"])
        self.write(path, self.items(active={30}) + "\n## Notes\n- [ ] an unrelated change\n")
        state = self.repaint(ui)
        self.assertEqual(state["scroll_offset"], 0)

        # Another item becomes active: the view jumps again, and auto-follow is on again.
        self.write(path, self.items(active={22}))
        state = self.repaint(ui)
        self.assertTrue(self.visible(state, 22))
        self.assertFalse(ui["follow"]["manual"])

    def test_without_manual_navigation_the_view_stays_with_the_active_item(self):
        path = self.board(self.items(active={35}))
        ui = board.new_ui(path)
        state = self.repaint(ui)
        self.assertTrue(self.visible(state, 35))
        ui["scroll_offset"] = 0   # a resize or reload reset the offset
        self.assertTrue(self.visible(self.repaint(ui), 35))


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------

class InputBufferTest(unittest.TestCase):
    def events(self, *chunks, final=True):
        buffer, found = board.InputBuffer(), []
        for chunk in chunks:
            buffer.feed(chunk)
            while True:
                event = buffer.next_event()
                if event is None:
                    break
                found.append(event)
        if final:
            while buffer.pending():
                found.append(buffer.next_event(final=True))
        return found

    def test_plain_keys_and_several_events_in_one_read(self):
        self.assertEqual(self.events(b"jk \r"), [("key", "j"), ("key", "k"), ("key", " "), ("key", "\r")])
        self.assertEqual(self.events(b"\x03"), [("key", "\x03")])

    def test_arrows_home_end_and_paging(self):
        cases = {b"\x1b[A": "UP", b"\x1b[B": "DOWN", b"\x1b[C": "RIGHT", b"\x1b[D": "LEFT", b"\x1b[H": "HOME",
                 b"\x1b[F": "END", b"\x1b[1~": "HOME", b"\x1b[4~": "END", b"\x1b[7~": "HOME", b"\x1b[8~": "END",
                 b"\x1b[5~": "PGUP", b"\x1b[6~": "PGDN", b"\x1bOA": "UP", b"\x1bOB": "DOWN", b"\x1bOH": "HOME",
                 b"\x1bOF": "END", b"\x1b[1;5A": "UP"}
        for data, key in cases.items():
            self.assertEqual(self.events(data), [("key", key)], data)

    def test_sgr_mouse_press_release_and_wheel(self):
        self.assertEqual(self.events(b"\x1b[<0;12;5M\x1b[<0;12;5m\x1b[<64;3;4M\x1b[<65;3;4M"), [
            ("mouse", (0, 12, 5, "M")), ("mouse", (0, 12, 5, "m")), ("mouse", (64, 3, 4, "M")),
            ("mouse", (65, 3, 4, "M"))])

    def test_sequences_split_across_reads(self):
        self.assertEqual(self.events(b"\x1b", b"[", b"A", final=False), [("key", "UP")])
        self.assertEqual(self.events(b"\x1b[<0;1", b"2;5", b"M", final=False), [("mouse", (0, 12, 5, "M"))])
        self.assertEqual(self.events(b"\xc3", b"\xa4", final=False), [("key", "ä")])
        self.assertEqual(self.events(b"\xe2\x9f", b"\xb3x", final=False), [("key", "⟳"), ("key", "x")])
        self.assertEqual(self.events(b"\x1bO", b"B", final=False), [("key", "DOWN")])

    def test_escape_alone_alt_keys_and_unknown_sequences(self):
        buffer = board.InputBuffer()
        buffer.feed(b"\x1b")
        self.assertIsNone(buffer.next_event())            # the rest of a sequence may still follow
        self.assertEqual(buffer.next_event(final=True), ("key", "ESC"))
        self.assertEqual(self.events(b"\x1b\x1b[A"), [("key", "ESC"), ("key", "UP")])
        self.assertEqual(self.events(b"\x1bx"), [("key", "ESCx")])
        self.assertEqual(self.events(b"\x1b[200~"), [("key", "ESC[200~")])
        self.assertEqual(self.events(b"\x1b[<0;1"), [("key", "ESC[<0;1")])   # nothing more came


class ReadKeyTest(unittest.TestCase):
    def setUp(self):
        self.read_fd, self.write_fd = os.pipe()
        self.addCleanup(self._close)

    def _close(self):
        for fd in (self.read_fd, self.write_fd):
            try:
                os.close(fd)
            except OSError:
                pass

    def later(self, data, delay):
        thread = threading.Thread(target=lambda: (time.sleep(delay), os.write(self.write_fd, data)))
        thread.start()
        self.addCleanup(thread.join)

    def test_events_of_one_read_come_one_by_one(self):
        buffer = board.InputBuffer()
        os.write(self.write_fd, b"j\x1b[B\x1b[<0;4;3M")
        self.assertEqual(board.read_key_or_mouse(self.read_fd, buffer), ("key", "j"))
        self.assertEqual(board.read_key_or_mouse(self.read_fd, buffer), ("key", "DOWN"))
        self.assertEqual(board.read_key_or_mouse(self.read_fd, buffer), ("mouse", (0, 4, 3, "M")))
        self.assertFalse(buffer.pending())

    @unittest.skipIf(sys.platform == "win32", "select on POSIX pipes")
    def test_a_single_escape_is_the_escape_key_after_a_short_wait(self):
        os.write(self.write_fd, b"\x1b")
        started = time.monotonic()
        self.assertEqual(board.read_key_or_mouse(self.read_fd, board.InputBuffer()), ("key", "ESC"))
        self.assertLess(time.monotonic() - started, 0.25)

    @unittest.skipIf(sys.platform == "win32", "select on POSIX pipes")
    def test_a_sequence_that_arrives_in_pieces_stays_one_event(self):
        os.write(self.write_fd, b"\x1b[")
        self.later(b"<65;7;", 0.06)     # later than the wait for a single ESC
        self.later(b"9M", 0.13)
        self.assertEqual(board.read_key_or_mouse(self.read_fd, board.InputBuffer()), ("mouse", (65, 7, 9, "M")))

    @unittest.skipIf(sys.platform == "win32", "select on POSIX pipes")
    def test_an_unfinished_sequence_is_given_up_after_the_deadline(self):
        os.write(self.write_fd, b"\x1b[<0;1")
        started = time.monotonic()
        self.assertEqual(board.read_key_or_mouse(self.read_fd, board.InputBuffer()), ("key", "ESC[<0;1"))
        self.assertGreaterEqual(time.monotonic() - started, board.SEQUENCE_WAIT_S * 0.8)

    def test_closed_terminal_is_end_of_input(self):
        os.close(self.write_fd)
        self.assertEqual(board.read_key_or_mouse(self.read_fd, board.InputBuffer()), ("eof", None))


LIVE_NOW = time.time()


def live_view(name="builder", **fields):
    base = {"block_id": "block:" + name, "name": name, "agent": "claude", "status": "working", "blocked_kind": "",
            "started": LIVE_NOW - 125, "quiet_s": 3.0, "activity": ("text", "Run the tests"), "tools": 4,
            "steps": None, "context_percent": 40.0}
    return dict(base, **fields)


def live_of(*views):
    return {"workers": list(views), "now": LIVE_NOW}


class LiveTest(BoardCase):
    """The live line of a worker under its ⟳ item, the LIVE section and what must stay as it was."""
    TEXT = "## Today\n- [ ] ⟳ Build it (builder)\n- [ ] Later task\n\n## Next\n- [ ] other\n"

    def entries(self, text=TEXT):
        return board.parse(self.board(text))[0]

    def paint(self, text=TEXT, live=None, size=(70, 14), **kwargs):
        out = io.StringIO()
        state = board.paint(self.board(text), size=size, out=out, live=live, **kwargs)
        return state, out.getvalue()

    def rows(self, output):
        return [board.ANSI.sub("", row) for row in output.replace("\x1b[?2026h", "").replace("\x1b[?2026l", "")
                .split("\r\n")]

    def test_the_line_sits_under_the_item_and_changes_no_count(self):
        plain_lines, plain_open = board.render_lines(self.entries(), 40)
        lines, open_count = board.render_lines(self.entries(), 40, live=live_of(live_view()))
        self.assertEqual(open_count, plain_open)
        self.assertEqual([line[0] for line in lines if line[0] == "progress"], ["progress"])
        shown = [(line[0] if line[0] in ("item", "progress") else "", board.ANSI.sub("", line[1]), line[2])
                 for line in lines]
        self.assertEqual(shown[1:4], [("item", "⟳ Build it (builder)", 0),
                                      ("progress", "  ↳ Run the tests · 4× · 2m · 40%", 0),
                                      ("item", "□ Later task", 1)])
        without = [line for line in lines if line[0] != "progress"]
        self.assertEqual(without, plain_lines)     # nothing else moved or changed

    def test_nested_items_and_wrapped_items_keep_the_line_below_the_last_row(self):
        text = "## A\n- [ ] ⟳ " + "word " * 12 + "(builder)\n  - [ ] ⟳ child (helper)\n"
        lines, _ = board.render_lines(self.entries(text), 24, live=live_of(live_view(), live_view("helper")))
        kinds = [(line[0] if line[0] in ("item", "progress") else "", line[2]) for line in lines]
        first = [kind for kind in kinds if kind[1] == 0]
        self.assertEqual(first[-1], ("progress", 0))
        self.assertGreater(len(first), 2)
        child = next(line for line in lines if line[0] == "progress" and line[2] == 1)
        self.assertTrue(board.ANSI.sub("", child[1]).startswith("    ↳ "))      # indented like its item

    def test_only_active_open_items_get_a_line(self):
        text = "## A\n- [x] ⟳ done (builder)\n- [?] ⟳ question (builder)\n- [ ] plain (builder)\n"
        lines, _ = board.render_lines(self.entries(text), 40, live=live_of(live_view()))
        self.assertEqual([line for line in lines if line[0] == "progress" and line[2] is not None], [])   # no item
        self.assertEqual(board.ANSI.sub("", lines[0][1]), "LIVE")      # the worker has no place but LIVE

    def test_the_click_map_and_the_selection_ignore_live_lines(self):
        state, output = self.paint(live=live_of(live_view()), selected_id=0)
        hits = state["hit_map"]
        self.assertEqual(sorted(set(hits.values())), [0, 1, 2])
        self.assertEqual(len(hits), 3)                       # one screen line per item, none for the live line
        rows = self.rows(output)
        live_row = next(index for index, row in enumerate(rows) if "↳" in row)
        self.assertNotIn((live_row + 1, 0), hits)            # screen lines are counted from 1
        self.assertNotIn(board.SELECTED, output.split("\r\n")[live_row])
        self.assertIn(board.SELECTED, output.split("\r\n")[live_row - 1])
        self.assertEqual(state["item_rows"][0][2] - state["item_rows"][0][1], 1)   # the item owns its live row
        ui = board.new_ui(self.board())
        ui["selected_id"] = 1
        event = ("mouse", (0, 8, live_row + 1, "M"))
        board.handle_event(ui, state, event)                 # a click on the live line is a click on nothing
        self.assertIsNone(ui["selected_id"])

    def test_keys_and_ticks_work_as_before(self):
        path = self.board()
        state, _ = self.paint(live=live_of(live_view()))
        ui = board.new_ui(path)
        board.handle_event(ui, state, ("key", "j"))
        self.assertEqual(ui["selected_id"], 0)
        board.handle_event(ui, state, ("key", "j"))
        self.assertEqual(ui["selected_id"], 1)
        board.handle_event(ui, state, ("key", " "))
        self.assertIn("- [x] Later task", self.read(path))

    def test_the_line_stays_with_its_item_in_view_and_in_a_column(self):
        lines, _ = board.render_lines(self.entries("## A\n- [ ] one\n- [ ] ⟳ two (builder)\n- [ ] three\n"), 40,
                                      live=live_of(live_view()))
        section = board.split_sections(lines)[0]
        for body_rows in (2, 3, 4):                           # whatever height the column aims for
            columns = board.distribute_sections([section, section], 2, body_rows, 40)
            for column in columns:
                kinds = [(line[0], line[2]) for line in column]
                if ("progress", 1) in kinds:
                    self.assertIn(("item", 1), kinds)
        layout = board.compute_layout(self.entries("## A\n- [ ] one\n- [ ] ⟳ two (builder)\n- [ ] three\n"), 50, 6,
                                      live=live_of(live_view()))
        _, first, last = layout["item_rows"][1]
        self.assertEqual(last, first + 1)
        for offset in range(layout["max_scroll"] + 1):
            shown = board.reveal_offset(layout, 1, offset)
            self.assertTrue(shown <= first and last < shown + layout["body_rows"], (offset, shown))

    def test_the_live_section_lists_workers_without_an_item(self):
        live = live_of(live_view("alpha"), live_view("beta", status="blocked", blocked_kind="permission"))
        lines, open_count = board.render_lines(self.entries(), 50, live=live)
        shown = [(line[0], board.ANSI.sub("", line[1]), line[2]) for line in lines[:5]]
        self.assertEqual(shown, [(board.HEAD, "LIVE", None),
                                 ("progress", "alpha: Run the tests · 4× · 2m · 40%", None),
                                 ("progress", "beta: ! blocked (permission) · 2m", None),
                                 ("", "", None), (board.HIGHLIGHT, "TODAY", None)])   # "today" is urgent
        self.assertEqual(open_count, 3)
        state, output = self.paint(live=live)
        self.assertEqual(sorted(set(state["hit_map"].values())), [0, 1, 2])     # nothing of LIVE can be selected
        self.assertTrue(self.rows(output)[2].strip().startswith("LIVE"))

    def test_the_live_section_stands_apart_from_items_without_a_heading(self):
        lines, _ = board.render_lines(self.entries("- [ ] first\n- [ ] second\n"), 40, live=live_of(live_view("zed")))
        sections = board.split_sections(lines)
        self.assertEqual([len(section) for section in sections], [2, 2])
        self.assertEqual(board.ANSI.sub("", sections[0][0][1]), "LIVE")

    def test_workers_alone_are_shown_on_an_empty_board(self):
        state, output = self.paint("# Board\n", live=live_of(live_view("alpha")))
        rows = self.rows(output)
        self.assertTrue(any(row.strip() == "LIVE" for row in rows))
        self.assertFalse(any("No open items" in row for row in rows))

    def test_one_worker_and_one_active_item_belong_together_without_a_name(self):
        lines, _ = board.render_lines(self.entries("## A\n- [ ] ⟳ the only task\n"), 40, live=live_of(live_view("zed")))
        self.assertEqual([line[0] for line in lines], [board.HEAD, "item", "progress"])

    def test_painting_never_changes_the_board_file(self):
        path = self.board(self.TEXT)
        before = (self.read(path), os.stat(path).st_mtime_ns)
        for live in (None, live_of(live_view()), live_of(live_view("a"), live_view("b"), live_view("c"))):
            board.paint(path, size=(60, 10), out=io.StringIO(), live=live)
        self.assertEqual((self.read(path), os.stat(path).st_mtime_ns), before)

    def test_wide_and_narrow_panes(self):
        steps = [("Look", "done"), ("Plan", "done"), ("Build it", "active"), ("Test", "pending")]
        live = live_of(live_view(steps=steps))
        _, wide = self.paint(live=live, size=(120, 12))
        self.assertTrue(any(row.strip() == "↳ ██▓░ 2/4 · Build it · 2m · 40%" for row in self.rows(wide)))
        _, narrow = self.paint(live=live, size=(34, 12))
        rows = self.rows(narrow)
        self.assertTrue(any(row.strip().startswith("↳ 2/4") for row in rows), rows)
        self.assertFalse(any("█" in row or "▓" in row for row in rows))
        for size in ((120, 12), (60, 12), (34, 12), (20, 12)):
            _, output = self.paint(live=live_of(live_view(steps=steps), live_view("zed")), size=size)
            for row in self.rows(output):
                self.assertLessEqual(board.width(row), size[0], (size, row))

    def test_activity_without_a_step_list(self):
        _, output = self.paint(live=live_of(live_view(activity=("edit", "board.py"), tools=14)), size=(90, 12))
        self.assertTrue(any(row.strip() == "↳ edit board.py · 14× · 2m · 40%" for row in self.rows(output)))
        self.assertNotIn("█", output)

    def test_quiet_and_blocked_are_red(self):
        for fields in ({"quiet_s": 200.0}, {"status": "blocked", "blocked_kind": "permission"}):
            lines, _ = board.render_lines(self.entries(), 60, live=live_of(live_view(**fields)))
            raw = next(line[1] for line in lines if line[0] == "progress")
            self.assertIn(board.HIGHLIGHT, raw)

    def test_german_labels_in_the_view(self):
        self.german()
        _, output = self.paint(live=live_of(live_view("zed", status="done"), live_view(quiet_s=300.0)), size=(90, 12))
        rows = self.rows(output)
        self.assertTrue(any("zed: ✓ fertig" in row for row in rows), rows)
        self.assertTrue(any("⚠ ruhig 5m" in row for row in rows), rows)

    def test_paint_without_live_is_what_it_was(self):
        _, with_none = self.paint(live=None)
        _, with_empty = self.paint(live={"workers": [], "now": LIVE_NOW})
        self.assertEqual(with_none, with_empty)
        self.assertNotIn("↳", with_none)


class LiveRefreshTest(BoardCase):
    """What the TUI loop does about workers: only inside a run, only marks the view when the display changed."""

    def run_folder(self, workers=(), age=0.0):
        bus = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(bus, ".runtime"), exist_ok=True)
        self.write(os.path.join(bus, ".session.json"), "{}")
        path = self.write(os.path.join(bus, "board.md"), "## A\n- [ ] ⟳ task of builder\n")
        registry = {w["block_id"]: {"name": w["name"], "agent": "claude", "created_at": LIVE_NOW - 30,
                                    "last_prompt_at": LIVE_NOW - 30} for w in workers}
        self.write(os.path.join(bus, ".runtime", "workers.json"), json.dumps(registry))
        self.write(os.path.join(bus, ".runtime", host_rex.SNAPSHOT_NAME),
                   json.dumps({"written_at": LIVE_NOW - age, "workers": list(workers)}))
        return path

    def worker(self, status="working", name="builder", **extra):
        return dict({"block_id": "block:" + name, "name": name, "agent": "claude", "agent_status": status,
                     "blocked_kind": "", "updated_at": "", "context_percent": 40.0}, **extra)

    def test_solo_board_follows_manifest_without_reopening(self):
        path = self.run_folder([self.worker()])
        bus = os.path.dirname(path)
        runs.write_manifest(bus, {"mode": "solo", "created_ts": LIVE_NOW - 300})
        ui, box = board.new_ui(path), {}
        with mock.patch.object(progress, "WorkerTracker", side_effect=AssertionError):
            self.assertTrue(board.refresh_live(ui, box, LIVE_NOW))
            self.assertIsNone(ui["live"])
            self.assertIsNotNone(ui["timing"])
            output = io.StringIO()
            board.repaint(ui, size=(90, 20), out=output)
            self.assertIn("Solo", output.getvalue())
        runs.update_manifest(bus, mode="team")
        self.assertTrue(board.refresh_live(ui, box, LIVE_NOW))
        self.assertFalse(ui["solo"])
        self.assertEqual(ui["live"]["workers"][0]["name"], "builder")

    def test_a_board_outside_a_run_does_nothing(self):
        ui, box = board.new_ui(self.board("## A\n- [ ] ⟳ one\n", "TODO.md")), {}
        ui["dirty"] = False
        with mock.patch.object(progress.WorkerTracker, "poll") as poll:
            self.assertFalse(board.refresh_live(ui, box, LIVE_NOW))
        poll.assert_not_called()
        self.assertEqual((ui["live"], ui["dirty"], box.get("tracker")), (None, False, None))

    def test_the_view_is_marked_only_when_the_display_changed(self):
        path = self.run_folder([self.worker()])
        ui, box = board.new_ui(path), {}
        ui["dirty"] = False
        self.assertTrue(board.refresh_live(ui, box, LIVE_NOW))
        self.assertEqual([w["name"] for w in ui["live"]["workers"]], ["builder"])
        self.assertTrue(ui["dirty"])
        ui["dirty"] = False
        self.assertFalse(board.refresh_live(ui, box, LIVE_NOW + 3))      # three seconds: the same 30 second step
        self.assertFalse(ui["dirty"])
        self.assertEqual(ui["live"]["now"], LIVE_NOW + 3)               # but the clock of the display moves on
        self.run_folder([self.worker(status="blocked", blocked_kind="permission")])
        self.assertTrue(board.refresh_live(ui, box, LIVE_NOW + 4))
        self.assertTrue(ui["dirty"])

    def test_what_a_narrow_column_leaves_out_causes_no_repaint_but_a_name_in_live_does(self):
        path = self.run_folder([self.worker()])
        ui, box = board.new_ui(path), {}
        narrow, wide = (24, 10), (120, 10)       # 22 and 118 columns: the tool count only fits in the wide one
        for size, repaint in ((narrow, False), (wide, True)):
            box.clear()
            ui.update(live_sig=None, dirty=False)
            with mock.patch.object(progress.WorkerTracker, "poll",
                                   side_effect=[[live_view(tools=3)], [live_view(tools=4)]]):
                self.assertTrue(board.refresh_live(ui, box, LIVE_NOW, size=size))
                ui["dirty"] = False
                self.assertEqual(board.refresh_live(ui, box, LIVE_NOW, size=size), repaint, size)
                self.assertEqual(ui["dirty"], repaint, size)
        both = [live_view("alpha"), live_view("beta")]                  # no 1:1 pairing: both go to LIVE
        box.clear()
        ui.update(live_sig=None, dirty=False)
        with mock.patch.object(progress.WorkerTracker, "poll",
                               side_effect=[both, both, [live_view("alpha"), live_view("gamma")]]):
            board.refresh_live(ui, box, LIVE_NOW, size=wide)
            ui["dirty"] = False
            self.assertFalse(board.refresh_live(ui, box, LIVE_NOW, size=wide))
            self.assertTrue(board.refresh_live(ui, box, LIVE_NOW, size=wide))      # beta is gamma now
            self.assertTrue(ui["dirty"])

    def test_the_signature_is_the_drawn_lines_and_their_place(self):
        ui = board.new_ui(self.board("## A\n- [ ] ⟳ Build it (builder)\n- [ ] ⟳ Fix it (fixer)\n"))
        sig = board.live_signature(ui, [live_view("builder"), live_view("fixer")], LIVE_NOW, (120, 10))
        self.assertEqual([entry[2] for entry in sig], [0, 1])                   # the item each line belongs to
        swapped = board.live_signature(ui, [live_view("fixer", activity=("text", "Run the tests")),
                                            live_view("builder", activity=("text", "Run the tests"))],
                                       LIVE_NOW, (120, 10))
        self.assertEqual(swapped, sig)                                           # the same lines, in the same places
        self.assertNotEqual(board.live_signature(ui, [live_view("builder", activity=("read", "a.py")),
                                                      live_view("fixer")], LIVE_NOW, (120, 10)), sig)
        self.assertEqual(board.live_signature(ui, [], LIVE_NOW, (120, 10)), ())

    def test_the_last_worker_going_away_clears_the_live_part(self):
        path = self.run_folder([self.worker()])
        ui, box = board.new_ui(path), {}
        board.refresh_live(ui, box, LIVE_NOW)
        self.run_folder([])
        ui["dirty"] = False
        self.assertTrue(board.refresh_live(ui, box, LIVE_NOW + 1))
        self.assertEqual((ui["live"], ui["dirty"]), (None, True))

    def test_another_run_gets_a_tracker_of_its_own(self):
        path = self.run_folder([self.worker()])
        ui, box = board.new_ui(path), {}
        board.refresh_live(ui, box, LIVE_NOW)
        first = box["tracker"]
        ui["path"] = self.board("## A\n- [ ] one\n", "TODO.md")
        board.refresh_live(ui, box, LIVE_NOW + 1)
        self.assertIsNone(box["tracker"])
        self.assertIsNone(ui["live"])
        ui["path"] = path
        board.refresh_live(ui, box, LIVE_NOW + 2)
        self.assertIsNot(box["tracker"], first)

    def test_a_failing_poll_never_breaks_the_board(self):
        path = self.run_folder([self.worker()])
        ui, box = board.new_ui(path), {}
        with mock.patch.object(progress.WorkerTracker, "poll", side_effect=RuntimeError("boom")):
            self.assertFalse(board.refresh_live(ui, box, LIVE_NOW))
        self.assertIsNone(ui["live"])
        self.assertEqual(self.read(path), "## A\n- [ ] ⟳ task of builder\n")

    def test_the_repaint_draws_the_live_part(self):
        path = self.run_folder([self.worker(context_percent=None)])
        ui, box = board.new_ui(path), {}
        board.refresh_live(ui, box, LIVE_NOW)
        out = io.StringIO()
        board.repaint(ui, size=(80, 10), out=out)
        self.assertIn("  ↳ starting… · 30s", board.ANSI.sub("", out.getvalue()))
        self.assertFalse(ui["dirty"])



class EventTest(BoardCase):
    TEXT = "## A\n- [ ] a1\n- [?] a2\n- [ ] a3\n\n## B\n- [ ] b1\n- [ ] b2\n"

    def setUp(self):
        super().setUp()
        self.path = self.board(self.TEXT)
        self.ui = board.new_ui(self.path)
        self.state = self.draw()

    def draw(self):
        self.state = board.repaint(self.ui, size=(100, 12), out=io.StringIO())
        return self.state

    def key(self, *keys):
        result = False
        for key in keys:
            result = board.handle_event(self.ui, self.state, ("key", key))
            self.draw()
        return result

    def click(self, x, y, button=0):
        result = board.handle_event(self.ui, self.state, ("mouse", (button, x, y, "M")))
        self.draw()
        return result

    def test_selection_moves_and_clears(self):
        self.key("j")
        self.assertEqual(self.ui["selected_id"], 0)
        self.key("DOWN", "j")
        self.assertEqual(self.ui["selected_id"], 2)
        self.key("k")
        self.assertEqual(self.ui["selected_id"], 1)
        self.key("ESC")
        self.assertIsNone(self.ui["selected_id"])
        self.key("UP")
        self.assertEqual(self.ui["selected_id"], 4)   # from nothing upwards: the last item
        self.key("g")
        self.assertEqual((self.ui["selected_id"], self.ui["scroll_offset"]), (0, 0))
        self.key("END")
        self.assertEqual(self.ui["selected_id"], 4)
        self.assertTrue(self.ui["follow"]["manual"])

    def test_columns_with_h_and_l(self):
        self.key("j", "j", "l")
        self.assertEqual(self.ui["selected_id"], 4)   # a2 -> b2, the same height
        self.key("LEFT")
        self.assertEqual(self.ui["selected_id"], 1)
        self.key("ESC", "RIGHT")
        self.assertEqual(self.ui["selected_id"], 0)

    def test_space_ticks_in_the_file_and_u_takes_it_back(self):
        self.key("j", " ")
        self.assertEqual(self.read(self.path), self.TEXT.replace("- [ ] a1", "- [x] a1"))
        self.assertEqual(self.ui["flash_msg"], "✓ Checked (u = undo)")
        self.assertEqual(self.ui["selected_id"], 0)   # the next item moved into the selection
        self.assertEqual(self.state["items"][0]["text"], "a2")
        self.key("\r")                                  # a question is ticked the same way
        self.assertIn("- [x] a2", self.read(self.path))
        self.key("u")
        self.assertIn("- [?] a2", self.read(self.path))  # back to the question it was
        self.assertEqual(self.ui["flash_msg"], "↺ Undone")
        self.key("u", "u")
        self.assertEqual(self.read(self.path), self.TEXT)
        self.assertEqual(self.ui["undo_stack"], [])

    def test_x_shows_done_items_and_space_reopens_one(self):
        self.key("j", " ", "x")
        self.assertTrue(self.ui["show_done"])
        done = next(item for item in self.state["items"] if item["done"])
        self.ui["selected_id"] = done["id"]
        self.ui["selected_key"] = board.item_key(self.state["items"], done["id"])
        self.key(" ")
        self.assertEqual(self.read(self.path), self.TEXT)
        self.assertEqual(self.ui["flash_msg"], "↺ Open again")
        self.key("X")
        self.assertFalse(self.ui["show_done"])

    def test_messages_in_german(self):
        self.german()
        self.key("j", " ")
        self.assertEqual(self.ui["flash_msg"], "✓ Abgehakt (u = rückgängig)")
        self.key("u")
        self.assertEqual(self.ui["flash_msg"], "↺ Rückgängig gemacht")

    def test_tick_that_cannot_be_written_is_reported(self):
        self.key("j")
        self.write(self.path, "## A\n- [ ] something else entirely\n")
        board.handle_event(self.ui, self.state, ("key", " "))
        self.assertEqual(self.ui["flash_msg"], "✗ The file could not be changed")
        self.assertEqual(self.ui["undo_stack"], [])

    def test_tick_never_takes_back_what_somebody_else_ticked_in_between(self):
        self.key("j")                                                   # a1 is selected and shown as open
        changed = self.TEXT.replace("- [ ] a1", "- [x] a1")
        self.write(self.path, changed)                                  # an agent ticks it before the key arrives
        board.handle_event(self.ui, self.state, ("key", " "))
        self.assertEqual(self.read(self.path), changed)                 # not reopened
        self.assertEqual(self.ui["flash_msg"], "✗ Not changed: the item was changed in the meantime")
        self.assertEqual(self.ui["undo_stack"], [])
        self.assertTrue(self.ui["dirty"])                               # the view loads the file again
        self.draw()
        self.assertNotIn("a1", [item["text"] for item in self.state["items"]])

    def test_undo_never_overwrites_a_line_that_changed_under_the_lock(self):
        self.key("j", " ")
        edited = self.read(self.path).replace("- [x] a1", "- [x] a1, reworded by an agent")
        self.write(self.path, edited)
        self.key("u")
        self.assertEqual(self.read(self.path), edited)
        self.assertEqual(self.ui["flash_msg"], "✗ Not undone: the line has changed since")

    def show(self, text):
        """The view on a board with this text, drawn once."""
        self.write(self.path, text)
        self.ui = board.new_ui(self.path)
        return self.draw()

    def test_undo_never_takes_the_tick_of_an_equal_item_in_another_section(self):
        self.show("## A\n- [ ] Prüfen\n\n## B\n- [x] Prüfen\n")
        self.key("j", " ")                                              # A is ticked in the view
        self.assertEqual(self.read(self.path), "## A\n- [x] Prüfen\n\n## B\n- [x] Prüfen\n")
        edited = "## A\n- [x] Prüfen (extern präzisiert)\n\n## B\n- [x] Prüfen\n"
        self.write(self.path, edited)                                   # somebody rewords A
        self.key("u")
        self.assertEqual(self.read(self.path), edited)                  # A keeps its edit, B keeps its tick
        self.assertEqual(self.ui["flash_msg"], "✗ Not undone: the line has changed since")
        self.assertEqual(self.ui["undo_stack"], [])

    def test_tick_never_hits_an_item_whose_text_only_begins_the_same(self):
        self.show("## A\n- [ ] Angebot\n- [ ] Rechnung\n")
        self.key("j")                                                   # "Angebot" is selected
        edited = "## A\n- [ ] Angebot zurückziehen\n- [ ] Rechnung\n"
        self.write(self.path, edited)                                   # it becomes another task
        board.handle_event(self.ui, self.state, ("key", " "))
        self.assertEqual(self.read(self.path), edited)                  # still open
        self.assertEqual(self.ui["flash_msg"], "✗ The file could not be changed")
        self.assertEqual(self.ui["undo_stack"], [])

    def test_tick_never_hits_an_equal_item_of_another_section(self):
        self.show("## A\n- [ ] Prüfen\n\n## B\n- [ ] Prüfen\n")
        self.key("j")                                                   # the one in A is selected
        edited = "## A\n\n## B\n- [ ] neu\n- [ ] Prüfen\n"
        self.write(self.path, edited)                                   # A's item is gone, B's moved
        board.handle_event(self.ui, self.state, ("key", " "))
        self.assertEqual(self.read(self.path), edited)
        self.assertEqual(self.ui["undo_stack"], [])
        # Two equal items in the section the line moved in: which one was meant is open.
        self.show("## A\n- [ ] a1\n- [ ] Prüfen\n")
        self.key("j", "j")
        edited = "## A\n- [ ] Prüfen\n- [ ] a1\n- [ ] neu\n- [ ] Prüfen\n"
        self.write(self.path, edited)
        board.handle_event(self.ui, self.state, ("key", " "))
        self.assertEqual(self.read(self.path), edited)

    def test_tick_and_undo_follow_an_item_that_only_moved_down_in_its_section(self):
        self.show("## A\n- [ ] a1\n- [ ] Prüfen\n\n## B\n- [x] Prüfen\n")
        self.key("j", "j")                                              # "Prüfen" of A, line 2
        self.write(self.path, "## A\n- [ ] neu\n- [ ] a1\n- [ ] Prüfen\n\n## B\n- [x] Prüfen\n")
        board.handle_event(self.ui, self.state, ("key", " "))           # the view is one line behind
        self.assertEqual(self.read(self.path), "## A\n- [ ] neu\n- [ ] a1\n- [x] Prüfen\n\n## B\n- [x] Prüfen\n")
        self.assertEqual(self.ui["flash_msg"], "✓ Checked (u = undo)")
        self.draw()
        self.write(self.path, "## A\n- [ ] noch eins\n- [ ] neu\n- [ ] a1\n- [x] Prüfen\n\n## B\n- [x] Prüfen\n")
        self.key("u")                                                   # the line moved once more
        self.assertEqual(self.read(self.path),
                         "## A\n- [ ] noch eins\n- [ ] neu\n- [ ] a1\n- [ ] Prüfen\n\n## B\n- [x] Prüfen\n")
        self.assertEqual(self.ui["flash_msg"], "↺ Undone")

    def test_first_click_selects_second_click_ticks(self):
        row = next(line for (line, column), item in self.state["hit_map"].items() if item == 2 and column == 0)
        self.click(8, row)
        self.assertEqual(self.ui["selected_id"], 2)
        self.assertEqual(self.read(self.path), self.TEXT)
        self.click(8, row)
        self.assertIn("- [x] a3", self.read(self.path))

    def test_click_on_the_box_ticks_while_something_is_selected(self):
        rows = {item: line for (line, column), item in self.state["hit_map"].items() if column == 0}
        self.click(8, rows[0])
        self.click(2, rows[2])                    # the box column of another item
        self.assertIn("- [x] a3", self.read(self.path))
        self.assertNotIn("- [x] a1", self.read(self.path))

    def test_click_in_the_second_column_and_into_nothing(self):
        stride = self.state["colw"] + self.state["gap"]
        row = next(line for (line, column), item in self.state["hit_map"].items() if item == 3 and column == 1)
        self.click(2 + stride + 4, row)
        self.assertEqual(self.ui["selected_id"], 3)
        self.click(2 + stride + 4, 11)            # an empty line
        self.assertIsNone(self.ui["selected_id"])
        self.click(2 + self.state["colw"] + 1, row)   # the gap between the columns
        self.assertIsNone(self.ui["selected_id"])
        board.handle_event(self.ui, self.state, ("mouse", (0, 8, row, "m")))   # a release does nothing
        self.assertIsNone(self.ui["selected_id"])

    def test_wheel_and_paging_scroll_the_viewport(self):
        path = self.board("## A\n" + "".join(f"- [ ] item {n}\n" for n in range(60)), "long.md")
        self.ui = board.new_ui(path)
        self.draw()
        self.click(5, 5, button=65)
        self.assertEqual(self.ui["scroll_offset"], board.WHEEL_ROWS)
        self.assertIsNone(self.ui["selected_id"])
        self.click(5, 5, button=64)
        self.assertEqual(self.ui["scroll_offset"], 0)
        self.key("PGDN")
        self.assertEqual(self.ui["scroll_offset"], 9)
        self.key("PGUP")
        self.assertEqual(self.ui["scroll_offset"], 0)
        self.key("G")
        self.assertEqual(self.ui["scroll_offset"], self.state["max_scroll"])
        self.assertEqual(self.ui["selected_id"], 59)
        self.key("HOME")
        self.assertEqual((self.ui["scroll_offset"], self.ui["selected_id"]), (0, 0))

    def test_quit_keys_reload_and_end_of_input(self):
        for key in ("q", "Q", "\x03"):
            self.assertTrue(board.handle_event(self.ui, self.state, ("key", key)))
        self.assertTrue(board.handle_event(self.ui, self.state, ("eof", None)))
        self.ui["dirty"] = False
        self.assertFalse(board.handle_event(self.ui, self.state, ("key", "r")))
        self.assertTrue(self.ui["dirty"])
        self.assertFalse(board.handle_event(self.ui, self.state, ("key", "ESC[200~")))

    def test_e_opens_the_editor_and_reports_what_happened(self):
        calls = []
        original = board.open_in_editor
        self.addCleanup(setattr, board, "open_in_editor", original)
        for status, flash in (("background", "↗ Opened in the editor"), ("terminal", None),
                              ("none", "✗ No editor: set editor_command under [board] or $EDITOR"),
                              ("error", "✗ Editor failed: vim: gone")):
            board.open_in_editor = lambda path, handover=None, status=status: (
                calls.append((path, handover)) or (status, "vim: gone" if status == "error" else "vim"))
            self.ui.update(flash_msg=None, handover="the handover")
            board.handle_event(self.ui, self.state, ("key", "e"))
            self.assertEqual(self.ui["flash_msg"], flash, status)
            self.assertTrue(self.ui["dirty"])
        self.assertEqual(calls[0], (self.path, "the handover"))


# ---------------------------------------------------------------------------
# The editor
# ---------------------------------------------------------------------------

class EditorTest(BoardCase):
    def command(self, toml="", **env):
        self.write(self.config_file, toml)
        config._cache.clear()
        for name in ("VISUAL", "EDITOR"):
            os.environ.pop(name, None)
        os.environ.update(env)
        return board.editor_command("/b/board.md")

    def test_configured_command_with_and_without_the_placeholder(self):
        self.assertEqual(self.command('[board]\neditor_command = ["marker", "--line", "1", "{file}", "-w"]\n',
                                      EDITOR="vim"),
                         (["marker", "--line", "1", "/b/board.md", "-w"], False))
        self.assertEqual(self.command('[board]\neditor_command = ["nvim", "-R"]\n'),
                         (["nvim", "-R", "/b/board.md"], True))

    def test_visual_wins_over_editor_and_both_are_split_like_a_shell_would(self):
        self.assertEqual(self.command(VISUAL="code --wait", EDITOR="vim"), (["code", "--wait", "/b/board.md"], False))
        self.assertEqual(self.command(EDITOR="'/opt/My Editor/bin/edit it' -n"),
                         ([os.path.normpath("/opt/My Editor/bin/edit it"), "-n", "/b/board.md"], False))
        self.assertEqual(self.command(EDITOR="vim -u NONE"), (["vim", "-u", "NONE", "/b/board.md"], True))
        self.assertEqual(self.command(EDITOR="~/bin/nano")[0][0], os.path.join(self.home, "bin", "nano"))

    def test_terminal_editors_are_told_from_programs_with_a_window(self):
        for name in ("vi", "vim", "nvim", "nano", "micro", "hx", "/usr/local/bin/kak"):
            self.assertTrue(board.is_terminal_editor([name, "f"]), name)
        for name in ("code", "open", "subl", "xdg-open", "gedit", ""):
            self.assertFalse(board.is_terminal_editor([name, "f"] if name else []), name)
        self.assertTrue(board.is_terminal_editor(["emacs", "-nw", "f"]))
        self.assertTrue(board.is_terminal_editor(["emacsclient", "-t", "f"]))
        self.assertFalse(board.is_terminal_editor(["emacsclient", "f"]))
        self.assertFalse(board.is_terminal_editor(["emacs", "f"], env={"DISPLAY": ":0"}))

    @unittest.skipIf(sys.platform == "win32", "macOS open and Linux xdg-open")
    def test_system_default_when_nothing_is_set(self):
        platform = sys.platform
        self.addCleanup(setattr, sys, "platform", platform)
        sys.platform = "darwin"
        self.assertEqual(self.command(), (["open", "/b/board.md"], False))
        sys.platform = "linux"
        self.assertEqual(self.command(), (None, False))
        opener = self.fake_bin("xdg-open")
        self.assertEqual(self.command(), ([opener, "/b/board.md"], False))
        self.assertEqual(self.command(EDITOR='broken "quote'), ([opener, "/b/board.md"], False))

    def test_no_editor_application_is_built_in(self):
        # The editor comes from the configuration, the environment or the system default, never
        # from a name in the code: no `open -a <application>` and no application bundle.
        with open(board.__file__, encoding="utf-8") as handle:
            source = handle.read()
        for built_in in ('"-a"', ".app\"", ".app/", "/Applications"):
            self.assertNotIn(built_in, source)

    def test_background_editor_is_started_detached_with_the_file(self):
        path = self.board()
        marker = os.path.join(self.tmp, "opened.txt")
        script = self.fake_bin("my-editor", self.marker_script(marker, 1))
        self.command(EDITOR=script)
        self.assertEqual(board.open_in_editor(path), ("background", script))
        deadline = time.time() + 5
        while not os.path.exists(marker) and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.read(marker), path)
        while board._started and time.time() < deadline:
            time.sleep(0.02)
            board.reap()
        self.assertEqual(board._started, [])

    def test_terminal_editor_runs_inside_the_handover_and_is_waited_for(self):
        path = self.board()
        marker = os.path.join(self.tmp, "edited.txt")
        script = self.fake_bin("nano", self.marker_script(marker, 1))
        self.command(EDITOR=script)
        steps = []

        @contextlib.contextmanager
        def handover():
            steps.append("leave")
            yield
            steps.append(("back", os.path.exists(marker)))

        self.assertEqual(board.open_in_editor(path, handover=handover), ("terminal", script))
        self.assertEqual(steps, ["leave", ("back", True)])   # the editor had ended before the TUI came back
        os.unlink(marker)
        self.assertEqual(board.open_in_editor(path), ("terminal", script))
        self.assertTrue(os.path.exists(marker))

    def test_missing_program_and_no_editor_at_all(self):
        self.command(EDITOR="/does/not/exist/editor")
        status, detail = board.open_in_editor(self.board())
        self.assertEqual(status, "error")
        self.assertIn(os.path.normpath("/does/not/exist/editor"), detail)
        self.command(EDITOR="/does/not/exist/vim")
        steps = []

        @contextlib.contextmanager
        def handover():
            steps.append("leave")
            try:
                yield
            finally:
                steps.append("back")

        self.assertEqual(board.open_in_editor(self.board(), handover=handover)[0], "error")
        self.assertEqual(steps, ["leave", "back"])    # the TUI is restored also when the editor fails
        platform = sys.platform
        self.addCleanup(setattr, sys, "platform", platform)
        sys.platform = "linux"
        self.command()
        self.assertEqual(board.open_in_editor(self.board()), ("none", ""))


# ---------------------------------------------------------------------------
# State and control file of a board block
# ---------------------------------------------------------------------------

def dead_pid():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


class StateFileTest(BoardCase):
    def setUp(self):
        super().setUp()
        os.environ["REX_BLOCK"] = "block:b/1"
        self.json = os.path.join(self.state, "boards", "rex-block_b_1.json")
        self.target = os.path.join(self.state, "boards", "rex-block_b_1.target")

    def test_paths_and_permissions(self):
        self.assertEqual(board.state_file("block:b/1"), self.json)
        self.assertEqual(board.state_file("block:b/1", "target"), self.target)
        path = self.board()
        board.report_board(path)
        state = board.read_state(self.json)
        self.assertEqual((state["pid"], state["file"], state["block"]), (os.getpid(), os.path.realpath(path),
                                                                         "block:b/1"))
        self.assertIsInstance(state["updated_at"], float)
        self.assertNotIn("editing", state)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(self.json).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.json)).st_mode), 0o700)
        board.report_board(path, editing=True)
        self.assertTrue(board.read_state(self.json)["editing"])

    def test_open_folder_of_an_older_version_is_closed(self):
        os.makedirs(os.path.dirname(self.json), mode=0o755)
        os.chmod(os.path.dirname(self.json), 0o755)
        board.report_board(self.board())
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.json)).st_mode), 0o700)

    def test_nothing_is_written_outside_of_a_rex_block(self):
        del os.environ["REX_BLOCK"]
        board.report_board(self.board())
        self.assertFalse(os.path.exists(os.path.join(self.state, "boards")))
        self.assertEqual(board.poll_target(None), (None, None))

    def test_board_shows_needs_a_living_process(self):
        path = self.board()
        board.report_board(path)
        self.assertEqual(board.board_shows("block:b/1"), os.path.realpath(path))
        self.write(self.json, json.dumps({"pid": dead_pid(), "file": path}))
        self.assertIsNone(board.board_shows("block:b/1"))
        self.write(self.json, "not json")
        self.assertIsNone(board.board_shows("block:b/1"))
        self.assertIsNone(board.board_shows("block:unknown"))

    def test_forget_removes_only_the_own_files(self):
        board.report_board(self.board())
        self.write(self.target, json.dumps({"file": "/x"}))
        board.forget_board()
        self.assertEqual(os.listdir(os.path.dirname(self.json)), [])
        self.write(self.json, json.dumps({"pid": os.getpid() + 1, "file": "/x"}))
        board.forget_board()                      # the state of another process stays
        self.assertTrue(os.path.exists(self.json))

    def test_prune_removes_what_dead_boards_left_behind(self):
        board.report_board(self.board())
        folder = os.path.dirname(self.json)
        self.write(os.path.join(folder, "rex-old.json"), json.dumps({"pid": dead_pid(), "file": "/x"}))
        self.write(os.path.join(folder, "rex-old.target"), json.dumps({"file": "/y"}))
        self.write(os.path.join(folder, "default.md"), "# Board\n")
        board.prune_states()
        self.assertEqual(sorted(os.listdir(folder)), ["default.md", "rex-block_b_1.json"])

    def test_target_request_is_seen_once_per_change(self):
        self.assertEqual(board.poll_target(None), (None, None))
        self.write(self.target, json.dumps({"file": "/new/board.md"}))
        target, seen = board.poll_target(None)
        self.assertEqual(target, "/new/board.md")
        self.assertEqual(board.poll_target(seen), (None, seen))
        self.write(self.target, json.dumps({"file": ""}))
        os.utime(self.target, ns=(seen + 10 ** 9, seen + 10 ** 9))
        self.assertEqual(board.poll_target(seen)[0], None)

    def test_switch_is_confirmed_by_the_board_or_times_out(self):
        new = self.board("# B\n", "next.md")

        def board_reacts(seconds):
            board.report_board(board.read_state(self.target)["file"])

        self.assertTrue(board.request_switch("block:b/1", new, sleep=board_reacts))
        self.assertEqual(board.read_state(self.target)["file"], os.path.realpath(new))
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(self.target).st_mode), 0o600)
        os.environ["AH01_BOARD_SWITCH_TIMEOUT"] = "0.05"
        started = time.time()
        self.assertFalse(board.request_switch("block:b/1", self.board("# C\n", "other.md"),
                                              sleep=lambda seconds: time.sleep(0.01)))
        self.assertLess(time.time() - started, 1.0)

    def test_switch_timeout_from_the_environment(self):
        self.assertEqual(board.switch_timeout({}), 2.5)
        self.assertEqual(board.switch_timeout({"AH01_BOARD_SWITCH_TIMEOUT": "0.4"}), 0.4)
        self.assertEqual(board.switch_timeout({"AH01_BOARD_SWITCH_TIMEOUT": "soon"}), 2.5)


class CommandLineOfABoardTest(unittest.TestCase):
    def test_live_board_and_the_file_it_names(self):
        cases = {
            "/venv/bin/python3.12 /venv/bin/ah01 --board /runs/r1/board.md": "/runs/r1/board.md",
            "ah01 --board /with space/board.md": "/with space/board.md",
            "python -m ah01 --board notes/TODO.md": "notes/TODO.md",
            "/usr/bin/python3 /site-packages/ah01/__main__.py --board /x.md": "/x.md",
            "ah01 --lang de --board /x.md": "/x.md",
            "ah01 --lang=de --board": "",
            "/long/path/Python -B -P -E -m ah01 --board /a b": "/a b",
            "python3 -m ah01 --lang de --board /b": "/b",
            "ah01 --board": "",
        }
        for cmd, expected in cases.items():
            self.assertEqual(board.board_file_from_command(cmd), expected, cmd)

    def test_everything_else_is_no_live_board(self):
        for cmd in ("ah01 --board list", "ah01 --board --open-pane /x.md", "ah01 --board add buy milk",
                    "ah01 --board check milk", "ah01 --board --help", "ah01 --watch", "vim --board /x.md", "vim ah01 --board /x.md",
                    "claude /site/ah01/__main__.py --pty-run {}", "grep -- --board notes.txt", "", None):
            self.assertIsNone(board.board_file_from_command(cmd), cmd)


# ---------------------------------------------------------------------------
# The board block in Rex
# ---------------------------------------------------------------------------

def window(blocks, window_id="window:1"):
    """A window as `rex session inspect` reports it. blocks: [(block_id, label, [x, y, w, h])]."""
    layout = {"block_id": blocks[0][0], "rect": blocks[0][2]}
    for block in blocks[1:]:
        layout = {"split": {"before": layout, "after": {"block_id": block[0], "rect": block[2]}}}
    return {"window_id": window_id, "label": "main", "focused_block_id": blocks[0][0],
            "layers": [{"blocks": [{"block_id": b[0], "label": b[1]} for b in blocks], "layout": layout}]}


class Rex(FakeRex):
    """FakeRex that also answers the `ps` call for the command line of a board."""

    def __init__(self, answers=None, ps=""):
        super().__init__(answers)
        self.ps = ps

    def other(self, argv, **kwargs):
        return Completed(self.ps if argv[0] == "ps" else "")


CONDUCTOR = ("block:c", "ah01 · demo", [0, 0, 0.65, 1])
BOARD_RUNS = {"child": {"pid": 10, "name": "zsh"},
              "foreground": {"pid": 4711, "name": "python3.12", "script": "/venv/bin/ah01"}}
SHELL = {"child": {"pid": 10, "name": "zsh"}, "foreground": {"pid": 10, "name": "zsh"}}


class PaneCase(BoardCase):
    def setUp(self):
        super().setUp()
        self.file = self.board()
        self.ctx = {"host": "rex", "session_id": "session:1", "window_id": "window:1", "block_id": "block:c",
                    "bus_dir": None}
        self.err = io.StringIO()
        self.slept = []

    def rex(self, blocks, extra=None, ps=""):
        answers = {("session", "inspect", "session:1"): {"windows": [window(blocks)]},
                   ("split",): {"block_ids": ["block:new"]}, ("block", "close"): ""}
        answers.update(extra or {})
        self.fake = Rex(answers, ps=ps)
        return self.fake

    def open(self, fake, toggle=False, file=None, sleep=None, ctx=None):
        def default_sleep(seconds):
            self.slept.append(seconds)
            time.sleep(0.005)

        host = host_rex.RexHost(env=os.environ, run=fake, sleep=sleep or default_sleep)
        return board.open_or_toggle_pane_rex(toggle=toggle, explicit_file=file or self.file, launcher="/venv/bin/ah01",
                                             host=host, ctx=ctx or self.ctx, err=self.err)

    def shows(self, block, file, pid=None, **extra):
        """Writes the state file a board in `block` would write."""
        self.write(board.state_file(block), json.dumps(dict({"pid": pid or os.getpid(), "file": file}, **extra)))

    def splits(self):
        return self.fake.sent("split")

    def closes(self):
        return [argv[-1] for argv in self.fake.sent("block", "close")]


class BoardProgramTest(PaneCase):
    def test_board_program_reads_the_foreground(self):
        host = host_rex.RexHost(env=os.environ, run=self.rex([CONDUCTOR], {
            ("block", "call", "block:1", "process"): BOARD_RUNS,
            ("block", "call", "block:2", "process"): {"foreground": {"pid": 3, "name": "python3",
                                                                     "script": "/lib/ah01/__main__.py"}},
            ("block", "call", "block:3", "process"): SHELL,
            ("block", "call", "block:4", "process"): Completed("", 1, "boom")}))
        self.assertEqual(board.board_program(host, self.ctx, "block:1"), (True, 4711))
        self.assertEqual(board.board_program(host, self.ctx, "block:2"), (True, 3))
        self.assertEqual(board.board_program(host, self.ctx, "block:3"), (False, 10))
        self.assertEqual(board.board_program(host, self.ctx, "block:4"), (None, None))


@unittest.skipIf(sys.platform == "win32", "live board requires POSIX terminal support")
class PaneTest(PaneCase):
    def test_first_board_goes_right_of_a_lone_conductor(self):
        self.assertEqual(self.open(self.rex([("block:c", "ah01 · demo", [0, 0, 1, 1])])), 0)
        self.assertEqual(self.splits(), [[
            "rex", "split", "-s", "session:1", "-b", "block:c", "--split=right", "--ratio", "35", "--focus=false",
            "--label", "board", "--json", "--", "/venv/bin/ah01", "--board", self.file]])
        self.assertEqual(self.closes(), [])
        self.assertEqual(self.err.getvalue(), "")

    def test_board_goes_above_the_workers_with_a_quarter_of_the_column(self):
        fake = self.rex([CONDUCTOR, ("block:w1", "builder", [0.65, 0, 0.35, 0.5]),
                         ("block:w2", "review", [0.65, 0.5, 0.35, 0.5])])
        self.assertEqual(self.open(fake), 0)
        argv = self.splits()[0]
        self.assertEqual(argv[argv.index("-b") + 1], "block:w1")
        self.assertIn("--split=above", argv)
        self.assertEqual(argv[argv.index("--ratio") + 1], "50")   # a quarter of the column is half of w1
        self.assertIn("--focus=false", argv)

    def test_conductor_is_found_by_its_label_when_a_worker_calls(self):
        fake = self.rex([CONDUCTOR, ("block:w1", "builder", [0.65, 0, 0.35, 1])])
        self.assertEqual(self.open(fake, ctx=dict(self.ctx, block_id="block:w1")), 0)
        argv = self.splits()[0]
        self.assertEqual((argv[argv.index("-b") + 1], argv[argv.index("--ratio") + 1]), ("block:w1", "25"))
        self.assertIn("--split=above", argv)

    def test_missing_file_is_created_before_the_block_opens(self):
        new = os.path.join(self.tmp, "fresh", "board.md")
        self.assertEqual(self.open(self.rex([CONDUCTOR]), file=new), 0)
        self.assertEqual(self.read(new), "# Board\n")

    def test_toggle_closes_an_open_board_and_opens_a_missing_one(self):
        fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])])
        self.assertEqual(self.open(fake, toggle=True), 0)
        self.assertEqual((self.closes(), self.splits()), (["block:b"], []))
        self.assertEqual(self.open(self.rex([CONDUCTOR]), toggle=True), 0)
        self.assertEqual(len(self.splits()), 1)

    def test_board_on_the_same_file_is_left_alone(self):
        self.shows("block:b", self.file)
        fake = self.rex([CONDUCTOR, ("block:b", "Board", [0.65, 0, 0.35, 1])],
                        {("block", "call", "block:b", "process"): BOARD_RUNS})
        self.assertEqual(self.open(fake), 0)
        self.assertEqual((self.splits(), self.closes()), ([], []))
        self.assertFalse(os.path.exists(board.state_file("block:b", "target")))

    def test_second_board_block_in_the_window_is_closed(self):
        self.shows("block:b", self.file)
        fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 0.5]),
                         ("block:b2", "board", [0.65, 0.5, 0.35, 0.5])],
                        {("block", "call", "block:b", "process"): BOARD_RUNS})
        self.assertEqual(self.open(fake), 0)
        self.assertEqual((self.splits(), self.closes()), ([], ["block:b2"]))

    def test_board_on_another_file_changes_it_without_a_second_block(self):
        other = self.board("# Old\n", "old.md")
        self.shows("block:b", other)
        fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])],
                        {("block", "call", "block:b", "process"): BOARD_RUNS})

        def running_board_reacts(seconds):
            self.shows("block:b", board.read_state(board.state_file("block:b", "target"))["file"])

        self.assertEqual(self.open(fake, sleep=running_board_reacts), 0)
        self.assertEqual((self.splits(), self.closes()), ([], []))
        self.assertEqual(board.board_shows("block:b"), os.path.realpath(self.file))

    def test_board_that_does_not_change_its_file_is_replaced_in_place(self):
        os.environ["AH01_BOARD_SWITCH_TIMEOUT"] = "0.05"
        self.shows("block:b", self.board("# Old\n", "old.md"))
        fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])],
                        {("block", "call", "block:b", "process"): BOARD_RUNS})
        self.assertEqual(self.open(fake), 0)
        self.assertTrue(self.slept)
        self.assertEqual(self.splits(), [[
            "rex", "split", "-s", "session:1", "-b", "block:b", "--split=above", "--focus=false", "--label",
            "board", "--json", "--", "/venv/bin/ah01", "--board", self.file]])
        self.assertEqual(self.closes(), ["block:b"])
        order = [argv[1] for argv in fake.calls if argv[1] in ("split", "block") and "call" not in argv]
        self.assertEqual(order, ["split", "block"])   # the new block exists before the old one goes

    def test_orphaned_shell_and_another_program_are_replaced(self):
        for process in (SHELL, {"foreground": {"pid": 5, "name": "vim"}}, {}):
            fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])],
                            {("block", "call", "block:b", "process"): process})
            self.assertEqual(self.open(fake), 0)
            self.assertEqual((len(self.splits()), self.closes()), (1, ["block:b"]), process)

    def test_state_of_a_dead_board_counts_for_nothing(self):
        self.shows("block:b", self.file, pid=dead_pid())
        fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])],
                        {("block", "call", "block:b", "process"): SHELL})
        self.assertEqual(self.open(fake), 0)
        self.assertEqual((len(self.splits()), self.closes()), (1, ["block:b"]))

    def test_board_without_a_state_file_is_recognised_by_its_command_line(self):
        fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])],
                        {("block", "call", "block:b", "process"): BOARD_RUNS},
                        ps=f"/venv/bin/python3.12 /venv/bin/ah01 --board {self.file}\n")
        self.assertEqual(self.open(fake), 0)
        self.assertEqual((self.splits(), self.closes()), ([], []))
        self.assertIn(["ps", "-ww", "-o", "args=", "-p", "4711"], fake.calls)
        fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])],
                        {("block", "call", "block:b", "process"): BOARD_RUNS},
                        ps="/venv/bin/python3.12 /venv/bin/ah01 --board /another/board.md\n")
        self.assertEqual(self.open(fake), 0)
        self.assertEqual((len(self.splits()), self.closes()), (1, ["block:b"]))

    def test_python_foreground_uses_full_command_or_matching_live_state(self):
        process = {"foreground": {"pid": os.getpid(), "name": "Python"}}
        for state in (False, True):
            if state:
                self.shows("block:b", self.file)
            fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])],
                            {("block", "call", "block:b", "process"): process},
                            ps="" if state else f"/long/Python -B -P -E -m ah01 --board {self.file}")
            self.assertEqual(self.open(fake), 0)
            self.assertEqual((self.splits(), self.closes()), ([], []))

    def test_failed_process_query_still_trusts_a_living_state_file(self):
        self.shows("block:b", self.file)
        fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])],
                        {("block", "call", "block:b", "process"): Completed("", 1, "boom")})
        self.assertEqual(self.open(fake), 0)
        self.assertEqual((self.splits(), self.closes()), ([], []))

    def test_replacement_is_taken_back_when_the_old_block_cannot_be_closed(self):
        def close(argv):
            return Completed("", 1, "block is locked") if argv[-1] == "block:b" else Completed("")

        fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])],
                        {("block", "call", "block:b", "process"): SHELL, ("block", "close"): close,
                         ("split",): {"block_ids": ["block:new", "block:b"]}})
        self.assertEqual(self.open(fake), 1)
        self.assertEqual(self.closes(), ["block:b", "block:new"])   # no silent second board stays behind
        self.assertIn("could not be replaced (block is locked)", self.err.getvalue())

    def test_board_with_an_open_editor_is_never_replaced(self):
        self.shows("block:b", self.board("# Old\n", "old.md"), editing=True)
        fake = self.rex([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])],
                        {("block", "call", "block:b", "process"): {"foreground": {"pid": 7, "name": "nvim"}}})
        self.assertEqual(self.open(fake), 1)
        self.assertEqual((self.splits(), self.closes()), ([], []))
        self.assertIn("has an editor open", self.err.getvalue())
        self.shows("block:b", self.file, editing=True)   # the same file: nothing to do, also while editing
        self.assertEqual(self.open(fake), 0)
        self.assertEqual((self.splits(), self.closes(), fake.sent("block", "call")), ([], [], []))

    def test_own_block_with_the_board_label_is_never_closed(self):
        fake = self.rex([("block:c", "board", [0, 0, 1, 1])],
                        {("block", "call", "block:c", "process"): BOARD_RUNS})
        self.assertEqual(self.open(fake), 1)
        self.assertEqual((self.splits(), self.closes()), ([], []))

    def test_split_without_a_block_id_and_a_failing_split_are_errors(self):
        for answer in ({"block_ids": []}, Completed("", 1, "no such block")):
            self.err = io.StringIO()
            self.assertEqual(self.open(self.rex([CONDUCTOR], {("split",): answer})), 1)
            self.assertIn("could not be opened", self.err.getvalue())

    def test_no_rex_window_is_an_error_without_any_call(self):
        fake = self.rex([CONDUCTOR])
        self.assertEqual(self.open(fake, ctx=dict(self.ctx, session_id="", window_id="")), 1)
        self.assertEqual(fake.calls, [])
        self.assertIn("No active Rex window found", self.err.getvalue())
        self.german()
        self.err = io.StringIO()
        self.open(fake, ctx=dict(self.ctx, window_id=""))
        self.assertIn("Kein aktives Rex-Fenster gefunden", self.err.getvalue())

    def test_unreadable_window_is_an_error(self):
        fake = self.rex([CONDUCTOR], {("session", "inspect", "session:1"): Completed("", 1, "server gone")})
        self.assertEqual(self.open(fake), 1)
        self.assertIn("server gone", self.err.getvalue())
        self.assertEqual(self.splits(), [])


# ---------------------------------------------------------------------------
# The command line, through the real entry point
# ---------------------------------------------------------------------------

FAKE_REX = r'''#!/bin/sh
# Fake rex for the board tests: canned answers, every call logged, nothing real is ever touched.
echo "$*" >> "$FAKE_REX_LOG"
case "$*" in
  *"session inspect"*) cat "$FAKE_REX_DIR/inspect.json" ;;
  *"block call"*"process"*) cat "$FAKE_REX_DIR/process.json" ;;
  *"block close"*) exit 0 ;;
  "split "*) echo '{"block_ids": ["block:new"]}' ;;
  *) echo "fake rex: unexpected call: $*" >&2; exit 64 ;;
esac
'''


class CommandLineTest(BoardCase):
    def setUp(self):
        super().setUp()
        self.work = os.path.realpath(os.path.join(self.tmp, "work"))  # as os.getcwd() reports it
        os.makedirs(self.work)
        self.file = os.path.join(self.work, "board.md")

    def run_board(self, *args, env=None, cwd=None):
        return self.cli("--board", *args, env=env, cwd=cwd or self.work)

    def test_help_in_english_and_german(self):
        for flag in ("--help", "-h", "help"):
            result = self.run_board(flag)
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            self.assertTrue(result.stdout.startswith("Usage: ah01 --board [FILE]"))
            for word in ("--open-pane", "--toggle-pane", "--path", "list", "add", "check", "uncheck", "edit",
                         "$AH01_BOARD_FILE", "- [?]", "⟳", "editor_command"):
                self.assertIn(word, result.stdout, word)
            self.assertIn("The view follows open items marked with ⟳. These items appear in yellow, while\n"
                          "[?] questions stay red and done items get a green tick. A legend in the header names the "
                          "marks.", result.stdout)
        german = self.cli("--lang", "de", "--board", "--help")
        self.assertTrue(german.stdout.startswith("Aufruf: ah01 --board [DATEI]"))
        self.assertIn("Rückfrage an den Nutzer", german.stdout)
        self.assertIn("Die Ansicht folgt\noffenen Punkten mit ⟳. Diese Punkte erscheinen gelb, Rückfragen mit [?] "
                      "bleiben rot, erledigte\nPunkte bekommen einen grünen Haken. Eine Legende in der Kopfzeile nennt "
                      "die Zeichen.", german.stdout)
        self.assertEqual(self.run_board("--help", env={"AH01_LANG": "de"}).stdout, german.stdout)

    def test_help_among_the_options_of_a_command_prints_help_and_changes_nothing(self):
        target = os.path.join(self.work, "named.md")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("## Today\n- [ ] milk\n")
        commands = [["add"], ["add", "-s", "Today"], ["add", "-f", target], ["check"], ["done"], ["uncheck"],
                    ["reopen"], ["check", "-f", target], ["list"], ["ls"], ["--print"], ["path"], ["--path"],
                    ["edit"], ["--edit"], ["--open-pane"], ["--toggle-pane"], []]
        for command in commands:
            for flag in ("--help", "-h"):
                argv = command + [flag]
                result = self.run_board(*argv)
                self.assertEqual((result.returncode, result.stderr), (0, ""), argv)
                self.assertTrue(result.stdout.startswith("Usage: ah01 --board [FILE]"), argv)
        for argv in (["add", "--help", "milk"], ["add", "-h", "x", "y"], ["check", "--help", "milk"],
                     ["list", "--help", target], ["list", target, "-h"]):
            result = self.run_board(*argv)
            self.assertEqual((result.returncode, result.stderr), (0, ""), argv)
            self.assertTrue(result.stdout.startswith("Usage: ah01 --board [FILE]"), argv)
        self.assertEqual(os.listdir(self.work), ["named.md"])
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "## Today\n- [ ] milk\n")

    def test_help_as_the_value_of_an_option_or_after_the_text_is_text(self):
        result = self.run_board("add", "-f", self.file, "-s", "--help", "milk")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_board("add", "-f", self.file, "buy --help later")
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(self.file, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("## --help", content)
        self.assertIn("- [ ] buy --help later", content)
        # `-f --help` takes --help as the file name, and without text that is a usage error
        self.assertEqual(self.run_board("add", "-f", "--help").returncode, 2)

    def test_help_after_double_dash_is_no_help_for_file_commands(self):
        result = self.run_board("list", "--", "--help")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Usage: ah01 --board [FILE]", result.stdout)
        self.assertNotEqual(result.stderr, "")

    def test_help_after_double_dash_is_text(self):
        for flag in ("--help", "-h"):
            result = self.run_board("add", "-f", self.file, "--", flag)
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            self.assertFalse(result.stdout.startswith("Usage: ah01 --board [FILE]"))
        with open(self.file, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("- [ ] --help", content)
        self.assertIn("- [ ] -h", content)
        self.assertEqual(self.run_board("check", "-f", self.file, "--", "--help").returncode, 0)
        listing = self.run_board("list", self.file).stdout
        self.assertNotIn("--help", listing)  # ticked off
        self.assertIn("- [ ] -h", listing)

    def test_main_help_names_the_board(self):
        text = self.cli("--help").stdout
        self.assertIn("ah01 --board [FILE] | --board --open-pane|--toggle-pane|--path [FILE]", text)
        self.assertIn("\nBoard:\n  --board [FILE]", text)
        self.assertIn("\nBoard:\n  --board [DATEI]", self.cli("--lang", "de", "--help").stdout)

    def test_add_list_check_and_uncheck_on_the_default_board(self):
        default = os.path.join(self.state, "boards", "default.md")
        self.assertEqual(self.run_board("--path").stdout.strip(), default)
        self.assertFalse(os.path.exists(default))
        added = self.run_board("add", "Write", "the", "docs")
        self.assertEqual(added.returncode, 0, added.stderr)
        self.assertEqual(added.stdout, f"✓ Added to {default}: - [ ] Write the docs\n")
        self.run_board("add", "-s", "Later", "Ship it")
        self.run_board("add", "--section=Later", "--", "-s is an option")
        self.assertEqual(self.read(default),
                         "# Board\n- [ ] Write the docs\n\n## Later\n- [ ] Ship it\n- [ ] -s is an option\n")
        listed = self.run_board("list")
        self.assertEqual(listed.stdout, f"# Board ({default})\n- [ ] Write the docs\n\n## Later\n- [ ] Ship it\n"
                                        "- [ ] -s is an option\n")
        # The section may follow the text as well, unless `--` makes everything text.
        named = os.path.join(self.tmp, "sections.md")
        self.run_board("add", "-f", named, "Text first", "-s", "Ideas")
        self.run_board("add", "-f", named, "--", "run it with", "-s", "Ideas")
        self.assertEqual(self.read(named), "# Board\n\n## Ideas\n- [ ] Text first\n- [ ] run it with -s Ideas\n")
        for alias in ("--print", "ls"):
            self.assertEqual(self.run_board(alias).stdout, listed.stdout)

        checked = self.run_board("check", "the", "DOCS")
        self.assertEqual((checked.returncode, checked.stdout), (0, "✓ checked [x]: Write the docs\n"))
        self.assertIn("- [x] Write the docs", self.read(default))
        self.assertNotIn("Write the docs", self.run_board("list").stdout)
        again = self.run_board("check", "docs")
        self.assertEqual(again.returncode, 1)
        self.assertIn("No matching item for 'docs'", again.stderr)
        reopened = self.run_board("uncheck", "docs")
        self.assertEqual((reopened.returncode, reopened.stdout), (0, "✓ reopened [ ]: Write the docs\n"))
        self.assertEqual(self.run_board("done", "ship").returncode, 0)
        self.assertEqual(self.run_board("reopen", "ship").returncode, 0)
        self.assertIn("- [ ] Ship it", self.read(default))

    def test_question_is_listed_and_checked_like_an_open_item(self):
        self.write(self.file, "## A\n- [?] Which colour?\n- [x] old\n")
        self.assertEqual(self.run_board("list").stdout, f"# Board ({self.file})\n\n## A\n- [?] Which colour?\n")
        self.assertEqual(self.run_board("check", "colour").returncode, 0)
        self.assertEqual(self.read(self.file), "## A\n- [x] Which colour?\n- [x] old\n")

    def test_file_lookup_through_the_command_line(self):
        self.write(self.file, "# Local\n")
        self.assertEqual(self.run_board("--path").stdout.strip(), self.file)
        other = os.path.join(self.tmp, "other.md")
        self.assertEqual(self.run_board("--path", other).stdout.strip(), other)
        self.assertEqual(self.run_board("path", env={"AH01_BOARD_FILE": other}).stdout.strip(), other)
        self.assertEqual(self.run_board("add", "-f", other, "into the named file").returncode, 0)
        self.assertEqual(self.read(other), "# Board\n- [ ] into the named file\n")
        self.assertEqual(self.run_board("check", "--file", other, "named").returncode, 0)
        self.assertEqual(self.read(self.file), "# Local\n")
        missing = self.run_board("list", os.path.join(self.tmp, "missing.md"))
        self.assertEqual(missing.returncode, 1)
        self.assertIn("missing.md", missing.stderr)

    def test_german_output(self):
        added = self.cli("--lang", "de", "--board", "add", "Doku schreiben", cwd=self.work)
        self.assertTrue(added.stdout.startswith("✓ Eingetragen in "))
        self.assertIn("✓ abgehakt [x]: Doku schreiben", self.run_board("check", "doku", env={"AH01_LANG": "de"}).stdout)
        self.assertIn("Kein passender Punkt", self.run_board("check", "nichts", env={"AH01_LANG": "de"}).stderr)

    def test_usage_errors(self):
        for args in (("add",), ("add", "-s", "Only a section"), ("check",), ("uncheck",), ("--path", "a", "b"),
                     ("list", "--all"), ("--unknown",), ("a.md", "b.md"), ("add", "-f")):
            result = self.run_board(*args)
            self.assertEqual(result.returncode, 2, args)
            self.assertEqual(result.stdout, "", args)
            self.assertNotIn("Traceback", result.stderr, args)
        self.assertIn("Usage: ah01 --board add [-f FILE] [-s SECTION] TEXT...", self.run_board("add").stderr)
        self.assertIn("Unknown option --unknown", self.run_board("--unknown").stderr)

    def test_a_free_conductor_prompt_never_becomes_a_board_command(self):
        # `ah01 add ...` is a prompt for a conductor, only `ah01 --board add ...` writes to the board.
        self.fake_bin("claude")
        self.write(self.config_file, 'enabled_agents = ["claude"]\n[quota]\nfetch_claude_usage = false\n')
        result = self.cli("add", "a", "feature", cwd=self.work, env={
            "AH01_DRY_RUN": "1", "REX_SESSION": "session:1", "REX_WINDOW_ID": "window:1", "REX_BLOCK": "block:1"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["initial_prompt"].endswith("add a feature"))
        self.assertFalse(os.path.exists(os.path.join(self.state, "boards")))

    def test_edit_starts_the_configured_editor(self):
        marker = os.path.join(self.tmp, "opened.txt")
        editor = self.fake_bin("my-editor", self.marker_script(marker, 2))
        self.write(self.config_file, f'[board]\neditor_command = [{json.dumps(editor)}, "--goto", "{{file}}"]\n')
        self.write(self.file, "# Local\n")
        result = self.run_board("edit", env={"EDITOR": "/does/not/exist"})
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        deadline = time.time() + 5
        while not os.path.exists(marker) and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.read(marker), self.file)
        failed = self.run_board("--edit", env={"AH01_CONFIG": os.path.join(self.tmp, "none.toml"),
                                               "EDITOR": "/does/not/exist/vim"})
        self.assertEqual(failed.returncode, 1)
        self.assertIn("Editor failed", failed.stderr)

    def rex_env(self, blocks, tree, **extra):
        fake = os.path.join(self.tmp, "fake-rex")
        self.fake_bin("rex", FAKE_REX)
        self.write(os.path.join(fake, "inspect.json"), json.dumps({
            "session_id": "session:1", "active_window_id": "window:1",
            "windows": [{"window_id": "window:1", "label": "demo", "focused_block_id": "block:c",
                         "layers": [{"blocks": blocks, "layout": tree}]}]}))
        self.write(os.path.join(fake, "process.json"), json.dumps(SHELL))
        self.log = os.path.join(fake, "calls.log")
        return dict({"REX_SESSION": "session:1", "REX_WINDOW_ID": "window:1", "REX_BLOCK": "block:c",
                     "FAKE_REX_DIR": fake, "FAKE_REX_LOG": self.log}, **extra)

    def rex_calls(self):
        with open(self.log, encoding="utf-8") as handle:
            return handle.read().splitlines()

    @unittest.skipIf(sys.platform == "win32", "live board requires POSIX terminal support")
    def test_open_pane_and_toggle_pane_against_a_fake_rex(self):
        env = self.rex_env([{"block_id": "block:c", "label": "ah01 · demo"}],
                           {"block_id": "block:c", "rect": [0, 0, 1, 1]})
        result = self.run_board("--open-pane", env=env)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        default = os.path.join(self.state, "boards", "default.md")
        calls = self.rex_calls()
        self.assertEqual(len(calls), 2)
        self.assertIn("session inspect session:1", calls[0])
        self.assertTrue(calls[1].startswith("split -s session:1 -b block:c --split=right --ratio 35 --focus=false "
                                            "--label board --json -- "), calls[1])
        self.assertTrue(calls[1].endswith(f"ah01 --board {default}"), calls[1])
        self.assertTrue(os.path.isfile(default))

        os.unlink(self.log)
        env = self.rex_env([{"block_id": "block:c", "label": "ah01 · demo"}, {"block_id": "block:b", "label": "board"}],
                           {"split": {"before": {"block_id": "block:c", "rect": [0, 0, 0.65, 1]},
                                      "after": {"block_id": "block:b", "rect": [0.65, 0, 0.35, 1]}}})
        self.assertEqual(self.run_board("--toggle-pane", env=env).returncode, 0)
        self.assertEqual([call.split()[0:2] for call in self.rex_calls()], [["session", "inspect"], ["block", "close"]])
        self.assertTrue(self.rex_calls()[1].endswith("block:b"))

        os.unlink(self.log)
        named = os.path.join(self.tmp, "named.md")
        self.assertEqual(self.run_board("--open-pane", named, env=env).returncode, 0)
        calls = self.rex_calls()                       # an orphaned shell under the label: replaced in place
        self.assertIn("split -s session:1 -b block:b --split=above --focus=false --label board", calls[2])
        self.assertTrue(calls[2].endswith(f"--board {named}"))
        self.assertTrue(calls[3].startswith("block close") and calls[3].endswith("block:b"))

    @unittest.skipIf(sys.platform == "win32", "live board requires POSIX terminal support")
    def test_open_pane_outside_of_rex_never_calls_rex(self):
        called = os.path.join(self.tmp, "rex-was-called")
        self.fake_bin("rex", f"#!/bin/sh\necho \"$*\" >> '{called}'\necho '{{}}'\n")
        for flag in ("--open-pane", "--toggle-pane"):
            result = self.run_board(flag)
            self.assertEqual(result.returncode, 1)
            self.assertIn("No active Rex window found", result.stderr)
        self.assertFalse(os.path.exists(called))    # asking could start a server that is not running
        self.assertFalse(os.path.exists(os.path.join(self.state, "boards")))

    @unittest.skipIf(sys.platform == "win32", "live board requires POSIX terminal support")
    def test_open_pane_finds_its_window_through_rex_inside_a_block(self):
        env = self.rex_env([{"block_id": "block:c", "label": "ah01 · demo"}],
                           {"block_id": "block:c", "rect": [0, 0, 1, 1]})
        del env["REX_WINDOW_ID"]          # what a plain shell block has: session and block, no window
        self.assertEqual(self.run_board("--open-pane", env=env).returncode, 0)
        calls = self.rex_calls()
        # The question about the own place carries --autostart=false: it never starts a Rex server.
        self.assertEqual(calls[0], "--autostart=false whoami --json")
        self.assertEqual([call.split()[0] for call in calls[1:]], ["session", "session", "split"])
        self.assertTrue(calls[-1].startswith("split -s session:1 -b block:c --split=right"), calls)


@unittest.skipIf(sys.platform == "win32", "requires a POSIX controlling terminal and termios")
class TerminalTest(BoardCase):
    """The TUI in a pseudo terminal of its own, started through the real entry point."""

    def start(self, path, cols=100, rows=14, **env):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        # A session of its own with the pseudo terminal as its controlling terminal: Ctrl-C and a
        # resize reach the board as signals, exactly as in a real terminal block.
        proc = subprocess.Popen([sys.executable, "-m", "ah01", "--board", path], stdin=slave, stdout=slave,
                                stderr=slave, env=self.clean_env(TERM="xterm-256color", **env), cwd=self.tmp,
                                start_new_session=True,
                                preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        os.close(slave)
        self.addCleanup(self.stop, proc, master)
        self.master, self.proc, self.seen = master, proc, ""
        return proc

    def stop(self, proc, master):
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        try:
            os.close(master)
        except OSError:
            pass

    def wait_for(self, text, timeout=10.0):
        """Reads the terminal until the plain text shows up after everything seen so far."""
        deadline = time.time() + timeout
        start = len(self.seen)
        while time.time() < deadline:
            if text in board.ANSI.sub("", self.seen[start:]):
                return True
            ready, _, _ = select.select([self.master], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(self.master, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                self.seen += chunk.decode("utf-8", errors="replace")
        self.fail(f"{text!r} did not appear. Screen:\n{board.ANSI.sub('', self.seen[start:])[-2000:]}")

    def send(self, data):
        os.write(self.master, data)

    def exit_code(self, timeout=10.0):
        """Waits for the board to end. The terminal keeps being read meanwhile: the board waits for
        its last output to be taken before it gives the terminal back."""
        deadline = time.time() + timeout
        while self.proc.poll() is None and time.time() < deadline:
            self.drain(0.05)
        self.drain(0.3)
        return self.proc.poll()

    def drain(self, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            ready, _, _ = select.select([self.master], [], [], 0.02)
            if not ready:
                continue
            try:
                chunk = os.read(self.master, 65536)
            except OSError:
                break
            if not chunk:
                break
            self.seen += chunk.decode("utf-8", errors="replace")

    def test_keys_tick_an_item_and_q_restores_the_terminal(self):
        path = self.board("## Today\n- [ ] first\n- [?] second\n")
        self.start(path)
        self.wait_for("board · 2 open")
        self.assertIn("\x1b[?1049h", self.seen)             # alternate screen
        self.assertIn("\x1b[?1000h\x1b[?1006h", self.seen)  # mouse reports
        self.assertIn("\x1b]0;board\x07", self.seen)        # title of the block
        self.send(b"j")
        self.wait_for("▸ first")
        self.send(b" ")
        self.wait_for("board · 1 open")
        self.assertEqual(self.read(path), "## Today\n- [x] first\n- [?] second\n")
        self.send(b"u")
        self.wait_for("board · 2 open")
        self.assertEqual(self.read(path), "## Today\n- [ ] first\n- [?] second\n")
        self.send(b"q")
        self.assertEqual(self.exit_code(), 0)
        self.assertTrue(self.seen.rstrip().endswith("\x1b[0m\x1b[?1006l\x1b[?1000l\x1b[?25h\x1b[?1049l"))

    def test_view_reloads_when_the_file_changes_and_follows_a_resize(self):
        path = self.board("## Today\n- [ ] first\n")
        self.start(path, cols=100)
        self.wait_for("board · 1 open")
        self.write(path, "## Today\n- [ ] first\n- [ ] added by an agent\n\n## Later\n- [ ] more\n")
        self.wait_for("added by an agent")
        self.assertIn("board · 3 open", board.ANSI.sub("", self.seen))
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", 14, 40, 0, 0))  # sends SIGWINCH
        started = time.time()
        self.wait_for("LATER")
        self.assertLess(time.time() - started, 0.9)     # drawn at once, not at the next one-second tick
        self.send(b"\x03")                            # Ctrl-C
        self.assertEqual(self.exit_code(), 0)
        self.assertIn("\x1b[?1049l", self.seen)

    def test_mouse_click_selects_then_ticks(self):
        path = self.board("## Today\n- [ ] first\n- [ ] second\n")
        self.start(path)
        self.wait_for("board · 2 open")
        self.send(b"\x1b[<0;8;4M\x1b[<0;8;4m")           # screen line 4: the first item
        self.wait_for("▸ first")
        self.send(b"\x1b[<0;8;4M\x1b[<0;8;4m")
        self.wait_for("board · 1 open")
        self.assertEqual(self.read(path), "## Today\n- [x] first\n- [ ] second\n")
        self.send(b"q")
        self.assertEqual(self.exit_code(), 0)

    def test_the_live_line_of_a_worker_follows_its_status_and_the_file_stays_as_it_is(self):
        bus = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(bus, ".runtime"))
        self.write(os.path.join(bus, ".session.json"), "{}")
        text = "## Today\n- [ ] ⟳ Task for alpha\n- [ ] second\n"
        path = self.write(os.path.join(bus, "board.md"), text)

        def publish(status, kind=""):
            started = time.time() - 5
            self.write(os.path.join(bus, ".runtime", "workers.json"), json.dumps(
                {"block:a": {"name": "alpha", "agent": "claude", "created_at": started, "last_prompt_at": started}}))
            self.write(os.path.join(bus, ".runtime", host_rex.SNAPSHOT_NAME), json.dumps(
                {"written_at": time.time(), "workers": [{"block_id": "block:a", "name": "alpha", "agent": "claude",
                                                         "agent_status": status, "blocked_kind": kind,
                                                         "context_percent": 41.0}]}))

        publish("working")
        self.start(path, cols=90)
        self.wait_for("↳ starting… · <10s · 41%")
        publish("blocked", "permission")
        self.wait_for("↳ ! blocked (permission)", timeout=8.0)
        self.send(b"j")                               # the selection is still the item, not the live line
        self.wait_for("▸ Task for alpha")
        self.send(b"q")
        self.assertEqual(self.exit_code(), 0)
        self.assertEqual(self.read(path), text)

    def test_running_board_reports_its_file_and_changes_it_on_request(self):
        first = self.board("## One\n- [ ] in the first file\n")
        second = self.board("## Two\n- [ ] in the second file\n", "second.md")
        proc = self.start(first, REX_BLOCK="block:b")
        self.wait_for("in the first file")
        state_file = os.path.join(self.state, "boards", "rex-block_b.json")
        state = board.read_state(state_file)
        self.assertEqual((state["pid"], state["file"]), (proc.pid, os.path.realpath(first)))
        self.assertTrue(board.request_switch("block:b", second))   # what --open-pane does for a new run
        self.wait_for("in the second file")
        self.assertEqual(board.read_state(state_file)["file"], os.path.realpath(second))
        self.send(b"q")
        self.assertEqual(self.exit_code(), 0)
        self.assertEqual(os.listdir(os.path.dirname(state_file)), [])   # state and control file are gone

    def test_terminal_editor_gets_the_terminal_and_the_board_comes_back(self):
        path = self.board("## Today\n- [ ] first\n")
        editor = self.fake_bin("nano", '#!/bin/sh\nprintf "EDITOR-RUNS\\n"\nprintf -- "- [ ] from the editor\\n" >> "$1"\n'
                                       'read answer\n')
        self.start(path, EDITOR=editor, REX_BLOCK="block:b")
        self.wait_for("board · 1 open")
        self.send(b"e")
        self.wait_for("EDITOR-RUNS")
        self.assertIn("\x1b[?1049l", self.seen)   # the board left its screen for the editor
        state_file = os.path.join(self.state, "boards", "rex-block_b.json")
        self.assertTrue(board.read_state(state_file).get("editing"))
        self.send(b"\n")                            # the editor ends
        self.wait_for("from the editor")
        self.assertIn("board · 2 open", board.ANSI.sub("", self.seen))
        self.assertFalse(board.read_state(state_file).get("editing"))
        self.send(b"q")
        self.assertEqual(self.exit_code(), 0)

    def test_terminated_board_restores_the_terminal_and_forgets_its_state(self):
        path = self.board("## Today\n- [ ] first\n")
        proc = self.start(path, REX_BLOCK="block:b")
        self.wait_for("board · 1 open")
        proc.terminate()
        self.assertEqual(self.exit_code(), 0)
        self.assertIn("\x1b[?1049l", self.seen)
        self.assertEqual(os.listdir(os.path.join(self.state, "boards")), [])


class ConfigAndCoreTest(BoardCase):
    """show_board: what a starting conductor does with the board."""

    def cfg(self, text=""):
        self.write(self.config_file, text)
        config._cache.clear()
        return config.load()

    def host(self, blocks=(CONDUCTOR,)):
        self.fake = FakeRex({("session", "inspect", "session:1"): {"windows": [window(list(blocks))]},
                             ("split",): {"block_ids": ["block:new"]}, ("block", "close"): "",
                             ("block", "call", "block:b", "process"): BOARD_RUNS})
        return host_rex.RexHost(env=os.environ, run=self.fake, sleep=lambda seconds: None)

    CTX = {"host": "rex", "session_id": "session:1", "window_id": "window:1", "block_id": "block:c", "bus_dir": None}

    @unittest.skipIf(sys.platform == "win32", "live board requires POSIX terminal support")
    def test_built_in_board_opens_by_default(self):
        path = self.board()
        self.assertTrue(core.show_board(path, self.cfg(), ctx=self.CTX, launcher="/venv/bin/ah01", host=self.host()))
        split = self.fake.sent("split")[0]
        self.assertEqual(split[-3:], ["/venv/bin/ah01", "--board", path])
        self.assertIn("--focus=false", split)
        self.assertEqual(split[split.index("--label") + 1], "board")

    def test_dry_run_auto_open_off_and_no_rex_context_do_nothing(self):
        path = self.board()
        host = self.host()
        self.assertFalse(core.show_board(path, self.cfg(), ctx=self.CTX, launcher="/x", dry=True, host=host))
        self.assertFalse(core.show_board(path, self.cfg("[board]\nauto_open = false\n"), ctx=self.CTX, host=host))
        self.assertFalse(core.show_board(path, self.cfg(), host=host))
        self.assertFalse(core.show_board(path, self.cfg(), ctx=dict(self.CTX, window_id=""), host=host))
        self.assertEqual(self.fake.calls, [])

    def test_own_viewer_replaces_the_built_in_board(self):
        path = self.board()
        marker = os.path.join(self.tmp, "viewed.txt")
        viewer = self.fake_bin("viewer", self.marker_script(marker, 1))
        host = self.host()
        cfg = self.cfg(f'[board]\nviewer_command = [{json.dumps(viewer)}, "{{file}}"]\n')
        self.assertTrue(core.show_board(path, cfg, ctx=self.CTX, launcher="/x", host=host))
        self.assertEqual(self.read(marker), path)
        self.assertEqual(self.fake.calls, [])
        os.unlink(marker)
        self.assertFalse(core.show_board(path, cfg, ctx=self.CTX, launcher="/x", dry=True, host=host))
        self.assertFalse(os.path.exists(marker))
        missing = self.cfg('[board]\nviewer_command = ["no-such-viewer-anywhere", "{file}"]\n')
        self.assertFalse(core.show_board(path, missing, ctx=self.CTX, launcher="/x", host=host))
        self.assertEqual(self.fake.calls, [])

    @unittest.skipIf(sys.platform == "win32", "live board requires POSIX terminal support")
    def test_successor_keeps_the_open_board_and_never_opens_a_second_one(self):
        path = self.board()
        self.write(board.state_file("block:b"), json.dumps({"pid": os.getpid(), "file": path}))
        host = self.host([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1]),
                          ("block:s", "", [0, 0.5, 0.65, 0.5])])
        successor = dict(self.CTX, block_id="block:s")
        self.assertTrue(core.show_board(path, self.cfg(), ctx=successor, launcher="/venv/bin/ah01", host=host))
        self.assertEqual(self.fake.sent("split"), [])
        self.assertEqual(self.fake.sent("block", "close"), [])

    @unittest.skipIf(sys.platform == "win32", "live board requires POSIX terminal support")
    def test_successor_never_reopens_a_board_the_user_closed(self):
        path = self.board()
        host = self.host([CONDUCTOR, ("block:s", "", [0, 0.5, 0.65, 0.5])])
        successor = dict(self.CTX, block_id="block:s")
        self.assertTrue(core.show_board(path, self.cfg(), ctx=successor, launcher="/x", host=host, reopen=False))
        self.assertEqual(self.fake.sent("split"), [])
        self.assertTrue(core.show_board(path, self.cfg(), ctx=successor, launcher="/x", host=host))
        self.assertEqual(len(self.fake.sent("split")), 1)   # a fresh start opens it

    @unittest.skipIf(sys.platform == "win32", "live board requires POSIX terminal support")
    def test_successor_still_replaces_a_dead_board_in_its_block(self):
        path = self.board()
        host = self.host([CONDUCTOR, ("block:b", "board", [0.65, 0, 0.35, 1])])
        self.fake.answers[("block", "call", "block:b", "process")] = SHELL
        self.assertTrue(core.show_board(path, self.cfg(), ctx=self.CTX, launcher="/x", host=host, reopen=False))
        self.assertEqual((len(self.fake.sent("split")), [c[-1] for c in self.fake.sent("block", "close")]),
                         (1, ["block:b"]))

    def test_a_failure_never_reaches_the_start(self):
        path = self.board()
        broken = FakeRex({("session", "inspect", "session:1"): RuntimeError("anything at all")})
        host = host_rex.RexHost(env=os.environ, run=broken)
        self.assertFalse(core.show_board(path, self.cfg(), ctx=self.CTX, launcher="/x", host=host))
        self.assertFalse(core.show_board(path, self.cfg(), ctx=self.CTX, launcher="/x", host=object()))


# ---------------------------------------------------------------------------
# Run time in the header: since the start and the time really worked
# ---------------------------------------------------------------------------

DAY = 86400
TIMING = {"total_s": 8 * DAY + 20 * 3600 + 31 * 60 + 5, "active_s": 3600 + 12 * 60 + 40}


class RuntimeTextTest(unittest.TestCase):
    def test_days_hours_and_minutes_never_seconds(self):
        for seconds, text in ((0, "0m"), (0.4, "0m"), (1, "<1m"), (59.9, "<1m"), (60, "1m"), (14 * 60 + 59, "14m"),
                              (3599, "59m"), (3600, "1h 00m"), (3 * 3600 + 20 * 60 + 59, "3h 20m"),
                              (DAY - 1, "23h 59m"), (DAY, "1d 0h 00m"), (DAY + 5 * 60, "1d 0h 05m"),
                              (8 * DAY + 20 * 3600 + 31 * 60 + 59, "8d 20h 31m"), (400 * DAY, "400d 0h 00m")):
            with self.subTest(seconds=seconds):
                self.assertEqual(board.runtime_text(seconds), text)
                self.assertNotRegex(text, r"\d+s")

    def test_unusable_values_count_as_zero(self):
        for value in (-1, -10 ** 9, float("nan"), float("inf"), float("-inf"), None, "12", True, False, [1],
                      10 ** 310, -10 ** 310):                                  # too large for a float: no crash
            with self.subTest(value=value):
                self.assertEqual(board.runtime_text(value), "0m")

    def test_signature_changes_once_a_minute(self):
        self.assertIsNone(board.runtime_sig(None))
        self.assertEqual(board.runtime_sig(TIMING), ("8d 20h 31m", "1h 12m"))
        self.assertEqual(board.runtime_sig({"total_s": 3600, "active_s": 61}),
                         board.runtime_sig({"total_s": 3659, "active_s": 119}))
        self.assertNotEqual(board.runtime_sig({"total_s": 3600, "active_s": 61}),
                            board.runtime_sig({"total_s": 3660, "active_s": 61}))
        self.assertEqual(board.runtime_forms(None), [])


class RuntimeHeaderTest(BoardCase):
    LONG = "## One\n" + "".join(f"- [ ] item {n}\n" for n in range(40))
    FULL = {"en": "up 8d 20h 31m · active 1h 12m", "de": "läuft 8d 20h 31m · aktiv 1h 12m"}
    COMPACT = "8d 20h 31m (1h 12m)"
    TOTAL = {"en": "up 8d 20h 31m", "de": "läuft 8d 20h 31m"}

    def header(self, path, **kwargs):
        out = io.StringIO()
        state = board.paint(path, out=out, **kwargs)
        return state, out.getvalue().split("\r\n")[0]

    def language(self, lang):
        os.environ["AH01_LANG"] = lang
        i18n.set_language(None)

    def test_full_form_sits_calmly_after_the_stand_in_both_languages(self):
        path = self.board()
        for lang, expected in (("en", " board · 4 open · updated "), ("de", " board · 4 offen · Stand ")):
            self.language(lang)
            _, row = self.header(path, size=(140, 12), timing=TIMING)
            plain = board.ANSI.sub("", row)
            self.assertIn(expected, plain)
            self.assertIn(" · " + self.FULL[lang] + "   ⟳ ", plain)                # the legend keeps its place
            self.assertIn(board.DIM + " · " + self.FULL[lang] + board.RESET, row)  # dim like the other metadata
            self.assertNotRegex(plain, r"\d+s\b")

    def test_without_timing_the_header_is_exactly_what_it_was(self):
        path, long_path = self.board(), self.board(self.LONG, "long.md")
        for lang in ("en", "de"):
            self.language(lang)
            for cols in range(20, 201):
                for kwargs in ({}, {"show_done": True}, {"selected_id": 0}, {"flash_msg": "✓ Checked"},
                               {"selected_id": 0, "show_done": True}):
                    for p in (path, long_path):
                        _, before = self.header(p, size=(cols, 12), **kwargs)
                        _, after = self.header(p, size=(cols, 12), timing=None, **kwargs)
                        self.assertEqual(before, after)
                        self.assertNotIn("8d", after)

    def test_every_width_from_40_to_200_fits_and_shrinks_in_order(self):
        """The run time never pushes out what the header shows without it (flash, key hint, [incl. done],
        scroll indicator), only the legend gives way. It is never cut, and a wider block never shows less."""
        path, long_path = self.board(), self.board(self.LONG, "long.md")
        variants = ({}, {"show_done": True}, {"selected_id": 0}, {"flash_msg": "✓ Checked (u = undo)"},
                    {"scroll_offset": 5}, {"scroll_offset": 5, "show_done": True}, {"scroll_offset": 5, "selected_id": 3},
                    {"scroll_offset": 5, "flash_msg": "↺ Undone"}, {"show_done": True, "selected_id": 0})
        for lang in ("en", "de"):
            self.language(lang)
            hint = "(Leertaste: abhaken · u: rückgängig · e: bearbeiten · Esc)" if lang == "de" \
                else "(Space: check · u: undo · e: edit · Esc)"
            keep = [hint, "[inkl. erledigt]" if lang == "de" else "[incl. done]"]
            seen_forms = set()
            for kwargs in variants:
                p = long_path if "scroll_offset" in kwargs else path
                last = None
                for cols in range(40, 201):
                    with self.subTest(lang=lang, cols=cols, **{k: str(v) for k, v in kwargs.items()}):
                        state, row = self.header(p, size=(cols, 12), timing=TIMING, **kwargs)
                        plain = board.ANSI.sub("", row)
                        before = board.ANSI.sub("", self.header(p, size=(cols, 12), **kwargs)[1])
                        self.assertLessEqual(board.width(plain), cols - 1, plain)
                        self.assertTrue(plain.startswith(before.split(" · ")[0]))
                        if state["max_scroll"]:
                            self.assertRegex(plain, r" ↕ \d+-\d+/\d+$")              # never cut
                        for part in keep + [kwargs.get("flash_msg") or hint]:
                            if part in before:
                                self.assertIn(part, plain)                              # never pushed out
                        if "⟳" in plain:
                            self.assertRegex(plain, r"(□ open|□ offen|✓ done \(x\)|✓ done|✓ erledigt \(x\)"
                                                    r"|✓ erledigt)( +↕ .*)?$")
                        rank = (0 if self.FULL[lang] in plain else 1 if self.COMPACT in plain
                                else 2 if self.TOTAL[lang] in plain else 3)
                        seen_forms.add(rank)
                        if rank != 3:
                            self.assertNotRegex(plain, r"\d+[hm][^\s)]", plain)             # never cut in a word
                        else:
                            self.assertNotIn("8d", plain)
                        if last is not None and last[1] == (hint in plain):
                            self.assertLessEqual(rank, last[0], (cols, plain))          # wider never shows less
                        last = (rank, hint in plain)
                        if cols < 45:
                            self.assertEqual(rank, 3)
            self.assertEqual(seen_forms, {0, 1, 2, 3}, lang)

    def test_rendered_headers_at_typical_widths(self):
        path = self.board()
        expected = {
            "en": {140: " · up 8d 20h 31m · active 1h 12m   ⟳ active · ? question · □ open · ✓ done (x)",
                   100: " · up 8d 20h 31m · active 1h 12m", 80: " · up 8d 20h 31m · active 1h 12m",
                   60: " · 8d 20h 31m (1h 12m)", 45: " · updated "},
            "de": {140: " · läuft 8d 20h 31m · aktiv 1h 12m   ⟳ aktiv · ? Rückfrage · □ offen · ✓ erledigt (x)",
                   120: " · läuft 8d 20h 31m · aktiv 1h 12m   ⟳ aktiv · ? Frage · □ offen",
                   100: " · läuft 8d 20h 31m · aktiv 1h 12m", 80: " · läuft 8d 20h 31m · aktiv 1h 12m",
                   60: " · 8d 20h 31m (1h 12m)", 45: " · Stand "},
        }
        for lang, rows in expected.items():
            self.language(lang)
            for cols, end in rows.items():
                _, row = self.header(path, size=(cols, 12), timing=TIMING)
                plain = board.ANSI.sub("", row)
                self.assertTrue(plain.endswith(end) or (cols == 45 and end in plain and "8d" not in plain),
                                (lang, cols, plain))
        self.language("de")
        _, row = self.header(path, size=(70, 12), timing={"total_s": 3 * 3600 + 20 * 60, "active_s": 14 * 60})
        self.assertTrue(board.ANSI.sub("", row).endswith(" · läuft 3h 20m · aktiv 14m"), row)

    def test_the_key_hint_keeps_its_place_and_the_run_time_gets_shorter(self):
        path = self.board()
        self.language("de")
        _, row = self.header(path, selected_id=0, size=(140, 12), timing=TIMING)
        plain = board.ANSI.sub("", row)
        self.assertIn(" · " + self.FULL["de"] + "  (Leertaste:", plain)
        _, row = self.header(path, selected_id=0, size=(100, 12), timing=TIMING)
        plain = board.ANSI.sub("", row)
        self.assertIn("(Leertaste: abhaken", plain)                                 # shown as without a run time
        self.assertNotIn(self.FULL["de"], plain)
        _, row = self.header(path, selected_id=0, size=(80, 12), timing=TIMING)
        plain = board.ANSI.sub("", row)
        self.assertNotIn("Leertaste", plain)                                       # too narrow for the hint
        self.assertIn(self.FULL["de"], plain)                                      # the run time shows alone

    def test_a_flash_is_never_pushed_out_by_the_run_time(self):
        path = self.board()
        _, row = self.header(path, flash_msg="✓ Checked (u = undo)", size=(140, 12), timing=TIMING)
        self.assertTrue(board.ANSI.sub("", row).endswith(self.FULL["en"] + "  ✓ Checked (u = undo)"))
        _, row = self.header(path, flash_msg="✓ Checked (u = undo)", size=(64, 12), timing=TIMING)
        plain = board.ANSI.sub("", row)
        self.assertTrue(plain.endswith("  ✓ Checked (u = undo)"), plain)
        self.assertNotIn("8d", plain)

    def test_a_narrow_run_board_never_shows_half_a_stamp(self):
        # Codex' counter-check: at 40 and 45 columns the run board showed "Stand 08." and "Stand 08.12. 1".
        long_path = self.board(self.LONG, "long.md")
        whole = {"en": r"updated (\d\d-\d\d )?\d\d:\d\d", "de": r"Stand (\d\d\.\d\d\. )?\d\d:\d\d"}
        for lang in ("en", "de"):
            self.language(lang)
            word = "Stand" if lang == "de" else "updated"
            for kwargs in ({}, {"scroll_offset": 5}, {"show_done": True}, {"selected_id": 0}):
                for cols in range(20, 201):
                    with self.subTest(lang=lang, cols=cols, **{k: str(v) for k, v in kwargs.items()}):
                        state, row = self.header(long_path, size=(cols, 12), timing=TIMING, **kwargs)
                        plain = board.ANSI.sub("", row)
                        self.assertLessEqual(board.width(plain), cols - 1, plain)
                        if word in plain:
                            self.assertRegex(plain, whole[lang] + r"(\s|$)", plain)
                        if state["max_scroll"] and cols >= 30:
                            self.assertRegex(plain, r" ↕ \d+-\d+/\d+$")
            for cols in (40, 45):
                _, row = self.header(long_path, size=(cols, 12), timing=TIMING)
                plain = board.ANSI.sub("", row)
                self.assertRegex(plain, r"^ board · 40 (open|offen)( · " + whole[lang] + r")? +↕ 1-10/\d+$", plain)
        self.language("de")
        rows = {cols: board.ANSI.sub("", self.header(long_path, size=(cols, 12), timing=TIMING)[1])
                for cols in (40, 45, 50)}
        self.assertNotIn("Stand", rows[40])                                       # nothing fits: no stamp at all
        self.assertRegex(rows[45], r" · Stand \d\d:\d\d +↕")                    # the time alone
        self.assertRegex(rows[50], r" · Stand \d\d\.\d\d\. \d\d:\d\d +↕")       # date and time

    def test_a_standalone_board_keeps_its_cut_stamp_as_before(self):
        long_path = self.board(self.LONG, "long.md")
        self.language("de")
        _, row = self.header(long_path, size=(40, 12))
        plain = board.ANSI.sub("", row)
        self.assertRegex(plain, r"^ board · 40 offen · Stand \S* ↕ 1-10/\d+$")   # as before v0.2.15
        self.assertNotRegex(plain, r"Stand \d\d:\d\d")

    def test_header_stays_two_rows(self):
        state, _ = self.header(self.board(self.LONG, "long.md"), size=(80, 12), timing=TIMING)
        self.assertEqual(board.HEADER_ROWS, 2)
        self.assertEqual(state["body_rows"], 10)


class RuntimeRefreshTest(BoardCase):
    """refresh_live keeps the run time, repaints once a minute and counts a working worker as activity."""

    def setUp(self):
        super().setUp()
        self.run_id, self.bus = runs.create_run(self.state, "demo")
        ctx = {"session_id": "session:1", "window_id": "window:1", "block_id": "block:1"}
        runs.write_manifest(self.bus, runs.new_manifest(self.run_id, "demo", "demo", None, ctx, self.tmp, "claude",
                                                        LIVE_NOW - 2 * DAY - 30))
        os.makedirs(os.path.join(self.bus, ".runtime"), exist_ok=True)
        self.path = self.write(os.path.join(self.bus, "board.md"), "## A\n- [ ] ⟳ task of builder\n")
        self.activity = runs.runtime_path(self.bus, runs.ACTIVITY_FILE)
        # builder and fixer are workers of this run; a block that workers.json does not name is not.
        self.write(runs.runtime_path(self.bus, "workers.json"),
                   json.dumps({"block:builder": {"name": "builder", "agent": "claude"},
                               "block:fixer": {"name": "fixer", "agent": "codex"}}))

    def test_timing_is_read_and_repainted_only_when_the_minute_changes(self):
        ui, box = board.new_ui(self.path), {}
        self.assertEqual((ui["timing"], ui["timing_sig"]), (None, None))
        ui["dirty"] = False
        with mock.patch.object(progress.WorkerTracker, "poll", return_value=[]):
            self.assertTrue(board.refresh_live(ui, box, LIVE_NOW))
            self.assertTrue(ui["dirty"])
            self.assertEqual(ui["timing_sig"], ("2d 0h 00m", "0m"))
            self.assertAlmostEqual(ui["timing"]["total_s"], 2 * DAY + 30)
            ui["dirty"] = False
            self.assertFalse(board.refresh_live(ui, box, LIVE_NOW + 1.5))        # the same minute: no repaint
            self.assertFalse(board.refresh_live(ui, box, LIVE_NOW + 29))
            self.assertFalse(ui["dirty"])
            self.assertTrue(board.refresh_live(ui, box, LIVE_NOW + 31))         # 2d 0h 01m
            self.assertTrue(ui["dirty"])
            self.assertEqual(ui["timing_sig"], ("2d 0h 01m", "0m"))
        self.assertFalse(os.path.exists(self.activity))                       # an idle run writes nothing
        out = io.StringIO()
        board.repaint(ui, size=(120, 10), out=out)
        self.assertIn(" · up 2d 0h 01m · active 0m", board.ANSI.sub("", out.getvalue().split("\r\n")[0]))

    def test_a_working_worker_counts_and_an_idle_or_quiet_one_does_not(self):
        ui, box = board.new_ui(self.path), {}
        for views in ([], [live_view(status="idle")], [live_view(status="done")],
                      [live_view(quiet_s=float(progress.QUIET_S))], [live_view(status="blocked")],
                      [live_view(quiet_s=None)],                                # no known sign of life: not fresh
                      [live_view("stranger", quiet_s=1.0)]):                    # not registered in this run
            with mock.patch.object(progress.WorkerTracker, "poll", return_value=views):
                board.refresh_live(ui, box, LIVE_NOW)
            self.assertFalse(os.path.exists(self.activity), views)
        with mock.patch.object(progress.WorkerTracker, "poll", return_value=[live_view(quiet_s=4.0)]):
            board.refresh_live(ui, box, LIVE_NOW)
        self.assertTrue(os.path.exists(self.activity))
        for step in range(1, 9):                                               # 8 polls, 30 seconds apart
            with mock.patch.object(progress.WorkerTracker, "poll",
                                   return_value=[live_view(status="idle"), live_view("fixer", quiet_s=5.0)]):
                board.refresh_live(ui, box, LIVE_NOW + 30 * step)
        self.assertEqual(ui["timing"]["active_s"], 240.0)
        self.assertEqual(ui["timing_sig"][1], "4m")
        with mock.patch.object(progress.WorkerTracker, "poll", return_value=[live_view(status="idle")]):
            board.refresh_live(ui, box, LIVE_NOW + 8 * 3600)                     # a night: nothing written
        self.assertEqual(runs.read_run_timing(self.bus, LIVE_NOW + 8 * 3600)["active_s"], 240.0)

    def test_an_unregistered_pane_an_unknown_quiet_time_and_an_isolated_board_never_count(self):
        # Codex' counter-check: a separate agent in the same tab, working, for minutes: 0 active seconds.
        ui, box = board.new_ui(self.path), {}
        for step in range(0, 20):
            with mock.patch.object(progress.WorkerTracker, "poll",
                                   return_value=[live_view("stranger", quiet_s=1.0),
                                                 live_view("builder", quiet_s=None)]):
                board.refresh_live(ui, box, LIVE_NOW + 15 * step)
        self.assertFalse(os.path.exists(self.activity))
        self.assertEqual(ui["timing"]["active_s"], 0.0)
        os.environ["AH01_ISOLATED"] = "1"
        for step in range(0, 4):
            with mock.patch.object(progress.WorkerTracker, "poll", return_value=[live_view(quiet_s=2.0)]):
                board.refresh_live(ui, box, LIVE_NOW + 400 + 30 * step)
        self.assertFalse(board.note_activity(self.path))
        self.assertFalse(os.path.exists(self.activity))
        with mock.patch("sys.stdout", io.StringIO()):
            os.environ["AH01_BOARD_FILE"] = self.path
            self.assertEqual(board.main(["add", "isolated change"]), 0)
        self.assertFalse(os.path.exists(self.activity))

    def test_every_moment_of_work_is_written_at_once_for_every_other_source(self):
        # The board sees work at 0 and 14 seconds, then stops polling; a single sign follows at 305: 305 s.
        ui, box = board.new_ui(self.path), {}
        for at in (0, 14):
            with mock.patch.object(progress.WorkerTracker, "poll", return_value=[live_view(quiet_s=1.0)]):
                board.refresh_live(ui, box, LIVE_NOW + at)
        stored = json.loads(self.read(self.activity))
        self.assertEqual((stored["active_seconds"], stored["last_ts"]), (14.0, LIVE_NOW + 14))
        self.assertTrue(runs.record_activity(self.bus, LIVE_NOW + 305))
        self.assertEqual(json.loads(self.read(self.activity))["active_seconds"], 305.0)
        before = os.stat(self.activity).st_mtime_ns
        with mock.patch.object(progress.WorkerTracker, "poll", return_value=[live_view(status="idle")]):
            board.refresh_live(ui, box, LIVE_NOW + 306)                           # idle: not one write
        self.assertEqual(os.stat(self.activity).st_mtime_ns, before)

    def test_an_archived_run_and_a_run_without_runtime_folder_still_show_both_times(self):
        # Codex' counter-check: after the real archive the board showed no times at all.
        runs.record_activity(self.bus, LIVE_NOW - 600)
        runs.record_activity(self.bus, LIVE_NOW - 360)
        os.environ["AH01_WORK_ROOT"] = os.path.join(self.tmp, "work")
        runs.archive(self.bus, self.state, now=LIVE_NOW - 60)
        self.assertFalse(os.path.isdir(os.path.join(self.bus, runs.RUNTIME)))
        self.assertIsNone(progress.bus_dir_for_board(self.path))                 # the workers need .runtime/
        ui, box = board.new_ui(self.path), {}
        board.refresh_live(ui, box, LIVE_NOW)
        self.assertEqual(ui["timing"], {"total_s": 2 * DAY - 30, "active_s": 240.0})
        out = io.StringIO()
        board.repaint(ui, size=(120, 10), out=out)
        self.assertIn(" · up 1d 23h 59m · active 4m", board.ANSI.sub("", out.getvalue().split("\r\n")[0]))
        _, fresh = runs.create_run(self.state, "fresh")
        ctx = {"session_id": "s", "window_id": "w", "block_id": "b"}
        runs.write_manifest(fresh, runs.new_manifest("fresh", "fresh", "fresh", None, ctx, self.tmp, "claude",
                                                     LIVE_NOW - 3600))
        ui = board.new_ui(self.write(os.path.join(fresh, "board.md"), "## A\n- [ ] one\n"))
        board.refresh_live(ui, {}, LIVE_NOW)
        self.assertEqual(ui["timing"], {"total_s": 3600.0, "active_s": 0.0})
        self.assertFalse(os.path.exists(os.path.join(fresh, runs.RUNTIME)))      # showing it writes nothing

    def test_another_file_takes_its_own_timing_and_a_board_outside_a_run_has_none(self):
        ui, box = board.new_ui(self.path), {}
        with mock.patch.object(progress.WorkerTracker, "poll", return_value=[]):
            board.refresh_live(ui, box, LIVE_NOW)
            self.assertIsNotNone(ui["timing"])
            ui["path"] = self.board("## A\n- [ ] one\n", "TODO.md")
            ui["dirty"] = False
            self.assertTrue(board.refresh_live(ui, box, LIVE_NOW + 1))
            self.assertEqual((ui["timing"], ui["timing_sig"], ui["dirty"]), (None, None, True))
        out = io.StringIO()
        board.repaint(ui, size=(120, 10), out=out)
        self.assertNotIn("up ", board.ANSI.sub("", out.getvalue().split("\r\n")[0]))

    def test_a_run_without_a_start_or_with_a_broken_manifest_shows_nothing_and_never_breaks(self):
        ui, box = board.new_ui(self.path), {}
        self.write(os.path.join(self.bus, runs.MANIFEST), "{not json")
        with mock.patch.object(progress.WorkerTracker, "poll", return_value=[]):
            board.refresh_live(ui, box, LIVE_NOW)
        self.assertIsNone(ui["timing"])
        with mock.patch.object(runs, "read_run_timing", side_effect=RuntimeError("boom")), \
                mock.patch.object(progress.WorkerTracker, "poll", return_value=[]):
            board.refresh_live(ui, box, LIVE_NOW)
        self.assertIsNone(ui["timing"])

    def test_changes_through_the_command_line_and_the_view_count(self):
        os.environ["AH01_BOARD_FILE"] = self.path
        with mock.patch("sys.stdout", io.StringIO()):
            with mock.patch.object(runs.time, "time", return_value=LIVE_NOW):
                self.assertEqual(board.main(["add", "Write the docs"]), 0)
            self.assertEqual(json.loads(self.read(self.activity))["last_ts"], LIVE_NOW)
            with mock.patch.object(runs.time, "time", return_value=LIVE_NOW + 100):
                self.assertEqual(board.main(["check", "docs"]), 0)
            with mock.patch.object(runs.time, "time", return_value=LIVE_NOW + 160):
                self.assertEqual(board.main(["uncheck", "docs"]), 0)
            with mock.patch.object(runs.time, "time", return_value=LIVE_NOW + 9000):
                self.assertEqual(board.main(["list"]), 0)                       # reading is no work
        stored = json.loads(self.read(self.activity))
        self.assertEqual((stored["active_seconds"], stored["last_ts"]), (160.0, LIVE_NOW + 160))
        ui = board.new_ui(self.path)
        state = board.paint(self.path, out=io.StringIO(), size=(80, 10))
        with mock.patch.object(runs.time, "time", return_value=LIVE_NOW + 200):
            board.handle_event(ui, state, ("key", "j"))
            board.handle_event(ui, board.paint(self.path, selected_id=0, out=io.StringIO(), size=(80, 10)),
                               ("key", " "))
        self.assertEqual(json.loads(self.read(self.activity))["active_seconds"], 200.0)
        with mock.patch.object(runs.time, "time", return_value=LIVE_NOW + 260):
            board.handle_event(ui, state, ("key", "u"))
        self.assertEqual(json.loads(self.read(self.activity))["active_seconds"], 260.0)

    def test_a_board_outside_a_run_writes_no_activity(self):
        path = self.board("## A\n- [ ] one\n", "TODO.md")
        os.environ["AH01_BOARD_FILE"] = path
        with mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(board.main(["check", "one"]), 0)
        self.assertFalse(board.note_activity(path))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(path), ".runtime")))

    def test_help_names_the_run_time(self):
        self.assertIn("how long the run has been up", board.help_text())
        os.environ["AH01_LANG"] = "de"
        i18n.set_language(None)
        self.assertIn("wie lange der Lauf schon läuft", board.help_text())


if __name__ == "__main__":
    unittest.main()
