#!/usr/bin/env python3
"""
Lightweight Overnight Autonomous Agent Runner.
Pipeline per task:
  Planner -> Worker -> Gate -> Review R1 -> Worker Triage/Fix 1 -> Gate
  -> Review R2 -> Worker Triage/Fix 2 -> Gate -> Hard Stop -> MORNING_REPORT.md

Zero external pip dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parent
REPO_DIR = ROOT_DIR.parent
MODELS_PATH = ROOT_DIR / "models.json"
PROMPTS_DIR = ROOT_DIR / "prompts"
TASKS_PATH = ROOT_DIR / "TASKS.md"
REPORT_PATH = ROOT_DIR / "MORNING_REPORT.md"
ENV_PATH = ROOT_DIR / ".env"
RUNS_DIR = ROOT_DIR / "runs"
WORKTREES_DIR = ROOT_DIR / "worktrees"


class RateLimitError(Exception):
    """Raised when a model hits a 5-hour/weekly/API quota limit."""


class ModelExecutionError(Exception):
    """Raised on non-quota execution failure (timeout, crash, missing binary)."""


@dataclass
class TaskItem:
    task_id: str
    title: str
    body: str
    gate_commands: list[str] = field(default_factory=list)
    estimate_min: int | None = None
    depends_on: str | None = None  # a pending task earlier in TASKS.md; this task starts from its branch
    base_branch: str | None = None  # branch of an [r] dependency from an earlier run (not merged yet)


@dataclass
class StepResult:
    output: str
    model_name: str
    pool: str
    fallback_notes: list[str] = field(default_factory=list)


def load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE pairs from .overnight/.env without overriding existing env."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def parse_duration_min(text: str) -> int:
    """Parse '45m', '2h', '1h30m' or a bare number of minutes into minutes."""
    raw = text.strip().lower().replace(" ", "")
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m(?:in)?)?", raw)
    if raw.isdigit():
        return int(raw)
    if not raw or not m or not any(m.groups()):
        raise ValueError(f"Invalid duration '{text}' (use e.g. 45m, 2h, 1h30m)")
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def fmt_min(minutes: float) -> str:
    minutes = int(round(minutes))
    return f"{minutes // 60}h{minutes % 60:02d}m"


def parse_tasks(path: Path) -> list[TaskItem]:
    """
    Parse unchecked tasks from TASKS.md, in file order (= priority order).
    Format:
      ## [ ] task-slug: Short Title
      Description lines...
      Gate: pytest -q   (optional, repeatable)
      Estimate: 45m     (required for full runs; counted against the run's time budget)
      Depends: other-task-id   (optional, at most one)
    Dependency rules (violations raise ValueError so they surface in --dry-run):
      - a `[x]` dependency is treated as done and already merged into the base branch;
      - an `[r]` dependency (READY_TO_MERGE in an earlier run, not merged yet) is not re-run;
        this task starts from that task's most recent `overnight/<run_tag>-<id>` branch;
      - a `[ ]` dependency must appear EARLIER in the file; this task then starts from its branch
        and only runs if that dependency ends READY_TO_MERGE in the same run;
      - depending on a `[~]` (skipped) or unknown task is an error.
    """
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(r"^##\s+\[([ xX~rR])\]\s+([a-zA-Z0-9._-]+)\s*:\s*(.+)$", re.MULTILINE)
    matches = list(pattern.finditer(text))
    tasks: list[TaskItem] = []
    all_status: dict[str, str] = {}  # task_id -> ' ', 'x', 'r' or '~', for every task seen so far

    for idx, m in enumerate(matches):
        status_char = m.group(1).strip().lower() or " "
        task_id = m.group(2).strip()
        if task_id in all_status:
            raise ValueError(f"Duplicate task id '{task_id}'")
        all_status[task_id] = status_char
        if status_char != " ":
            continue  # Skip [x], [r], [~]
        title = m.group(3).strip()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        raw_body = text[start:end].strip()

        gate_cmds: list[str] = []
        body_lines: list[str] = []
        estimate: int | None = None
        depends_on: str | None = None
        for line in raw_body.splitlines():
            gm = re.match(r"^\s*Gate\s*:\s*(.+)$", line, re.IGNORECASE)
            em = re.match(r"^\s*Estimate\s*:\s*(.+)$", line, re.IGNORECASE)
            dm = re.match(r"^\s*Depends\s*:\s*(.+)$", line, re.IGNORECASE)
            if gm:
                gate_cmds.append(gm.group(1).strip())
            elif dm:
                deps = [d for d in re.split(r"[,\s]+", dm.group(1).strip()) if d]
                if len(deps) != 1 or depends_on is not None:
                    raise ValueError(
                        f"Task '{task_id}': at most one dependency is supported; chain tasks instead (A -> B -> C)"
                    )
                depends_on = deps[0]
            elif em:
                try:
                    estimate = parse_duration_min(em.group(1))
                except ValueError as exc:
                    raise ValueError(f"Task '{m.group(2)}': {exc}") from exc
            else:
                body_lines.append(line)
        tasks.append(
            TaskItem(
                task_id=task_id,
                title=title,
                body="\n".join(body_lines).strip(),
                gate_commands=gate_cmds,
                estimate_min=estimate,
                depends_on=depends_on,
            )
        )

    # Validate dependencies now that every task header is known.
    for t in tasks:
        dep = t.depends_on
        if dep is None:
            continue
        if dep not in all_status:
            raise ValueError(f"Task '{t.task_id}' depends on unknown task '{dep}'")
        if all_status[dep] == "~":
            raise ValueError(f"Task '{t.task_id}' depends on skipped [~] task '{dep}'")
        if all_status[dep] == "x":
            t.depends_on = None  # done and merged into base: nothing to wait for
            continue
        if all_status[dep] == "r":
            t.depends_on = None
            t.base_branch = latest_task_branch(dep)
            if not t.base_branch:
                raise ValueError(f"Task '{t.task_id}' depends on [r] task '{dep}', but no overnight/*-{dep} branch exists")
            continue
        order = list(all_status)
        if order.index(dep) > order.index(t.task_id):
            raise ValueError(f"Task '{t.task_id}' depends on '{dep}', which must be listed before it")
    return tasks


def load_prompt(name: str, **kwargs: str) -> str:
    template = (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    return template.format(**kwargs)


def run_shell(cmd: list[str] | str, cwd: Path, timeout: int, shell: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        shell=shell,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def task_branch(task_id: str, run_tag: str) -> str:
    return f"overnight/{run_tag}-{task_id}"


def latest_task_branch(task_id: str) -> str | None:
    """Most recent run's branch for a task (run tags sort chronologically)."""
    res = run_shell(["git", "for-each-ref", "--format=%(refname:short)", "refs/heads/overnight/"],
                    cwd=REPO_DIR, timeout=30)
    pat = re.compile(rf"^overnight/\d{{8}}-\d{{4}}-{re.escape(task_id)}$")
    names = sorted(b for b in res.stdout.split() if pat.match(b))
    return names[-1] if names else None


def ensure_worktree(task_id: str, run_tag: str, base: str | None = None) -> tuple[Path, str]:
    WORKTREES_DIR.mkdir(parents=True, exist_ok=True)
    branch = task_branch(task_id, run_tag)
    wt_path = WORKTREES_DIR / f"{run_tag}-{task_id}"
    if wt_path.exists():
        shutil.rmtree(wt_path)
    cmd = ["git", "worktree", "add", "-b", branch, str(wt_path)] + ([base] if base else [])
    res = run_shell(cmd, cwd=REPO_DIR, timeout=60)
    if res.returncode != 0:
        raise RuntimeError(f"git worktree add failed: {res.stderr.strip()}")
    return wt_path, branch


def get_git_diff(wt_path: Path, max_chars: int = 45000) -> str:
    status = run_shell(["git", "status", "--short"], cwd=wt_path, timeout=30).stdout.strip()
    diff = run_shell(["git", "diff", "HEAD"], cwd=wt_path, timeout=30).stdout
    if not diff.strip():
        diff = run_shell(["git", "diff"], cwd=wt_path, timeout=30).stdout
    combined = f"# git status --short\n{status}\n\n# git diff\n{diff}"
    if len(combined) > max_chars:
        combined = combined[:max_chars] + "\n\n... [diff truncated for reviewer context] ..."
    return combined


def commit_worktree(wt_path: Path, message: str) -> bool:
    status = run_shell(["git", "status", "--porcelain"], cwd=wt_path, timeout=30).stdout.strip()
    if not status:
        return False
    run_shell(["git", "add", "-A"], cwd=wt_path, timeout=30)
    run_shell(["git", "reset", "-q", "--", ".overnight"], cwd=wt_path, timeout=30)
    res = run_shell(["git", "commit", "-m", message], cwd=wt_path, timeout=60)
    return res.returncode == 0


def run_gate(wt_path: Path, commands: list[str], timeout: int = 300) -> tuple[bool, str]:
    if not commands:
        return True, "No gate commands configured (skipped)."
    outputs: list[str] = []
    for cmd in commands:
        try:
            res = run_shell(cmd, cwd=wt_path, timeout=timeout, shell=True)
            chunk = f"$ {cmd}\n[exit={res.returncode}]\n{res.stdout}\n{res.stderr}".strip()
            outputs.append(chunk[-6000:])
            if res.returncode != 0:
                return False, "\n\n".join(outputs)
        except subprocess.TimeoutExpired:
            outputs.append(f"$ {cmd}\n[TIMEOUT after {timeout}s]")
            return False, "\n\n".join(outputs)
    return True, "\n\n".join(outputs)


def parse_verdict(review_text: str) -> str:
    for line in review_text.splitlines()[:10]:
        upper = line.strip().upper()
        if "VERDICT:" in upper:
            if "PASS" in upper and "CHANGES" not in upper:
                return "PASS"
            if "CHANGES_REQUESTED" in upper:
                return "CHANGES_REQUESTED"
    return "CHANGES_REQUESTED"


def parse_reset_time(text: str, now: dt.datetime | None = None) -> dt.datetime | None:
    """Read a quota reset time from a CLI message, e.g. 'resets 10:40pm (Asia/Singapore)'
    or 'try again in 15 minutes'. Returns an aware datetime, or None if no time is stated."""
    now = now or dt.datetime.fromtimestamp(time.time()).astimezone()
    m = re.search(r"(?:try again|retry)\s+in\s+(\d+)\s*(second|sec|minute|min|hour|hr)", text, re.IGNORECASE)
    if m:
        unit = m.group(2).lower()
        secs = int(m.group(1)) * (3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1)
        return now + dt.timedelta(seconds=secs)
    m = re.search(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)?(?:\s*\(([A-Za-z_]+/[A-Za-z_]+)\))?",
                  text, re.IGNORECASE)
    if not m or (m.group(2) is None and m.group(3) is None):
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    ampm = (m.group(3) or "").lower()
    if ampm == "pm" and hour < 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    tz = now.tzinfo
    if m.group(4):
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(m.group(4))
        except Exception:
            pass
    local_now = now.astimezone(tz)
    reset = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if reset <= local_now:
        reset += dt.timedelta(days=1)
    return reset


class ModelRouter:
    def __init__(self, config: dict[str, Any], log_file: Path) -> None:
        self.config = config
        self.defaults = config.get("defaults", {})
        self.models = config.get("models", {})
        self.chains = config.get("chains", {})
        self.rate_patterns = [p.lower() for p in self.defaults.get("rate_limit_patterns", [])]
        self.rate_exit_codes = set(self.defaults.get("rate_limit_exit_codes", [75, 429]))
        self.transient_patterns = [p.lower() for p in self.defaults.get("transient_error_patterns", [])]
        self.transient_retries = int(self.defaults.get("transient_retries", 2))
        self.transient_retry_sec = int(self.defaults.get("transient_retry_sec", 120))
        self.cooldown_sec = int(self.defaults.get("rate_limit_cooldown_min", 30)) * 60
        # pool -> (epoch when it may be tried again, reason). Pools come back after their reset time.
        self.exhausted_pools: dict[str, tuple[float, str]] = {}
        self.deadline: float | None = None  # epoch; never wait past it (set from the run's max budget)
        self.log_file = log_file

    def log(self, msg: str) -> None:
        ts = dt.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        print(line, flush=True)
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        with self.log_file.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _is_rate_limit(self, exit_code: int, text: str) -> bool:
        if exit_code in self.rate_exit_codes:
            return True
        low = text.lower()
        return any(pat in low for pat in self.rate_patterns)

    def _is_transient(self, text: str) -> bool:
        low = text.lower()
        return any(pat in low for pat in self.transient_patterns)

    def _sleep_until(self, until: float, why: str) -> None:
        self.log(f"  .. waiting {fmt_min((until - time.time()) / 60)} (until "
                 f"{dt.datetime.fromtimestamp(until).strftime('%H:%M')}): {why}")
        time.sleep(max(0.0, until - time.time()))

    def _call_model(self, spec: dict[str, Any], model_name: str, prompt: str, cwd: Path,
                    allow_tools: bool, timeout: int) -> str:
        """One model, with a few spaced retries for transient failures (auth blips, network)."""
        for attempt in range(self.transient_retries + 1):
            try:
                if spec["type"] == "cli":
                    return self._run_cli(spec, prompt, cwd, timeout)
                if spec["type"] == "openai_api":
                    return self._run_openai_api(spec, prompt, cwd, timeout, allow_tools=allow_tools)
                raise ModelExecutionError(f"Unknown model type: {spec['type']}")
            except ModelExecutionError as exc:
                retry_at = time.time() + self.transient_retry_sec
                if (attempt == self.transient_retries or not self._is_transient(str(exc))
                        or (self.deadline is not None and retry_at > self.deadline)):
                    raise
                self.log(f"  !! {model_name} transient failure ({attempt + 1}/{self.transient_retries}): "
                         f"{str(exc)[-200:]}")
                self._sleep_until(retry_at, f"retry {model_name}")
        raise AssertionError("unreachable")

    def invoke(self, role: str, prompt: str, cwd: Path, allow_tools: bool) -> StepResult:
        """Try the chain in order (fallback first). If every model failed and some of them only
        hit a quota, wait for the earliest reset (within the run deadline) and try the chain again."""
        chain = self.chains.get(role, [])
        if not chain:
            raise RuntimeError(f"No model chain configured for role '{role}'")

        fallback_notes: list[str] = []
        timeout = int(self.defaults.get("step_timeout_sec", 600))

        while True:
            for model_name in chain:
                spec = self.models.get(model_name)
                if not spec:
                    fallback_notes.append(f"{model_name}: missing in models.json")
                    continue
                if spec.get("enabled", True) is False:
                    fallback_notes.append(f"{model_name}: disabled")
                    continue

                pool = spec["pool"]
                if pool in self.exhausted_pools:
                    retry_at, reason = self.exhausted_pools[pool]
                    if time.time() < retry_at:
                        self.log(f"  skip {model_name} (pool '{pool}' exhausted until "
                                 f"{dt.datetime.fromtimestamp(retry_at).strftime('%H:%M')}: {reason})")
                        continue
                    del self.exhausted_pools[pool]
                    self.log(f"  pool '{pool}' past its reset time; trying again")

                self.log(f"  -> [{role}] trying {model_name} (pool={pool})")
                try:
                    out = self._call_model(spec, model_name, prompt, cwd, allow_tools, timeout)
                    self.log(f"  <- [{role}] succeeded with {model_name}")
                    return StepResult(output=out, model_name=model_name, pool=pool, fallback_notes=fallback_notes)
                except RateLimitError as exc:
                    reason = str(exc)[:160]
                    reset = parse_reset_time(str(exc))
                    retry_at = reset.timestamp() + 60 if reset else time.time() + self.cooldown_sec
                    self.exhausted_pools[pool] = (retry_at, reason)
                    note = (f"{model_name} hit rate limit (pool '{pool}' paused until "
                            f"{dt.datetime.fromtimestamp(retry_at).strftime('%H:%M')})")
                    fallback_notes.append(note)
                    self.log(f"  !! {note}: {reason}")
                except ModelExecutionError as exc:
                    fallback_notes.append(f"{model_name} failed: {str(exc)[-300:]}")
                    self.log(f"  !! {model_name} failed: {exc}")

            # Whole chain failed. Waiting only helps for pools that are paused on a quota.
            pools = {self.models[m]["pool"] for m in chain if m in self.models}
            waits = [self.exhausted_pools[p][0] for p in pools if p in self.exhausted_pools]
            if waits and (self.deadline is None or min(waits) < self.deadline):
                self._sleep_until(min(waits), f"all '{role}' models unavailable; waiting for a quota reset")
                continue
            raise RuntimeError(f"All models exhausted/failed for role '{role}': {'; '.join(fallback_notes)}")

    def _run_cli(self, spec: dict[str, Any], prompt: str, cwd: Path, timeout: int) -> str:
        raw_cmd = spec["cmd"]
        binary = raw_cmd[0]
        if shutil.which(binary) is None:
            raise ModelExecutionError(f"CLI binary '{binary}' not found in PATH")

        cmd = [part.replace("{prompt}", prompt) for part in raw_cmd]
        try:
            res = run_shell(cmd, cwd=cwd, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ModelExecutionError(f"Timed out after {timeout}s") from exc

        combined = f"{res.stdout}\n{res.stderr}"
        if self._is_rate_limit(res.returncode, combined):
            raise RateLimitError(res.stderr.strip() or res.stdout.strip() or f"exit {res.returncode}")

        if res.returncode != 0:
            detail = f"{res.stderr.strip()}\n{res.stdout.strip()}".strip()
            raise ModelExecutionError(f"exit {res.returncode}: ...{detail[-800:]}")

        return res.stdout.strip()

    def _run_openai_api(
        self,
        spec: dict[str, Any],
        prompt: str,
        cwd: Path,
        timeout: int,
        allow_tools: bool,
    ) -> str:
        api_key = os.environ.get(spec["api_key_env"], "").strip()
        base_url = os.environ.get(spec.get("base_url_env", ""), "").strip() or spec.get("default_base_url", "").strip()
        if not api_key or not base_url:
            raise ModelExecutionError(
                f"Missing env {spec['api_key_env']} or {spec.get('base_url_env')}"
            )

        url = base_url.rstrip("/") + "/chat/completions"
        model_id = spec["model"]
        effort = spec.get("reasoning_effort")
        max_rounds = int(spec.get("max_tool_rounds", 1)) if allow_tools else 1

        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "You are an autonomous coding agent working strictly inside the provided repository worktree. "
                    "Be concise, accurate, and verify changes with tests."
                ),
            },
            {"role": "user", "content": prompt},
        ]
        tools = self._tool_schemas() if (allow_tools and max_rounds > 1) else None
        deadline = time.time() + timeout

        for _ in range(max_rounds):
            remaining = max(10, int(deadline - time.time()))
            payload: dict[str, Any] = {"model": model_id, "messages": messages}
            if effort:
                payload["reasoning_effort"] = effort
            if tools:
                payload["tools"] = tools

            resp = self._post_json(url, api_key, payload, timeout=remaining, allow_drop_effort=bool(effort))
            choice = resp["choices"][0]
            msg = choice["message"]
            tool_calls = msg.get("tool_calls") or []

            if not tool_calls or not tools:
                return (msg.get("content") or "").strip()

            messages.append(msg)
            for tc in tool_calls:
                fn = tc["function"]["name"]
                raw_args = tc["function"].get("arguments") or "{}"
                try:
                    args = json.loads(raw_args)
                except json.JSONDecodeError:
                    args = {}
                tool_out = self._exec_local_tool(fn, args, cwd)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": tool_out[:12000],
                    }
                )

        raise ModelExecutionError(f"Exceeded max_tool_rounds={max_rounds} without final response")

    def _post_json(
        self,
        url: str,
        api_key: str,
        payload: dict[str, Any],
        timeout: int,
        allow_drop_effort: bool,
    ) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            if exc.code in (429, 402) or self._is_rate_limit(exc.code, body):
                raise RateLimitError(f"HTTP {exc.code}: {body[:200]}") from exc
            if exc.code == 400 and allow_drop_effort and "reasoning_effort" in payload:
                retry_payload = dict(payload)
                retry_payload.pop("reasoning_effort", None)
                return self._post_json(url, api_key, retry_payload, timeout, allow_drop_effort=False)
            raise ModelExecutionError(f"HTTP {exc.code}: {body[:300]}") from exc
        except Exception as exc:
            raise ModelExecutionError(str(exc)) from exc

    @staticmethod
    def _tool_schemas() -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "list_files",
                    "description": "List files in a directory relative to the repo root.",
                    "parameters": {
                        "type": "object",
                        "properties": {"path": {"type": "string", "default": "."}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": "Read a text file relative to the repo root.",
                    "parameters": {
                        "type": "object",
                        "properties": {"path": {"type": "string"}},
                        "required": ["path"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "write_file",
                    "description": "Write full content to a file relative to the repo root.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string"},
                            "content": {"type": "string"},
                        },
                        "required": ["path", "content"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_shell",
                    "description": "Run a shell command inside the worktree (git push is forbidden).",
                    "parameters": {
                        "type": "object",
                        "properties": {"command": {"type": "string"}},
                        "required": ["command"],
                    },
                },
            },
        ]

    @staticmethod
    def _safe_resolve(cwd: Path, rel_path: str) -> Path:
        target = (cwd / rel_path).resolve()
        root = cwd.resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"Path escapes worktree: {rel_path}")
        if ".overnight" in target.relative_to(root).parts:
            raise ValueError("Modifying .overnight/ is forbidden")
        return target

    def _exec_local_tool(self, name: str, args: dict[str, Any], cwd: Path) -> str:
        try:
            if name == "list_files":
                target = self._safe_resolve(cwd, args.get("path", "."))
                items = sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir())
                return "\n".join(items[:200])
            if name == "read_file":
                target = self._safe_resolve(cwd, args["path"])
                return target.read_text(encoding="utf-8")[:24000]
            if name == "write_file":
                target = self._safe_resolve(cwd, args["path"])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(args["content"], encoding="utf-8")
                return f"Wrote {args['path']}"
            if name == "run_shell":
                command = str(args.get("command", ""))
                if re.search(r"\bgit\s+push\b", command) or re.search(r"\brm\s+-rf\b", command):
                    return "BLOCKED: git push and rm -rf are forbidden in overnight runs."
                res = run_shell(command, cwd=cwd, timeout=180, shell=True)
                return f"[exit={res.returncode}]\n{res.stdout}\n{res.stderr}".strip()
            return f"Unknown tool: {name}"
        except Exception as exc:
            return f"Tool error: {exc}"


def send_herdr_notification(title: str, body: str) -> None:
    herdr = shutil.which("herdr")
    if not herdr:
        return
    try:
        subprocess.run(
            [herdr, "notification", "send", "--title", title, "--body", body],
            capture_output=True,
            timeout=5,
        )
    except Exception:
        pass


def doctor(config: dict[str, Any]) -> int:
    print("=== Overnight Runner Doctor ===\n")
    ok = True
    git_bin = shutil.which("git")
    print(f"[{'OK' if git_bin else 'MISSING'}] git -> {git_bin or 'not found'}")
    herdr_bin = shutil.which("herdr")
    print(f"[{'OK' if herdr_bin else 'INFO'}] herdr -> {herdr_bin or 'not found (optional)'}")
    print(f"[{'OK' if TASKS_PATH.exists() else 'MISSING'}] TASKS.md -> {TASKS_PATH}")

    print("\n--- Configured Models ---")
    for name, spec in config.get("models", {}).items():
        enabled = spec.get("enabled", True)
        pool = spec.get("pool")
        if not enabled:
            print(f"[DISABLED] {name} (pool={pool})")
            continue
        if spec["type"] == "cli":
            bin_name = spec["cmd"][0]
            found = shutil.which(bin_name)
            status = "OK" if found else "MISSING"
            if not found:
                ok = False
            print(f"[{status}] {name} (pool={pool}) -> {found or bin_name + ' not in PATH'}")
        elif spec["type"] == "openai_api":
            key_set = bool(os.environ.get(spec["api_key_env"], "").strip())
            url_val = os.environ.get(spec.get("base_url_env", ""), "").strip() or spec.get("default_base_url", "")
            status = "OK" if (key_set and url_val) else "MISSING_ENV"
            print(
                f"[{status}] {name} (pool={pool}) -> "
                f"{spec['api_key_env']}={'set' if key_set else 'unset'}, url={url_val or 'unset'}"
            )
    print("\n--- Chains ---")
    for role, chain in config.get("chains", {}).items():
        print(f"  {role:10s}: {' -> '.join(chain)}")
    return 0 if ok else 1


def check_budget(tasks: list[TaskItem], min_budget: int, max_budget: int) -> list[str]:
    """Print the queue's estimated total against the [min, max] run window; return blocking errors."""
    errors: list[str] = []
    total = sum(t.estimate_min or 0 for t in tasks)
    missing = [t.task_id for t in tasks if t.estimate_min is None]
    print(f"Estimated total: {fmt_min(total)}  (allowed run window: {fmt_min(min_budget)} - {fmt_min(max_budget)})")
    if missing:
        errors.append(f"missing Estimate for: {', '.join(missing)}")
    if total < min_budget:
        errors.append(f"queue is only {fmt_min(total)}; add tasks until the total is at least {fmt_min(min_budget)}")
    if total > max_budget:
        print(f"  NOTE: queue exceeds {fmt_min(max_budget)}; lowest-priority tasks will be left for next time.")
    for e in errors:
        print(f"  ERROR: {e}")
    return errors


def render_summary(rows: list[dict[str, Any]], run_minutes: float) -> str:
    """Per-run table of estimate vs actual, used to calibrate future estimates."""
    lines = [
        "## Run Summary (estimate vs actual)",
        "| Task | Depends | Status | Estimate | Actual | Actual/Est |",
        "|---|---|---|---|---|---|",
    ]
    est_sum = act_sum = 0.0
    for r in rows:
        est, act = r["estimate"], r["actual"]
        ratio = f"{act / est:.2f}" if (est and act is not None) else "-"
        if est and act is not None:
            est_sum += est
            act_sum += act
        lines.append(
            f"| {r['task_id']} | {r['depends'] or '-'} | {r['status']} | "
            f"{fmt_min(est) if est is not None else '-'} | {fmt_min(act) if act is not None else '-'} | {ratio} |"
        )
    ratio_all = f"{act_sum / est_sum:.2f}" if est_sum else "-"
    lines.append(
        f"\n- **Run wall-clock**: {fmt_min(run_minutes)}; tasks that ran took {fmt_min(act_sum)} "
        f"vs {fmt_min(est_sum)} estimated (overall Actual/Est = {ratio_all})."
    )
    lines.append("- Tasks not run stay `[ ]` in TASKS.md.")
    return "\n".join(lines)


def append_report(section: str) -> None:
    if not REPORT_PATH.exists():
        REPORT_PATH.write_text("# Overnight Morning Report\n\n", encoding="utf-8")
    with REPORT_PATH.open("a", encoding="utf-8") as f:
        f.write(section.rstrip() + "\n\n")


def run_task(
    task: TaskItem,
    router: ModelRouter,
    run_tag: str,
    run_dir: Path,
    default_gates: list[str],
) -> tuple[str, str]:
    task_dir = run_dir / task.task_id
    task_dir.mkdir(parents=True, exist_ok=True)
    gate_cmds = task.gate_commands or default_gates
    models_used: list[str] = []
    fallbacks: list[str] = []

    router.log(f"\n========== TASK {task.task_id}: {task.title} ==========")
    base = task_branch(task.depends_on, run_tag) if task.depends_on else task.base_branch
    wt_path, branch = ensure_worktree(task.task_id, run_tag, base)
    router.log(f"Created worktree: {wt_path} (branch: {branch}, base: {base or 'HEAD'})")

    # 1. Planner
    planner_prompt = load_prompt(
        "planner",
        task_id=task.task_id,
        task_title=task.title,
        task_body=task.body,
    )
    plan_res = router.invoke("planner", planner_prompt, cwd=wt_path, allow_tools=False)
    models_used.append(f"Planner={plan_res.model_name}")
    fallbacks.extend(plan_res.fallback_notes)
    (task_dir / "PLAN.md").write_text(plan_res.output, encoding="utf-8")

    # 2. Worker Implementation + Gate (max 1 gate-fix retry)
    gate_ok = False
    gate_out = ""
    prev_fail = ""
    for attempt in range(1, 3):
        worker_prompt = load_prompt(
            "worker",
            task_id=task.task_id,
            task_title=task.title,
            task_body=task.body,
            plan=plan_res.output,
            previous_failure_context=prev_fail,
        )
        w_res = router.invoke("worker", worker_prompt, cwd=wt_path, allow_tools=True)
        models_used.append(f"Worker#{attempt}={w_res.model_name}")
        fallbacks.extend(w_res.fallback_notes)
        (task_dir / f"worker_attempt_{attempt}.md").write_text(w_res.output, encoding="utf-8")

        gate_ok, gate_out = run_gate(wt_path, gate_cmds)
        (task_dir / f"gate_attempt_{attempt}.log").write_text(gate_out, encoding="utf-8")
        if gate_ok:
            break
        prev_fail = f"Previous Gate Check FAILED. Fix these errors:\n```\n{gate_out[-4000:]}\n```"
        router.log(f"  !! Gate failed on attempt {attempt}; retrying worker once")

    if not gate_ok:
        commit_worktree(wt_path, f"overnight({task.task_id}): WIP (gate failed)")
        summary = (
            f"## {task.task_id}: {task.title}\n"
            f"- **Status**: `FAILED_GATE`\n"
            f"- **Branch / Worktree**: `{branch}` (`{wt_path}`)\n"
            f"- **Models**: {', '.join(models_used)}\n"
            f"- **Notes**: Local test/lint gate failed after 2 worker attempts. See `{task_dir / 'gate_attempt_2.log'}`.\n"
        )
        return "FAILED_GATE", summary

    # 3 & 4. Review Round 1 -> Worker Triage & Fix 1
    r1_verdict = "PASS"
    r2_verdict = "SKIPPED"
    triage_notes: list[str] = []

    diff_r1 = get_git_diff(wt_path)
    rev1_prompt = load_prompt(
        "reviewer",
        round_num="1",
        task_id=task.task_id,
        task_title=task.title,
        plan=plan_res.output,
        gate_output=gate_out[-3000:],
        prior_triage_section="",
        git_diff=diff_r1,
    )
    rev1_res = router.invoke("reviewer", rev1_prompt, cwd=wt_path, allow_tools=False)
    models_used.append(f"ReviewR1={rev1_res.model_name}")
    fallbacks.extend(rev1_res.fallback_notes)
    (task_dir / "review_r1.md").write_text(rev1_res.output, encoding="utf-8")
    r1_verdict = parse_verdict(rev1_res.output)

    if r1_verdict == "CHANGES_REQUESTED":
        triage1_prompt = load_prompt(
            "triage",
            round_num="1",
            plan=plan_res.output,
            review_feedback=rev1_res.output,
        )
        t1_res = router.invoke("worker", triage1_prompt, cwd=wt_path, allow_tools=True)
        models_used.append(f"TriageFix1={t1_res.model_name}")
        fallbacks.extend(t1_res.fallback_notes)
        (task_dir / "triage_r1.md").write_text(t1_res.output, encoding="utf-8")
        triage_notes.append(t1_res.output.strip())

        gate_ok, gate_out = run_gate(wt_path, gate_cmds)
        (task_dir / "gate_after_r1.log").write_text(gate_out, encoding="utf-8")

        # 5 & 6. Review Round 2 -> Worker Triage & Fix 2 -> Hard Stop
        if gate_ok:
            diff_r2 = get_git_diff(wt_path)
            rev2_prompt = load_prompt(
                "reviewer",
                round_num="2",
                task_id=task.task_id,
                task_title=task.title,
                plan=plan_res.output,
                gate_output=gate_out[-3000:],
                prior_triage_section=f"Prior Triage (Round 1):\n{t1_res.output[:4000]}\n",
                git_diff=diff_r2,
            )
            rev2_res = router.invoke("reviewer", rev2_prompt, cwd=wt_path, allow_tools=False)
            models_used.append(f"ReviewR2={rev2_res.model_name}")
            fallbacks.extend(rev2_res.fallback_notes)
            (task_dir / "review_r2.md").write_text(rev2_res.output, encoding="utf-8")
            r2_verdict = parse_verdict(rev2_res.output)

            if r2_verdict == "CHANGES_REQUESTED":
                triage2_prompt = load_prompt(
                    "triage",
                    round_num="2",
                    plan=plan_res.output,
                    review_feedback=rev2_res.output,
                )
                t2_res = router.invoke("worker", triage2_prompt, cwd=wt_path, allow_tools=True)
                models_used.append(f"TriageFix2={t2_res.model_name}")
                fallbacks.extend(t2_res.fallback_notes)
                (task_dir / "triage_r2.md").write_text(t2_res.output, encoding="utf-8")
                triage_notes.append(t2_res.output.strip())

                gate_ok, gate_out = run_gate(wt_path, gate_cmds)
                (task_dir / "gate_after_r2.log").write_text(gate_out, encoding="utf-8")

    # 7. Hard Stop & Commit
    commit_worktree(wt_path, f"overnight({task.task_id}): {task.title}")
    final_status = "READY_TO_MERGE" if gate_ok else "NEEDS_HUMAN"
    fb_line = "; ".join(fallbacks) if fallbacks else "None"
    triage_excerpt = "\n".join(triage_notes)[-1200:] if triage_notes else "No changes requested."

    summary = (
        f"## {task.task_id}: {task.title}\n"
        f"- **Status**: `{final_status}` (R1={r1_verdict}, R2={r2_verdict}, Gate={'PASS' if gate_ok else 'FAIL'})\n"
        f"- **Branch / Worktree**: `{branch}` (`{wt_path}`)\n"
        f"- **Models**: {', '.join(models_used)}\n"
        f"- **Fallbacks / Rate Limits**: {fb_line}\n"
        f"- **Artifacts**: `{task_dir}`\n\n"
        f"<details><summary>Triage Summary (Accepted / Rejected Over-defensive Items)</summary>\n\n"
        f"{triage_excerpt}\n\n</details>\n"
    )
    return final_status, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Overnight autonomous coding pipeline")
    parser.add_argument("--doctor", action="store_true", help="Check CLIs, env vars, and chains without running")
    parser.add_argument("--dry-run", action="store_true", help="Parse TASKS.md and show execution plan only")
    parser.add_argument("--task", action="append",
                        help="Run only these task ids (repeatable): a manual rerun, exempt from the 4h minimum")
    args = parser.parse_args()

    load_dotenv(ENV_PATH)
    config = json.loads(MODELS_PATH.read_text(encoding="utf-8"))

    if args.doctor:
        return doctor(config)

    try:
        tasks = parse_tasks(TASKS_PATH)
        defaults = config.get("defaults", {})
        min_budget = parse_duration_min(defaults.get("run_budget_min", "4h"))
        max_budget = parse_duration_min(defaults.get("run_budget_max", "8h"))
    except ValueError as exc:
        print(f"ERROR: {exc}")
        return 2
    if args.task:
        unknown = set(args.task) - {t.task_id for t in tasks}
        if unknown:
            print(f"ERROR: not pending [ ] tasks: {', '.join(sorted(unknown))}")
            return 2
        tasks = [t for t in tasks if t.task_id in args.task]
        for t in tasks:
            if t.depends_on and t.depends_on not in args.task:
                print(f"ERROR: '{t.task_id}' depends on pending task '{t.depends_on}'; add --task {t.depends_on} "
                      f"or mark it [r] if it already finished.")
                return 2

    if not tasks:
        print(f"No unchecked [ ] tasks found in {TASKS_PATH}.")
        return 0

    if args.dry_run:
        print(f"Found {len(tasks)} pending task(s) in {TASKS_PATH}:")
        for t in tasks:
            gates = t.gate_commands or config.get("defaults", {}).get("gate_commands", [])
            est = fmt_min(t.estimate_min) if t.estimate_min is not None else "NO ESTIMATE"
            dep = f" (after {t.depends_on})" if t.depends_on else (f" (from {t.base_branch})" if t.base_branch else "")
            print(f"  - {t.task_id}{dep}: {t.title} [{est}] (gates: {gates or 'none'})")
        print()
        budget_errors = check_budget(tasks, min_budget, max_budget) if not args.task else []
        print("\nChains:")
        for role, chain in config.get("chains", {}).items():
            print(f"  {role:10s}: {' -> '.join(chain)}")
        return 1 if budget_errors else 0

    # A --task run is a manual retry, so the minimum-length rule does not apply to it.
    if not args.task and check_budget(tasks, min_budget, max_budget):
        print("Refusing to start: fix TASKS.md (see errors above), then re-run --dry-run.")
        return 1

    run_tag = dt.datetime.now().strftime("%Y%m%d-%H%M")
    run_dir = RUNS_DIR / run_tag
    run_dir.mkdir(parents=True, exist_ok=True)
    router = ModelRouter(config, log_file=run_dir / "runner.log")
    default_gates = config.get("defaults", {}).get("gate_commands", [])

    run_start = time.time()
    router.deadline = run_start + max_budget * 60
    append_report(
        f"---\n### Run `{run_tag}` ({len(tasks)} tasks, max {fmt_min(max_budget)})\n"
    )
    results: dict[str, str] = {}
    rows: list[dict[str, Any]] = []

    for task in tasks:
        row: dict[str, Any] = {
            "task_id": task.task_id, "depends": task.depends_on, "estimate": task.estimate_min, "actual": None,
        }
        rows.append(row)
        remaining_min = max_budget - (time.time() - run_start) / 60
        dep_status = results.get(task.depends_on) if task.depends_on else None
        if task.depends_on and dep_status != "READY_TO_MERGE":
            row["status"] = f"BLOCKED ({task.depends_on}: {dep_status or 'not run'})"
        elif remaining_min <= 0 or (task.estimate_min is not None and task.estimate_min > remaining_min):
            row["status"] = f"SKIPPED_BUDGET ({fmt_min(max(remaining_min, 0))} left)"
        if "status" in row:
            results[task.task_id] = row["status"].split()[0]
            router.log(f"  -- not starting {task.task_id}: {row['status']}")
            continue

        started = time.time()
        try:
            status, summary = run_task(task, router, run_tag, run_dir, default_gates)
            append_report(summary)
        except Exception as exc:
            router.log(f"  !! TASK {task.task_id} ABORTED: {exc}")
            status = "ERROR"
            append_report(
                f"## {task.task_id}: {task.title}\n"
                f"- **Status**: `ERROR / QUOTA_EXHAUSTED`\n"
                f"- **Reason**: `{exc}`\n"
            )
        results[task.task_id] = status
        row["status"] = status
        row["actual"] = (time.time() - started) / 60

    append_report(render_summary(rows, (time.time() - run_start) / 60))
    statuses = [f"{r['task_id']}={r['status'].split()[0]}" for r in rows]

    if config.get("defaults", {}).get("herdr_notify", True):
        send_herdr_notification("Overnight Run Complete", ", ".join(statuses))

    router.log(f"\nDone! Report written to {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
