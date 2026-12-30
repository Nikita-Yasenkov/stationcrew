<!-- bmad:context -->
<!-- Verified 2026-12-28 against 67f1d75. Managed by bmad-project-context; edits inside this block are replaced on refresh. Keep anything you want preserved outside the markers. -->

## stationcrew

Runs a team of coding agents (Claude Code, Codex, Cursor) on the user's own computer, from the browser. Python/FastAPI server with a plain HTML/JS page and no front-end build step; `npm/` only launches the Python package. Planning documents go in `_bmad-output/`, which git ignores.

## Policy

- Never commit or push unless asked.
- Do not extend the classic UI (`stationcrew/static/index.html`, `/classic`); it is being removed. Build new UI in `stationcrew/static/app/`, not in `next.html`, the page it replaced.
- When several agents edit this repo at once, give each its own git worktree and branch; never share one working folder.
- Build new features for Windows, macOS and Linux where possible. Where a feature can't work on one, show a clear message there instead of failing.

## Where things are

- `/` serves the workspace in `stationcrew/static/app/`; `/old` serves the previous page, `next.html`, until it is removed; `/classic` serves `index.html`.
- `tokens.css`, `icons.svg` and `strings.json` in `static/app/` are copies from `design/`; never edit them. New texts go in `strings-extra.json`.
- `static/app/lib/codemirror.js` is built from `tools/codemirror/`, `static/app/lib/pdfjs/` from `tools/pdfjs/`, `static/app/lib/xlsx.js` from `tools/sheetjs/` and `static/app/lib/docx.js` from `tools/docx/` (`npm ci && npm run build`); never edit them by hand.
- Adding a provider? `PROVIDERS` in `stationcrew/agents.py` is only the start: also update the runtime branches there, the `CREATE` parser in `commands.py`, the branches in `mcps.py`, `skills.py` and `browser.py`, plus `RUNTIME` and the runtime pickers in `next.html`.

## Running and verifying

- Use `uv run ...`, never bare `python`, which may be older than the required 3.11.
- Run one test file: `uv run python -m unittest discover -s tests -p "test_chats.py"`. Run the full suite before finishing.
- Browser tests are skipped without Chrome or Edge; check for skips before calling them passed.
- After changing dependencies, run `uv lock`; CI uses `--locked`.
- To try the app, set `STATIONCREW_HOME` to an empty temporary folder and pass a free `--port`. The default home holds the user's real chats, and starting up resumes unfinished work.

## Conventions that differ from defaults

- In tests, replace `CONFIG_PATH`, `ROOT` and `STATE_DIR` in every module that imports them; patching only `paths.py` still reaches the user's real data.
- Also replace `agents.LOOP_PATH` and `team.TIMELINE_PATH`: they are set at import and keep pointing at the real home. `use_home()` in `tests/test_workspace.py` redirects them all.
- Escape text with `esc()` before inserting it as HTML in `next.html`.
- Pass keys through stdin or the environment, never command-line arguments, which show up in the process list.
- Send long Claude prompts through stdin; `cmd.exe` cuts commands off at 8191 characters.

<!-- /bmad:context -->
