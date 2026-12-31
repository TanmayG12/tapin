# Contributing to Agent Super Bridge

Thanks for helping. Small, focused changes are the easiest to review. For a new feature or a change to project scope, privacy or stored data, please open an issue first so we can agree on the approach.

## Keep private data out

Issues, pull requests, commits and test files are public. Never include:

- real transcripts, messages or mailbox files
- real thread ids, usernames, email addresses or home folder paths
- passwords, keys or tokens

Reproduce problems with made-up data, and check screenshots and command output before posting.

Report security problems by following [SECURITY.md](SECURITY.md), not in a public issue.

## Report a bug

Include:

- your operating system and Python version
- your Claude Code or Codex version, if the problem involves reading transcripts
- the command you ran, with made-up paths and ids
- what you expected and what happened
- for a transcript format problem, a minimal made-up record with the same structure

## Make a change

1. Fork [TanmayG12/agent-super-bridge](https://github.com/TanmayG12/agent-super-bridge) on GitHub.
2. Clone your fork and create a branch:

   ```sh
   GITHUB_USER="your-username"
   BRANCH="fix-short-description"
   git clone "https://github.com/$GITHUB_USER/agent-super-bridge.git"
   cd agent-super-bridge
   git switch -c "$BRANCH"
   ```

3. Make the change, then add or update tests.
4. Run the tests:

   ```sh
   python3 -m unittest -v
   ```

5. Review your changes with `git status` and `git diff`, then stage only the files you meant to change. For example:

   ```sh
   git add agent_chat.py test_agent_chat.py
   git diff --staged
   git commit -m "Describe the change"
   git push -u origin "$BRANCH"
   ```

6. Open a pull request against `main`.

## Test with fake data

The code is in `agent_chat.py` and the tests are in `test_agent_chat.py`. There is nothing to install.

Each test creates a temporary home folder with made-up transcripts, then deletes it. Use the existing helpers:

- `self.claude(...)` and `self.codex(...)` create fake transcripts.
- `self.ok(...)` runs a command that should succeed and returns its JSON.
- `self.refused(...)` runs a command that should fail and returns its error.

Do not copy a real transcript and edit it, because private details are easy to miss. Tests must not read or write your real `~/.claude*`, `~/.codex` or `~/.agent-chat` folders.

A bug fix should include a test that fails without the fix. Changes to scope or privacy should also test what must be refused or left out.

## Code guidelines

- Support Python 3.9 and use only the standard library.
- Keep the tool in one script, and prefer simple code over new abstractions.
- Never write to transcripts.
- Keep existing commands, JSON fields and mailbox files working. If a change must break one, explain why in the pull request.
- Update the README when behavior changes. Describe only what the tool does today.

## Pull request review

In the description, explain the problem, what changed and how you tested it. Mention any effect on privacy, project scope or existing mailbox files.

Before asking for review, check that:

- [ ] all tests pass
- [ ] new behavior has tests that use only made-up data
- [ ] the README matches the behavior
- [ ] the diff has no private data or unrelated changes

Reviewers look at correctness, privacy, project scope and simplicity. Add follow-up commits to the same branch to respond to feedback.

By contributing, you agree that your contribution is released under the project's MIT License.
