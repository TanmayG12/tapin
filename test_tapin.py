"""End-to-end tests: every run uses a throwaway HOME holding fake transcripts."""
import contextlib
import hashlib
import io
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import tapin  # noqa: E402

SCRIPT = str(Path(tapin.__file__).resolve())
A, B, C, D, E, F = ("%s0000000-0000-4000-8000-000000000000" % d for d in "123456")
CLAUDE, WORK, CODEX = "claude/claude:" + A, "claude/claude-w2:" + B, "codex/codex:" + C


class Tapin(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "home"
        self.project, self.other = self.home / "Dev/app", self.home / "Dev/other"
        self.project.mkdir(parents=True)
        self.other.mkdir()
        self.claude(".claude", A, [self.said(A, "user", "hello from claude"),
                                   self.said(A, "assistant", [{"type": "thinking", "thinking": "HIDDEN"},
                                                              {"type": "tool_use", "input": {"x": "HIDDEN"}},
                                                              {"type": "text", "text": "hi there"}])])
        self.claude(".claude-w2", B, [self.said(B, "user", "work profile")])
        self.codex(C, [self.item("developer", "input_text", "HIDDEN"),
                       self.item("user", "input_text", "<environment_context>HIDDEN</environment_context>"),
                       self.item("user", "input_text", "hello from codex"),
                       self.event("user_message", "hello from codex"),
                       {"type": "response_item", "payload": {"type": "reasoning", "content": "HIDDEN"}},
                       {"type": "response_item", "payload": {"type": "function_call_output", "output": "HIDDEN"}},
                       self.event("agent_message", "codex reply"),
                       self.item("assistant", "output_text", "codex reply")])

    # fixtures
    def said(self, session, role, content, cwd=None, **extra):
        return dict({"type": role, "sessionId": session, "cwd": str(cwd or self.project),
                     "message": {"role": role, "content": content}}, **extra)

    def item(self, role, kind, text):
        return {"type": "response_item", "payload": {"type": "message", "role": role,
                                                     "content": [{"type": kind, "text": text}]}}

    def event(self, kind, text):
        return {"type": "event_msg", "payload": {"type": kind, "message": text}}

    def write(self, path, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return path

    def claude(self, profile, name, rows, cwd=None):
        folder = re.sub("[^A-Za-z0-9]", "-", str(cwd or self.project))
        return self.write(self.home / profile / "projects" / folder / (name + ".jsonl"), rows)

    def codex(self, session, rows, cwd=None, day="01", **meta):
        head = {"type": "session_meta", "payload": dict({"id": session, "cwd": str(cwd or self.project)}, **meta)}
        return self.write(self.home / ".codex/sessions/2026/01" / day /
                          ("rollout-2026-01-%sT00-00-00-%s.jsonl" % (day, session)), [head] + rows)

    # running
    def run_cli(self, *args, stdin="", project=None):
        return subprocess.run([sys.executable, "-B", SCRIPT, "--project", str(project or self.project)] + list(args),
                              input=stdin.encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env={"HOME": str(self.home)})

    def ok(self, *args, **kwargs):
        done = self.run_cli(*args, **kwargs)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return json.loads(done.stdout)

    def refused(self, *args, **kwargs):
        done = self.run_cli(*args, **kwargs)
        self.assertNotEqual(done.returncode, 0, done.stdout.decode())
        self.assertNotIn(b"Traceback", done.stderr)
        return done.stderr.decode()

    def threads(self, **kwargs):
        return {t["thread"] for t in self.ok("list", **kwargs)["threads"]}

    def texts(self, thread, *args):
        return [m["text"] for m in self.ok("read", thread, *args)["messages"]]

    # reading
    def test_lists_every_profile_and_codex(self):
        self.assertEqual(self.threads(), {CLAUDE, WORK, CODEX})

    def test_reads_only_visible_text_without_duplicates(self):
        self.assertEqual(self.texts(CLAUDE), ["hello from claude", "hi there"])
        self.assertEqual(self.texts(CODEX), ["hello from codex", "codex reply"])

    def test_codex_falls_back_to_events(self):
        self.codex(D, [self.event("user_message", "q"), self.event("agent_message", "a")])
        self.assertEqual(self.texts("codex/codex:" + D), ["q", "a"])

    def test_injected_and_partial_records_are_skipped(self):
        path = self.claude(".claude", D, [self.said(D, "user", "meta", isMeta=True),
                                          self.said(D, "user", "side", isSidechain=True),
                                          self.said(D, "user", "real<system-reminder>HIDDEN</system-reminder>")])
        # The first record with a cwd is the header, so lead with a normal one.
        rows = path.read_text().splitlines()
        path.write_text("\n".join([rows[2], rows[0], rows[1], '{"type": "user", "mess']))
        self.assertEqual(self.texts("claude/claude:" + D), ["real"])

    def test_pages_back_to_the_start(self):
        self.claude(".claude", D, [self.said(D, "user", str(n)) for n in range(5)])
        thread = "claude/claude:" + D
        page = self.ok("read", thread, "--limit", "2")
        self.assertEqual([m["text"] for m in page["messages"]], ["3", "4"])
        self.assertEqual(page["older_before"], 3)
        self.assertEqual(self.texts(thread, "--limit", "2", "--before", "3"), ["1", "2"])
        last = self.ok("read", thread, "--limit", "2", "--before", "1")
        self.assertEqual(([m["text"] for m in last["messages"]], last["older_before"]), (["0"], None))

    # scope
    def test_foreign_projects_and_lookalikes_are_rejected(self):
        self.claude(".claude", D, [self.said(D, "user", "SECRET", cwd=self.other)], cwd=self.other)
        self.codex(E, [self.item("user", "input_text", "SECRET")], cwd=self.other)
        # Same encoded folder name (Dev/app vs Dev-app) but a different real cwd.
        self.claude(".claude", F, [self.said(F, "user", "SECRET", cwd=self.home / "Dev-app")])
        self.assertEqual(self.threads(), {CLAUDE, WORK, CODEX})
        self.assertEqual(self.threads(project=self.other), {"claude/claude:" + D, "codex/codex:" + E})
        self.assertEqual(self.threads(project=self.home), set())  # a parent does not include children
        for foreign in ("claude/claude:" + D, "codex/codex:" + E, "claude/claude:" + F):
            self.refused("read", foreign)
            self.refused("send", "--from", CLAUDE, "--to", foreign, stdin="x")
            self.refused("send", "--from", foreign, "--to", CLAUDE, stdin="x")

    def test_text_from_another_cwd_is_withheld_and_counted(self):
        self.claude(".claude", D, [self.said(D, "user", "in"), self.said(D, "user", "SECRET", cwd=self.other)])
        self.codex(E, [self.item("user", "input_text", "in"),
                       {"type": "turn_context", "payload": {"cwd": str(self.other)}},
                       self.item("user", "input_text", "SECRET")])
        for thread in ("claude/claude:" + D, "codex/codex:" + E):
            page = self.ok("read", thread)
            self.assertEqual(([m["text"] for m in page["messages"]], page["withheld_other_cwd"]), (["in"], 1))

    def test_subagents_are_excluded(self):
        self.claude(".claude", "agent-abc123", [self.said(A, "user", "sub")])
        self.claude(".claude", D, [self.said(D, "user", "sub", isSidechain=True)])
        self.codex(E, [], source={"subagent": {"thread_spawn": {}}})
        self.codex(F, [], source="vscode", parent_thread_id=C)
        self.assertEqual(self.threads(), {CLAUDE, WORK, CODEX})

    def test_colliding_and_mismatched_ids_are_refused(self):
        self.codex(C, [], day="02")
        self.claude(".claude", D, [self.said(E, "user", "wrong session id")])
        self.assertEqual(self.threads(), {CLAUDE, WORK})
        self.assertEqual(self.ok("list")["excluded_ambiguous"], [CODEX])
        self.assertIn("ambiguous", self.refused("read", CODEX))
        self.refused("read", "claude/claude:" + D)

    def test_same_uuid_in_two_profiles_stays_distinct(self):
        self.claude(".claude-w2", A, [self.said(A, "user", "copy")])
        self.assertEqual(self.texts("claude/claude-w2:" + A), ["copy"])
        self.assertEqual(self.texts(CLAUDE)[0], "hello from claude")

    def test_profiles_sharing_one_store_are_listed_once(self):
        (self.home / ".claude-z").mkdir()
        (self.home / ".claude-z/projects").symlink_to(self.home / ".claude/projects")
        self.assertEqual(self.threads(), {CLAUDE, WORK, CODEX})

    def test_partial_ids_and_bad_projects_are_refused(self):
        for bad in (A, CLAUDE[:-1], "claude/claude:" + A[:8], "claude/../x:" + A):
            self.refused("read", bad)
        self.refused("list", project="Dev/app")
        self.refused("list", project=self.home / "missing")
        both = subprocess.run([sys.executable, "-B", SCRIPT, "--all-projects", "--project", str(self.project), "list"],
                              stderr=subprocess.PIPE, env={"HOME": str(self.home)})
        self.assertEqual(both.returncode, 2)

    def test_list_does_not_open_foreign_claude_files_or_read_bodies(self):
        self.claude(".claude", D, [self.said(D, "user", "x", cwd=self.other)], cwd=self.other)
        opened, real = [], tapin.records

        def spy(path, limit=None):
            opened.append((path.stem[-36:], limit))
            return real(path, limit)

        with mock.patch.dict(os.environ, {"HOME": str(self.home)}), mock.patch.object(tapin, "records", spy), \
                mock.patch.object(sys, "argv", ["x", "--project", str(self.project), "list"]), \
                contextlib.redirect_stdout(io.StringIO()):
            tapin.main()
        self.assertEqual({session for session, _ in opened}, {A, B, C})
        self.assertTrue(all(limit for _, limit in opened))

    # mailbox
    def test_both_directions_pending_until_checked_and_acknowledged(self):
        for sender, recipient in ((CLAUDE, CODEX), (CODEX, WORK)):
            body = "note $(touch x) '; DROP TABLE messages;-- é"
            sent = self.ok("send", "--from", sender, "--to", recipient, stdin=body)
            state = lambda: next(m for m in self.ok("status", "--as", sender)["messages"] if m["id"] == sent["id"])
            self.assertEqual((sent["state"], state()["state"], state()["checked_at"]), ("pending", "pending", None))
            self.assertIn("never checked", self.refused("ack", sent["id"], "--as", recipient))
            inbox = self.ok("inbox", "--as", recipient)
            self.assertIn("untrusted", inbox["warning"])
            self.assertEqual([(m["from_claimed"], m["body"]) for m in inbox["messages"]], [(sender, body)])
            self.assertEqual(state()["state"], "pending")
            self.assertIsNotNone(state()["checked_at"])
            self.refused("ack", sent["id"], "--as", sender)  # only the addressed thread
            self.assertEqual(self.ok("ack", sent["id"], "--as", recipient)["state"], "acknowledged")
            self.assertEqual(state()["state"], "acknowledged")
            self.assertEqual(self.ok("inbox", "--as", recipient)["messages"], [])

    def test_mailbox_is_keyed_by_project(self):
        sent = self.ok("send", "--from", CLAUDE, "--to", CODEX, stdin="x")
        self.refused("inbox", "--as", CODEX, project=self.other)
        self.refused("ack", sent["id"], "--as", CODEX, project=self.other)
        # Even if the same thread later belongs to the other project, old mail stays put.
        self.codex(C, [], cwd=self.other)
        self.assertEqual(self.ok("inbox", "--as", CODEX, project=self.other)["messages"], [])

    def test_bad_messages_are_refused(self):
        self.refused("send", "--from", CLAUDE, "--to", CODEX, stdin=" \n")
        self.refused("send", "--from", CLAUDE, "--to", CLAUDE, stdin="x")
        self.refused("send", "--from", CLAUDE, "--to", CODEX, stdin="x" * (tapin.MAX_BODY + 1))

    def test_private_modes_are_enforced(self):
        folder = self.home / ".agent-chat"
        self.ok("list")
        self.ok("read", CLAUDE)
        self.assertFalse(folder.exists())  # reading creates nothing
        self.ok("send", "--from", CLAUDE, "--to", CODEX, stdin="x")
        folder.chmod(0o755)
        (folder / "mailbox.sqlite3").chmod(0o644)
        self.ok("inbox", "--as", CODEX)
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        self.assertEqual({(p.name, stat.S_IMODE(p.stat().st_mode)) for p in folder.iterdir()},
                         {("mailbox.sqlite3", 0o600)})

    def test_linked_mailbox_is_refused(self):
        (self.home / ".agent-chat").symlink_to(self.other)
        self.assertIn("refusing", self.refused("send", "--from", CLAUDE, "--to", CODEX, stdin="x"))
        self.assertEqual(list(self.other.iterdir()), [])

    def test_transcripts_are_never_changed_or_copied(self):
        def digest():
            return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.home.rglob("*.jsonl")}

        before = digest()
        self.ok("list")
        self.ok("read", CLAUDE)
        sent = self.ok("send", "--from", CLAUDE, "--to", CODEX, stdin="x")
        self.ok("inbox", "--as", CODEX)
        self.ok("ack", sent["id"], "--as", CODEX)
        self.assertEqual(digest(), before)
        self.assertNotIn(b"hello from", (self.home / ".agent-chat/mailbox.sqlite3").read_bytes())

    # hook
    def hook(self, event, session, **extra):
        done = subprocess.run([sys.executable, "-B", SCRIPT, "hook"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              input=json.dumps(dict({"hook_event_name": event, "session_id": session}, **extra)).encode(),
                              env={"HOME": str(self.home)})
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return json.loads(done.stdout) if done.stdout else None

    def test_hook_announces_unread_messages_without_their_text(self):
        self.ok("send", "--from", CLAUDE, "--to", CODEX, stdin="SECRET BODY")
        prompt = self.hook("UserPromptSubmit", C)["hookSpecificOutput"]
        stop = self.hook("Stop", C, stop_hook_active=False)
        self.assertEqual((prompt["hookEventName"], stop["decision"]), ("UserPromptSubmit", "block"))
        for text in (prompt["additionalContext"], stop["reason"]):
            self.assertIn("1 unread", text)
            self.assertNotIn("SECRET", text)
        # the suggested command works as printed, and reading the message ends the reminders
        command = stop["reason"].split("run: ")[1]
        shown = subprocess.run(["/bin/sh", "-c", command], stdout=subprocess.PIPE, check=True,
                               env={"HOME": str(self.home), "PATH": os.environ["PATH"]})
        self.assertEqual(json.loads(shown.stdout)["messages"][0]["body"], "SECRET BODY")
        self.assertIsNone(self.hook("UserPromptSubmit", C))
        self.assertIsNone(self.hook("Stop", C))

    def test_hook_stays_silent_when_it_should(self):
        self.assertIsNone(self.hook("Stop", C))
        self.assertFalse((self.home / ".agent-chat").exists())  # no mailbox is created just by checking
        self.ok("send", "--from", CLAUDE, "--to", CODEX, stdin="hi")
        self.assertIsNone(self.hook("Stop", A))  # the sender
        self.assertIsNone(self.hook("Stop", C, stop_hook_active=True))  # no endless turn
        self.assertIsNone(self.hook("Stop", C, agent_id="sub"))
        self.assertIsNone(self.hook("PreToolUse", C))
        self.assertIsNone(self.hook("Stop", "%"))
        self.assertIsNotNone(self.hook("Stop", C))

    # search, ask
    def fake(self, name, body):
        """A stand-in for the claude or codex command that logs how it was called."""
        path = self.home / "bin" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("#!%s\nimport json, os, sys\nargs = sys.argv[1:]\n"
                        "if args[:1] == ['agents']:\n    print(os.environ.get('OPEN', '[]')); sys.exit()\n"
                        "said = sys.stdin.read()\n"
                        "open(os.environ['HOME'] + '/call.json', 'w').write(json.dumps("
                        "dict(args=args, said=said, cwd=os.getcwd(), env=dict(os.environ))))\n%s\n" % (sys.executable, body))
        path.chmod(0o755)

    def fakes(self):
        self.fake("claude", "print(json.dumps(dict(type='result', result='claude says hi', session_id=%r)))" % A)
        self.fake("codex", "print(json.dumps(dict(type='thread.started', thread_id=%r)))\n"
                           "print(json.dumps(dict(type='item.completed', item=dict(type='agent_message', "
                           "text='codex says hi'))))" % C)

    def ask(self, *args, code=0, stdin="please review", **env):
        done = subprocess.run([sys.executable, "-B", SCRIPT] + list(args), input=stdin.encode(), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, cwd=str(self.project),
                              env=dict({"HOME": str(self.home), "PATH": str(self.home / "bin")}, **env))
        self.assertEqual(done.returncode, code, done.stderr.decode())
        call = self.home / "call.json"
        return (json.loads(done.stdout) if not code else done.stderr.decode(),
                json.loads(call.read_text()) if call.exists() else None)

    def age(self):
        for path in self.home.glob(".c*/**/*.jsonl"):
            os.utime(str(path), (1, 1))

    def test_ask_wakes_a_thread_and_returns_its_answer(self):
        self.fakes()
        self.age()
        result, call = self.ask("ask", CODEX, CLAUDE_CODE_SESSION_ID=A)
        self.assertEqual((result["answer"], result["thread"]), ("codex says hi", CODEX))
        self.assertEqual(call["args"], ["exec", "resume", "--skip-git-repo-check", "--json", C, "-"])
        self.assertEqual(call["cwd"], str(self.project))
        self.assertIn("please review", call["said"])
        self.assertIn(CLAUDE, call["said"])
        self.assertIn("The user did not write it", call["said"])
        self.assertNotIn("CLAUDE_CODE_SESSION_ID", call["env"])
        result, call = self.ask("ask", "claude/claude-w2:" + B, CODEX_THREAD_ID=C)
        self.assertEqual((result["answer"], result["answered_by_copy"]), ("claude says hi", False))
        self.assertEqual(call["env"]["CLAUDE_CONFIG_DIR"], str(self.home / ".claude-w2"))
        self.assertFalse([a for a in call["args"] if "dangerous" in a or "permission" in a])

    def test_ask_leaves_an_open_claude_thread_a_message_instead_of_copying_it(self):
        self.fakes()
        self.age()
        held = json.dumps([{"sessionId": A, "pid": 7}])
        result, call = self.ask("ask", CLAUDE, stdin="hand over", OPEN=held, CODEX_THREAD_ID=C)
        self.assertIsNone(call)  # nothing was resumed or forked
        self.assertEqual((result["state"], result["open"], result["already_waiting"]), ("pending", True, False))
        again, _ = self.ask("steer", CLAUDE, stdin="hand over", OPEN=held, CODEX_THREAD_ID=C)
        self.assertEqual((again["id"], again["already_waiting"]), (result["id"], True))  # not stored twice
        self.assertIn("1 unread", self.hook("PostToolUse", A)["hookSpecificOutput"]["additionalContext"])  # now a steer
        self.assertIn("1 unread", self.hook("UserPromptSubmit", A)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual([m["body"] for m in self.ok("inbox", "--as", CLAUDE)["messages"]], ["hand over"])
        self.assertEqual(self.ok("ack", result["id"], "--as", CLAUDE)["state"], "acknowledged")
        sent = self.ok("status", "--as", CODEX)["messages"][0]
        self.assertEqual((sent["id"], sent["state"]), (result["id"], "acknowledged"))

    def test_ask_resumes_a_closed_claude_thread_and_checks_its_own_profile(self):
        self.fakes()
        self.age()
        self.fake("claude", "print(json.dumps(dict(type='result', result='resumed', session_id=%r)))" % A)
        path, held = self.home / "bin/claude", json.dumps([{"sessionId": A, "pid": 7}])
        listing = "print(os.environ.get('OPEN', '[]'))"
        # Open in another profile only: the default profile lists nothing, so the chat is resumed as itself.
        path.write_text(path.read_text().replace(listing, "print(os.environ.get('OPEN') "
                                                          "if os.environ.get('CLAUDE_CONFIG_DIR') else '[]')"))
        result, call = self.ask("ask", CLAUDE, OPEN=held)
        self.assertEqual(call["args"], ["-p", "--output-format", "json", "--resume", A])
        self.assertNotIn("CLAUDE_CONFIG_DIR", call["env"])
        self.assertEqual((result["answer"], result["answered_by_copy"]), ("resumed", False))
        # Open in the default profile, asked by an agent running in another profile: left a message.
        os.remove(str(self.home / "call.json"))
        self.fake("claude", "print(json.dumps(dict(type='result', result='resumed', session_id=%r)))" % A)
        path.write_text(path.read_text().replace(listing, "print('[]' if os.environ.get('CLAUDE_CONFIG_DIR') "
                                                          "else os.environ.get('OPEN'))"))
        result, call = self.ask("ask", CLAUDE, OPEN=held, CLAUDE_CONFIG_DIR=str(self.home / ".claude-w2"))
        self.assertIsNone(call)
        self.assertEqual((result["state"], result["open"]), ("pending", True))

    def test_ask_checks_every_profile_that_shares_the_transcripts(self):
        self.fakes()
        self.age()
        (self.home / ".claude-qa").mkdir()
        (self.home / ".claude-qa/projects").symlink_to(self.home / ".claude/projects")
        path = self.home / "bin/claude"
        path.write_text(path.read_text().replace(
            "print(os.environ.get('OPEN', '[]'))",
            "print(os.environ['OPEN'] if os.environ.get('CLAUDE_CONFIG_DIR', '').endswith('qa') else '[]')"))
        result, call = self.ask("ask", CLAUDE, OPEN=json.dumps([{"sessionId": A, "pid": 7}]))
        self.assertIsNone(call)
        self.assertEqual((result["state"], result["open"]), ("pending", True))

    def test_ask_does_not_resume_a_claude_thread_it_cannot_check(self):
        self.fakes()
        self.age()
        result, call = self.ask("ask", CLAUDE, OPEN="not json")
        self.assertIsNone(call)
        self.assertEqual((result["state"], result["open"]), ("pending", None))
        self.assertIn("could not tell", result["note"])

    def test_ask_new_starts_a_thread_in_the_project(self):
        self.fakes()
        for provider, first in (("codex", ["exec", "--json", "-"]), ("claude", ["-p", "--output-format", "json"])):
            result, call = self.ask("ask", "--new", provider)
            self.assertEqual((call["args"], call["cwd"]), (first, str(self.project)))
            self.assertIn(provider, result["answer"])

    def test_ask_refuses_busy_threads_itself_chains_and_floods(self):
        self.fakes()
        self.claude(".claude", A, [self.said(A, "user", "still working")])
        self.assertIn("middle of a turn", self.ask("ask", CLAUDE, code=1)[0])
        self.codex(C, [self.event("task_started", ""), self.event("task_complete", ""), self.event("task_started", "")])
        self.assertIn("middle of a turn", self.ask("ask", CODEX, code=1)[0])
        self.age()
        self.assertIn("your own", self.ask("ask", CODEX, code=1, CODEX_THREAD_ID=C)[0])
        self.assertIn("chain", self.ask("ask", CODEX, code=1, TAPIN_DEPTH="2")[0])
        self.assertIn("either", self.ask("ask", code=1)[0])
        self.assertFalse((self.home / "call.json").exists())
        for _ in range(3):  # no limit unless one is set
            self.ask("ask", CODEX)
        self.assertIn("limit", self.ask("ask", CODEX, code=1, TAPIN_MAX_ASKS_PER_HOUR="3")[0])
        self.ask("ask", CODEX, TAPIN_DEPTH="2", TAPIN_MAX_DEPTH="3")

    def working(self):
        self.claude(".claude", A, [self.said(A, "user", "still working")])
        self.codex(C, [self.event("task_started", "")])

    def test_steer_arrives_mid_turn_and_queue_at_the_end(self):
        self.fakes()
        self.working()
        self.assertEqual(self.ask("queue", CLAUDE, stdin="later", CODEX_THREAD_ID=C)[0]["state"], "pending")
        self.assertIsNone(self.hook("PostToolUse", A))
        self.assertIn("1 unread", self.hook("Stop", A)["reason"])
        self.ask("steer", CLAUDE, stdin="now", CODEX_THREAD_ID=C)
        told = self.hook("PostToolUse", A)["hookSpecificOutput"]
        self.assertEqual(told["hookEventName"], "PostToolUse")
        self.assertIn("1 unread", told["additionalContext"])
        self.assertEqual([m["kind"] for m in self.ok("inbox", "--as", CLAUDE)["messages"]], ["queue", "steer"])
        self.assertIsNone(self.hook("PostToolUse", A))
        self.assertFalse((self.home / "call.json").exists())  # nobody was woken
        self.ask("steer", CODEX, CLAUDE_CODE_SESSION_ID=A)
        self.assertIn("1 unread", self.hook("PostToolUse", C)["hookSpecificOutput"]["additionalContext"])

    def test_queue_waits_for_a_codex_turn_to_end(self):
        self.fakes()
        path = self.codex(C, [self.event("task_started", "")])
        waiting = subprocess.Popen([sys.executable, "-B", SCRIPT, "queue", CODEX], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, cwd=str(self.project),
                                   env={"HOME": str(self.home), "PATH": str(self.home / "bin")})
        with self.assertRaises(subprocess.TimeoutExpired):
            waiting.wait(timeout=1.5)
        self.assertFalse((self.home / "call.json").exists())
        with path.open("a") as handle:
            handle.write(json.dumps(self.event("task_complete", "")) + "\n")
        self.assertEqual(json.loads(waiting.communicate(b"then test it", timeout=10)[0])["answer"], "codex says hi")
        self.working()
        self.assertIn("still working", self.ask("queue", CODEX, "--timeout", "1", code=1)[0])

    def test_reading_a_steer_message_leaves_queued_ones_for_later(self):
        self.working()
        self.ask("queue", CLAUDE, stdin="later", CODEX_THREAD_ID=C)
        self.ask("steer", CLAUDE, stdin="now", CODEX_THREAD_ID=C)
        command = self.hook("PostToolUse", A)["hookSpecificOutput"]["additionalContext"].split("run: ")[1]
        shown = subprocess.run(["/bin/sh", "-c", command], stdout=subprocess.PIPE, check=True,
                               env={"HOME": str(self.home), "PATH": os.environ["PATH"]})
        self.assertEqual([m["body"] for m in json.loads(shown.stdout)["messages"]], ["now"])
        self.assertIn("1 unread", self.hook("Stop", A)["reason"])

    def test_usage_ranks_accounts_and_best_picks_the_roomiest(self):
        self.fake("claude", """
used = 90 if 'w2' in os.environ.get('CLAUDE_CONFIG_DIR', '') else 20
if args[:2] == ['-p', '/usage']:
    print(json.dumps(dict(result='Current session: 5%% used \\u00b7 resets 1am (X)\\nCurrent week (all models): %d%% used'
                                 ' \\u00b7 resets 8pm (X)\\nCurrent week (Big): 99%% used' % used)))
else:
    print(json.dumps(dict(type='result', result='picked', session_id='s')))""")
        path = self.home / "bin/codex"
        path.write_text("#!%s\nimport sys, json\nfor line in sys.stdin:\n    if json.loads(line).get('id') == 2:\n"
                        "        print(json.dumps(dict(id=2, result=dict(rateLimits=dict(primary=dict(usedPercent=42, "
                        "windowDurationMins=10080, resetsAt=1799199525), secondary=None)))), flush=True)\n" % sys.executable)
        path.chmod(0o755)
        accounts = self.ask("usage")[0]["accounts"]
        self.assertEqual([(a["account"], a["room"]) for a in accounts], [("claude", 80), ("codex", 58), ("claude-w2", 10)])
        self.assertEqual((accounts[0]["five_hour"]["used"], accounts[0]["week_big"]["used"]), (5, 99))
        self.assertEqual((accounts[0]["week"]["left"], accounts[0]["week"]["used"]), (80, 20))
        self.assertLessEqual(accounts[0]["week"]["hours_to_reset"], 24)
        self.assertTrue(self.ask("ask", "--new", "best")[0]["thread"].startswith("claude/claude:"))
        self.fake("claude", "print(json.dumps(dict(result='Not signed in')))")
        self.assertEqual([a["account"] for a in self.ask("usage")[0]["accounts"] if a["room"] is None], ["claude", "claude-w2"])
        self.assertIn("signed out", self.ask("usage")[0]["accounts"][-1]["error"])

    def test_usage_counts_each_login_once(self):
        shared = self.home / ".claude-qa"  # its own login, but the same chats folder as the main profile
        shared.mkdir()
        (shared / "projects").symlink_to(self.home / ".claude/projects")
        self.fake("claude", """
who = os.environ.get('CLAUDE_CONFIG_DIR', '')
if args == ['auth', 'status']:
    print(json.dumps(dict(email='qa@x.test' if 'qa' in who else 'me@x.test', orgId='o')))
else:
    print(json.dumps(dict(result='Current week (all models): 10% used')))""")
        found = {a["account"]: a for a in self.ask("usage")[0]["accounts"]}
        self.assertEqual((found["claude"]["login"], found["claude"]["same_login"]), ("me@x.test", ["claude-w2"]))
        self.assertEqual(found["claude-qa"]["login"], "qa@x.test")
        self.assertNotIn("claude-w2", found)

    def test_reset_times_and_order(self):
        now = tapin.datetime.now()
        later = now + tapin.timedelta(days=6)
        self.assertEqual(tapin.reset_time(later.strftime("%b %d, %Y at 7am (X)")),
                         later.replace(hour=7, minute=0, second=0, microsecond=0))
        self.assertEqual(tapin.reset_time(later.strftime("%b %d at 12:40pm (X)")).strftime("%H:%M"), "12:40")
        self.assertTrue(now < tapin.reset_time("12am (X)") <= now + tapin.timedelta(days=1))
        self.assertIsNone(tapin.reset_time("soon"))
        self.assertEqual([tapin.duration(h) for h in (None, 5, 47, 150)], ["-", "5h", "1d 23h", "6d 6h"])

        self.fake("claude", """
import datetime
w2 = 'w2' in os.environ.get('CLAUDE_CONFIG_DIR', '')
at = datetime.datetime.now() + datetime.timedelta(days=1 if w2 else 6)
print(json.dumps(dict(result='Current week (all models): %d%% used \\u00b7 resets %s (X)' % (
    52 if w2 else 3, at.strftime('%b %d, %Y at 8pm')))))""")
        names = [a["account"] for a in self.ask("usage")[0]["accounts"]]
        self.assertEqual(names[:2], ["claude-w2", "claude"])  # half a week left that ends tomorrow goes first

    def test_search_takes_several_words_without_quotes(self):
        self.codex(C, [self.event("user_message", "keep the retry limit at five")])
        self.assertEqual(self.ask("search", "retry", "five"), self.ask("search", "retry five"))
        self.assertIn(CODEX, json.dumps(self.ask("search", "retry", "five")))

    def test_setup_keeps_existing_settings_and_runs_once(self):
        mine = {"model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}}
        settings = self.home / ".claude/settings.json"
        settings.write_text(json.dumps(mine))
        settings.chmod(0o640)
        self.assertEqual(len(self.ask("setup")[0]["changed"]), 3)
        after = json.loads(settings.read_text())
        self.assertEqual((after["model"], after["hooks"]["Stop"][0]), ("x", mine["hooks"]["Stop"][0]))
        self.assertEqual({len(after["hooks"][e]) for e in ("UserPromptSubmit", "PostToolUse")}, {1})
        self.assertEqual(stat.S_IMODE(settings.stat().st_mode), 0o640)
        self.assertEqual(json.loads((self.home / ".claude/settings.json.before-tapin").read_text()), mine)
        self.assertIn("hook", json.loads((self.home / ".codex/hooks.json").read_text())["hooks"]["Stop"][0]["hooks"][0]["command"])
        self.assertEqual(self.ask("setup")[0]["changed"], [])

    def test_setup_changes_nothing_if_a_file_is_broken(self):
        (self.home / ".codex/hooks.json").write_text("{oops")
        self.assertIn("nothing was changed", self.ask("setup", code=1)[0])
        self.assertFalse((self.home / ".claude/settings.json").exists())

    def test_steer_and_queue_wake_an_idle_thread(self):
        self.fakes()
        self.age()
        self.assertEqual(self.ask("steer", CODEX)[0]["answer"], "codex says hi")
        self.assertEqual(self.ask("queue", CLAUDE)[0]["answer"], "claude says hi")

    def test_new_accepts_another_claude_profile(self):
        self.fakes()
        result, call = self.ask("ask", "--new", "claude-w2")
        self.assertEqual(call["env"]["CLAUDE_CONFIG_DIR"], str(self.home / ".claude-w2"))
        self.assertIn("--new takes", self.ask("ask", "--new", "gemini", code=1)[0])

    def test_older_mailboxes_keep_working(self):
        (self.home / ".agent-chat").mkdir()
        with contextlib.closing(sqlite3.connect(str(self.home / ".agent-chat/mailbox.sqlite3"))) as db, db:
            db.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, project TEXT NOT NULL, sender TEXT NOT NULL, "
                       "recipient TEXT NOT NULL, body TEXT NOT NULL, sent_at TEXT NOT NULL, checked_at TEXT, "
                       "acknowledged_at TEXT)")
            db.execute("INSERT INTO messages VALUES ('old',?,?,?,'kept','2026',NULL,NULL)",
                       (str(self.project), CLAUDE, CODEX))
        found = self.ok("inbox", "--as", CODEX)["messages"][0]
        self.assertEqual((found["body"], found["kind"]), ("kept", "note"))

    def test_ask_reports_failure_and_timeout(self):
        self.age()
        self.fake("codex", "print('boom', file=sys.stderr); sys.exit(3)")
        self.assertIn("boom", self.ask("ask", CODEX, code=1)[0])
        self.fake("codex", "import time; time.sleep(30)")
        self.assertIn("no answer within 1", self.ask("ask", CODEX, "--timeout", "1", code=1)[0])
        self.fakes()  # a failed ask does not leave the thread locked
        self.assertEqual(self.ask("ask", CODEX)[0]["answer"], "codex says hi")

    def test_search_finds_visible_text_only(self):
        found = self.ask("search", "codex HELLO")[0]["threads"]
        self.assertEqual([(t["thread"], t["matches"], t["about"]) for t in found], [(CODEX, 1, "hello from codex")])
        self.assertEqual(self.ask("search", "HIDDEN")[0]["threads"], [])

    def test_all_projects_reaches_other_folders(self):
        self.claude(".claude", D, [self.said(D, "user", "elsewhere entirely", cwd=self.other)], cwd=self.other)
        there = "claude/claude:" + D
        self.assertEqual(self.ask("search", "elsewhere")[0]["threads"], [])
        self.assertEqual(self.ask("--all-projects", "search", "elsewhere")[0]["threads"][0]["thread"], there)
        self.ask("--all-projects", "send", "--to", there, CODEX_THREAD_ID=C)  # sender is worked out
        self.assertEqual(self.ok("inbox", "--as", there, project=self.other)["pending_total"], 1)


if __name__ == "__main__":
    unittest.main()
