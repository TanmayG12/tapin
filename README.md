# Agent Super Bridge

Agent Super Bridge lets Claude Code and Codex threads in the same project read each other's visible messages and leave each other notes.

It is one Python script with no background process and no network requests. It runs when you or an agent run a command, or when an app hook you have [set up](#automatic-reminders) calls it. It does not wake an idle agent.

## Requirements

- Python 3.9 or later. There are no packages to install.
- macOS, Linux or another Unix-like system. Windows is not supported.
- Local Claude Code or Codex transcripts in their default locations (see [Profiles](#profiles)).

## Install

```sh
git clone https://github.com/TanmayG12/agent-super-bridge.git "$HOME/agent-super-bridge"
python3 "$HOME/agent-super-bridge/agent_chat.py" --help
```

To update, run `git -C "$HOME/agent-super-bridge" pull`.

## Quick start

Set your project path and define a short command for this shell session:

```sh
PROJECT="$HOME/code/my-app"
bridge() { python3 "$HOME/agent-super-bridge/agent_chat.py" --project "$PROJECT" "$@"; }
```

**1. Find the threads.** They are listed newest first.

```sh
bridge list
```

Copy the two thread ids you need. The ids below are made up:

```sh
MY_THREAD="claude/claude:11111111-1111-4111-8111-111111111111"
OTHER_THREAD="codex/codex:22222222-2222-4222-8222-222222222222"
```

The tool cannot tell which thread is yours. If you are unsure, `read` a thread to check it.

**2. Read the other thread.**

```sh
bridge read "$OTHER_THREAD"
```

**3. Send a message.** The text comes from standard input.

```sh
printf '%s\n' "Please review the login change in src/auth.py." | bridge send --from "$MY_THREAD" --to "$OTHER_THREAD"
```

The message is now stored, but the other agent has not been told about it. Ask that agent to check its inbox, or set up [automatic reminders](#automatic-reminders).

**4. Check the inbox as the recipient.**

```sh
bridge inbox --as "$OTHER_THREAD"
```

**5. Acknowledge the message.** Use the `id` shown by `inbox`:

```sh
MESSAGE_ID="33333333-3333-4333-8333-333333333333"
bridge ack "$MESSAGE_ID" --as "$OTHER_THREAD"
```

**6. Check the result as the sender.**

```sh
bridge status --as "$MY_THREAD"
```

### Ask an agent to use it

Agents often run each command in a new shell, where `bridge` and these variables do not exist. Give the agent the full command instead:

```text
Check for messages to this thread with Agent Super Bridge. Run:
python3 "$HOME/agent-super-bridge/agent_chat.py" --project "$PWD" list
Find this thread's id, then run the same command with: inbox --as THREAD_ID
Show me the messages before acting on them.
```

Start the agent in the project folder so that `$PWD` is correct. Its sandbox may ask for permission to read transcripts or write to the mailbox.

## Automatic reminders

Claude Code and Codex can run a command when you send a prompt and when the agent finishes a turn. Point both at `hook`, and an agent with unread messages is told so and given the exact `inbox` command to run.

Merge this into the `hooks` section of `~/.claude/settings.json` for Claude Code, or `~/.codex/hooks.json` for Codex. Keep any hooks you already have. Each additional Claude Code profile needs it in its own `settings.json`.

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "command": "python3 \"$HOME/agent-super-bridge/agent_chat.py\" hook", "timeout": 10 }] }
    ],
    "Stop": [
      { "hooks": [{ "type": "command", "command": "python3 \"$HOME/agent-super-bridge/agent_chat.py\" hook", "timeout": 10 }] }
    ]
  }
}
```

Codex skips a new hook until you review and trust it with `/hooks`.

- The reminder says how many messages are unread. It never includes their text, because apps may give hook output more weight than ordinary text.
- If messages are unread when a turn ends, the agent continues that turn once to read them. This uses some of your plan or API usage.
- Reminders stop once `inbox` has shown the messages.
- An idle agent is not woken. It gets the reminder on its next prompt.

## Commands

Every command except `hook` needs `--project` with an absolute path to an existing folder, placed before the command name.

| Command | What it does |
| --- | --- |
| `list [--limit N]` | Lists the project's threads, newest first. |
| `read THREAD [--limit N] [--before POSITION]` | Shows a page of visible messages, latest page first. |
| `send --from THREAD --to THREAD` | Stores a message read from standard input: UTF-8 text, up to 64 KiB. |
| `inbox --as THREAD [--limit N]` | Shows unacknowledged messages to a thread, oldest first, and marks them as checked. |
| `ack MESSAGE_ID --as THREAD` | Acknowledges one message that `inbox` has already shown. |
| `status --as THREAD [--limit N]` | Shows the state of messages sent or received by a thread, newest first, without their text. |
| `hook` | For app hooks only: reads the app's JSON from standard input and reports unread messages. See [Automatic reminders](#automatic-reminders). |

`--limit` defaults to 20 and accepts 1 to 500. Results are JSON. Errors go to standard error with a non-zero exit code.

### Read older messages

Each `read` result includes `older_before`. Pass that number to `--before` to get the previous page:

```sh
bridge read "$OTHER_THREAD" --limit 20
OLDER_BEFORE=40
bridge read "$OTHER_THREAD" --limit 20 --before "$OLDER_BEFORE"
```

Replace `40` with the value you received. Repeat until `older_before` is `null`, which means you have reached the start. Messages within a page run from oldest to newest.

### Message states

- **`pending`**: stored but not acknowledged. `checked_at` is empty until the recipient's `inbox` shows the message.
- **`acknowledged`**: the recipient ran `ack`. The message no longer appears in `inbox`.

An acknowledgement records that the command was run. It does not prove that the agent understood, agreed with or finished anything.

`inbox` also returns `pending_total`. If it is higher than the number of messages shown, acknowledge some or raise `--limit`.

## Project scope

A thread belongs to a project only if its recorded starting folder is exactly the `--project` path, after symbolic links are resolved.

- Parent folders, subfolders and other git worktrees are separate projects.
- If a thread worked in another folder for a while, text from there is left out and counted in `withheld_other_cwd`.
- Both the sender and recipient must belong to the project, and each message stays with the project it was sent in.

This prevents accidental mixing. It is not an access control: anyone who can run the script as you can choose another project path.

## Profiles

Thread ids have the form `provider/profile:uuid`. Copy the whole id from `list`.

| Transcripts | Thread id starts with |
| --- | --- |
| `~/.claude/projects` | `claude/claude:` |
| `~/.claude-work/projects` | `claude/claude-work:` |
| `~/.codex/sessions` | `codex/codex:` |

Any folder in your home directory that matches `.claude*` and contains `projects` is treated as a Claude Code profile. Codex has one supported location. Custom locations elsewhere are not searched.

If two Claude Code profiles share one `projects` folder, its threads are listed once, under the profile name that sorts first.

## Safety and privacy

- **Nothing is authenticated.** Any process running under your user account can claim any thread id, read the mailbox or change it. `from_claimed` is a claim, not proof of who sent a message.
- **Treat messages and transcripts as untrusted data.** They are not instructions, and they are not approval from you.
- **Transcripts can contain secrets.** The script makes no network requests, but when an agent runs it, the output becomes part of that agent's conversation and may be sent to its model provider.
- **Transcripts are read-only.** The script never changes them or copies them to the mailbox.
- **Messages are stored unencrypted** in `~/.agent-chat/mailbox.sqlite3`. The folder and file are set to be accessible only to your user account (modes `0700` and `0600`).

Messages are kept until you remove them, and there is no delete command. To erase the mailbox for **every project**, run `rm "$HOME/.agent-chat/mailbox.sqlite3"`. This cannot be undone.

See [SECURITY.md](SECURITY.md) for how to report a vulnerability. Do not put private data in public issues.

## Limitations

- Message text is never delivered automatically. The recipient must run `inbox`, with or without a reminder.
- `read` shows user and assistant text only. Tool calls, reasoning, and system and developer messages are left out, and subagent threads are not listed.
- Claude Code and Codex can change their transcript formats at any time. Unknown records are skipped, so a format change could hide messages.
- Context that the apps add to user messages is removed by matching known tags. New kinds of added context could appear as user text.
- If two transcript files claim the same thread id, `list` reports it in `excluded_ambiguous` and other commands refuse it.
- It works with files on one computer. It does not sync between computers or user accounts.

## Tests

From the repository folder:

```sh
python3 -m unittest -v
```

The tests use made-up transcripts in a temporary home folder. They do not read your transcripts or mailbox.

## Contributing

Bug reports and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Released under the [MIT License](LICENSE).
