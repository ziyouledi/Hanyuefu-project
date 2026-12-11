# Project Agent Rules

## Engineering Principles
- Prefer simple, clean, robust solutions suited for an MVP; every piece should earn its place. Do not over-engineer.
- Design for failure modes as well as the happy path; make failures explicit rather than silently working around them.
- Fix the root cause properly rather than applying a narrow workaround. In interactive sessions, discuss any shortcut with the user before taking it.
- Verify changes with tests/checks before finishing.

## Safety & Hygiene
- Delete files and folders using macOS's built-in `trash` command rather than `rm` or `rm -rf` so deletions stay recoverable.
- Leave no leftovers at the end of a task: clean up throwaway files, empty directories, and background processes you started.
- Never run `git push`, deploy commands, or paid external API/cloud calls unless explicitly instructed.
- During automated `.overnight/overnight.py` runs, do not modify `.overnight/` configuration or runtime files and do not re-launch `overnight.py`.
- Playwright: always use the installed Google Chrome (`channel="chrome"` or `--browser chrome`); never run `playwright install`.

## Overnight Handoff Workflow (Interactive Sessions Only)
When the user discusses work to be executed overnight:
1. **Align & Structure**: Clarify goals in plain language and break them into small, well-scoped tasks (independent where possible) with clear acceptance criteria and `Gate:` verification commands. Do **not** implement the tasks directly in this session.
2. **Budget the Run**: Every run must be planned to last **4–8 hours** of runner time (`run_budget_min` / `run_budget_max` in `.overnight/models.json`); time of day is irrelevant. Give every task an `Estimate:`; the runner refuses to start if any estimate is missing or the total is under 4h, and never starts a task that would cross 8h. Calibrate from real data, not intuition: read the `Run Summary (estimate vs actual)` tables in `.overnight/MORNING_REPORT.md` and scale estimates by the observed Actual/Est ratio. Baseline so far: a full "pipeline + tests + docs" task took ~20 min; a single research doc ~5 min. Agents finish far faster than human-effort intuition suggests. Over-filling past 8h is fine: whatever doesn't fit stays `[ ]` for next time. When the queue is done the runner simply stops; never pad with extra review rounds.
3. **Order & Dependencies**: File order in `TASKS.md` is priority order (most important first). If a task builds on another pending task's code, add `Depends: <task-id>` (one dependency, listed earlier in the file); it starts from that task's branch and is skipped if that task does not end `READY_TO_MERGE`. Prefer linear chains (A → B → C) over many tasks depending on one, and keep independent work dependency-free so one failure blocks as little as possible.
4. **Confirm First**: Present the proposed task list in priority order with estimates, dependencies, and the total vs the 4–8h window, and wait for the user's explicit approval before writing to `.overnight/TASKS.md` or starting the runner. Never invent extra tasks the user hasn't approved just to fill time.
5. **Write `TASKS.md`**: After approval, append/update the tasks in `.overnight/TASKS.md` (mark finished tasks `[x]` only once their branch is merged into the base branch, since `[x]` dependencies are assumed merged; mark `READY_TO_MERGE` tasks that are not merged yet `[r]` so they are not re-run and dependents start from their latest branch) using the exact runner format:
   - `## [ ] <task-id>: <Short Title>`
   - Concise description, scope, and edge cases
   - One `Estimate: <45m | 2h | 1h30m>` line
   - Optional `Depends: <task-id>` line
   - One or more `Gate: <command>` lines where applicable
6. **Launch & Hand Off**: Run `python3 .overnight/overnight.py --dry-run` to verify parsing, dependencies and the 4–8h budget (it exits non-zero on any ERROR; fix those first), then start `python3 .overnight/overnight.py` in the background (detached so it survives session exit) and report the command/log path. Once launched, stop—execution belongs to `overnight.py`.

## Communication (Interactive Sessions)
- Keep replies concise and outcome-first; explain decisions in plain terms (cost, speed, risk, user impact) rather than implementation narration unless asked.
- Put any open questions in a clearly labelled block at the end of the reply.
