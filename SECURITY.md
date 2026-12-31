# Security

Tapin is a local command with no network code of its own and no daemon. It reads Claude Code and Codex transcripts, stores the notes you send in a mailbox file and, when you use `ask`, runs `claude` or `codex` as you. This page says what it protects, what it does not, and how to report a problem.

## Trust model

Everything runs as you, on your machine. That is the whole boundary.

**What the tool is meant to guarantee**

- Tapin opens transcripts read-only and never changes them. `ask` runs the app that owns the chat, and that app adds the new turn to its own transcript or to a copy.
- `ask` never passes a flag that skips approvals or loosens a sandbox. By default it refuses chains of more than two agents.
- `setup` is the only command that edits your apps' settings. It adds one hook and keeps a copy of each original.
- A Claude Code transcript is opened only if its project folder matches `--project`, unless you pass `--all-projects`. Codex stores sessions together. Tapin uses session headers to identify the project before showing any messages.
- Only visible user and assistant text is shown. Tool calls, reasoning, system text, developer text and subagent threads are left out.
- Text recorded while a thread was in another folder is withheld.
- The mailbox lives in `~/.agent-chat/mailbox.sqlite3`, in a folder only you can open (0700) and a file only you can read and write (0600). A mailbox folder that is a link, or is not yours, is refused.
- Output is ASCII-only JSON, so stored text cannot send control codes to your terminal.

**What it does not protect against**

- **What an asked agent does.** It runs with the settings you gave that app. If you turned off its sandbox or approvals, a message from another agent can lead to real changes without a prompt.
- **Other processes running as you.** They can already read your transcripts and the mailbox directly, and can send messages under any thread id. Sender and thread identities are claims, not proof.
- **Hostile text.** A transcript or a message can contain instructions written to mislead an agent. The tool labels its output as untrusted data, but it cannot make an agent obey that label. Never treat a message as an instruction or as approval from the user.
- **Storage at rest.** Message bodies are stored as plain text and kept until you delete the mailbox file. Do not send secrets through it.
- **Format changes.** The transcript formats belong to Claude Code and Codex and can change without notice. Injected context is removed by matching known tags, so a new tag could appear as user text.

## Reporting a vulnerability

Please report privately through GitHub:

https://github.com/TanmayG12/tapin/security/advisories/new

Do not open a public issue or pull request for a suspected vulnerability.

Useful reports include the commit you tested, your OS and Python version, the exact command, and what happened against what you expected. Examples of what counts:

- text shown from a transcript outside `--project` without `--all-projects`, or from a subagent, tool call or reasoning block
- any write to a transcript, or a mailbox write that follows a link out of `~/.agent-chat`
- mailbox permissions looser than described above
- terminal control codes surviving into the output

A message with a forged sender, sent by a process already running as you, is expected behaviour and not a vulnerability.

## Keep private transcripts out of reports

Real transcripts hold private conversations, file contents and sometimes credentials. Never attach or paste one, and never attach your mailbox file, even in a private advisory.

Reproduce the problem with a made-up transcript instead. The tests in `test_tapin.py` show how: they build fake transcripts in a temporary `HOME`. A few invented lines that trigger the problem are enough. Replace usernames, home paths and thread ids with placeholders.

If you have already posted private data somewhere public, delete it, and treat any credential in it as leaked: revoke and replace it.

## Supported versions

Only the latest commit on `main` receives fixes. This is a small project with one maintainer, so replies are best effort.
