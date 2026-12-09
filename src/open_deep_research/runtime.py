"""Single-machine durable task runner, independent of research-specific policy."""

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import time
import traceback
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv


@contextmanager
def task_lock(path):
    """Use an OS lock that is automatically released if a worker is killed."""
    handle = path.open("a+b")
    handle.seek(0)
    if path.stat().st_size == 0:
        handle.write(b"0")
        handle.flush()
    handle.seek(0)
    acquired = False
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        acquired = True
        yield
    except OSError as exc:
        if not acquired:
            raise RuntimeError("Task is already running in another worker") from exc
        raise
    finally:
        if acquired:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


class TaskStore:
    """Keep task metadata and append-only events separate from graph checkpoints."""

    def __init__(self, root=".research_tasks"):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = self.root / "tasks.sqlite"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, prompt TEXT NOT NULL, settings TEXT NOT NULL,
                    status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                    elapsed REAL NOT NULL DEFAULT 0, error TEXT
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
                    timestamp REAL NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL
                );
            """)

    def connect(self):
        """Open a short-lived metadata connection."""
        return sqlite3.connect(self.database, timeout=15)

    def create(self, prompt, settings=None):
        """Persist a new task with explicit settings overriding environment defaults."""
        from open_deep_research.configuration import Configuration
        task_id = uuid4().hex
        if not prompt.strip():
            raise ValueError("Research task cannot be empty")
        raw = dict(settings or {})
        unknown = set(raw) - set(Configuration.model_fields)
        if unknown:
            raise ValueError("Unknown task settings: " + ", ".join(sorted(unknown)))
        # Resolve the initial environment once and freeze non-secret execution settings.
        defaults = Configuration.from_runnable_config({}).model_dump(mode="json")
        options = Configuration(**{**defaults, **raw}).model_dump(mode="json")
        options["artifacts_dir"] = str(self.root)
        options["allow_clarification"] = False
        # The local runner does not carry hosted authentication state.
        if (options.get("mcp_config") or {}).get("auth_required"):
            raise ValueError("Authenticated MCP is not supported by the local task runner")
        from open_deep_research.execution import safe_text
        serialized = json.dumps(options)
        if safe_text(serialized) != serialized:
            raise ValueError("Task settings must not contain API credentials")
        now = time.time()
        with self.connect() as db:
            db.execute("INSERT INTO tasks(id,prompt,settings,status,created,updated) VALUES(?,?,?,?,?,?)", (task_id, prompt, json.dumps(options), "pending", now, now))
        self.event(task_id, "created", {"role": "researcher"})
        return task_id

    def get(self, task_id):
        """Read a task, detecting abandoned workers using the OS lock."""
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown task ID")
        task = dict(row)
        task["settings"] = json.loads(task["settings"])
        if task["status"] == "running":
            try:
                with task_lock(self.directory(task_id) / "worker.lock"):
                    task["status"] = "interrupted"
            except RuntimeError:
                pass
        task["directory"] = str(self.directory(task_id))
        return task

    def directory(self, task_id):
        """Resolve this task's safe local workspace."""
        key = hashlib.sha256(task_id.encode()).hexdigest()[:32]
        path = self.root / key
        path.mkdir(parents=True, exist_ok=True)
        return path

    def update(self, task_id, **values):
        """Update only execution lifecycle fields."""
        allowed = {"status", "elapsed", "error"}
        if set(values) - allowed:
            raise ValueError("Invalid task update")
        values["updated"] = time.time()
        with self.connect() as db:
            db.execute("UPDATE tasks SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?", (*values.values(), task_id))

    def event(self, task_id, kind, payload):
        """Append a redacted execution event."""
        from open_deep_research.execution import safe_text
        with self.connect() as db:
            db.execute("INSERT INTO events(task_id,timestamp,kind,payload) VALUES(?,?,?,?)", (task_id, time.time(), kind, safe_text(json.dumps(payload, ensure_ascii=False, default=str))))

    def events(self, task_id):
        """Read the persisted execution timeline in order."""
        self.get(task_id)
        with self.connect() as db:
            return [{"seq": seq, "timestamp": ts, "kind": kind, "payload": json.loads(payload)} for seq, ts, kind, payload in db.execute("SELECT seq,timestamp,kind,payload FROM events WHERE task_id=? ORDER BY seq", (task_id,))]


async def run_task(store, task_id, *, builder=None):
    """Resume the latest durable checkpoint; credentials are read at execution time."""
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    if builder is None:
        from open_deep_research.deep_researcher import deep_researcher_builder
        builder = deep_researcher_builder
    task = store.get(task_id)
    directory = store.directory(task_id)
    with task_lock(directory / "worker.lock"):
        if task["status"] in {"completed", "partial"}:
            return task
        remaining = task["settings"]["task_timeout_seconds"] - task["elapsed"]
        if remaining <= 0:
            store.update(task_id, status="failed", error="Task execution budget exhausted")
            return store.get(task_id)
        started = time.monotonic()
        async def heartbeat():
            while True:
                await asyncio.sleep(1)
                store.update(task_id, elapsed=task["elapsed"] + time.monotonic() - started)
        heartbeat_task = asyncio.create_task(heartbeat())
        store.update(task_id, status="running", error=None)
        store.event(task_id, "worker_started", {"pid": os.getpid(), "previous_status": task["status"], "remaining_seconds": remaining})
        config = {"configurable": {**task["settings"], "thread_id": task_id, "research_execution_id": task_id}, "recursion_limit": 100}
        # Configuration normally gives env priority. A resumed task keeps its saved budgets.
        from open_deep_research.configuration import frozen_task_settings
        token = frozen_task_settings.set(task["settings"])
        try:
            async with AsyncSqliteSaver.from_conn_string(str(directory / "checkpoints.sqlite")) as saver:
                graph = builder.compile(checkpointer=saver)
                snapshot = await graph.aget_state(config)
                store.event(task_id, "checkpoint_loaded", {"has_checkpoint": bool(snapshot.created_at), "next": list(snapshot.next), "checkpoint": snapshot.config.get("configurable", {}).get("checkpoint_id") if snapshot.config else None})
                data = None if snapshot.created_at else {"messages": [{"role": "user", "content": task["prompt"]}]}
                async with asyncio.timeout(remaining):
                    async for event in graph.astream_events(data, config, version="v2", durability="sync"):
                        kind = event.get("event", "")
                        if kind.endswith(("_start", "_end", "_error")):
                            payload = {"name": event.get("name"), "run_id": str(event.get("run_id")), "parent_ids": event.get("parent_ids", [])}
                            if kind == "on_tool_start":
                                payload["input"] = event.get("data", {}).get("input")
                            if kind == "on_tool_end":
                                payload["output_chars"] = len(str(event.get("data", {}).get("output", "")))
                            if kind == "on_chat_model_end":
                                output = event.get("data", {}).get("output")
                                payload["usage"] = getattr(output, "usage_metadata", None)
                            store.event(task_id, kind, payload)
                    final = await graph.aget_state(config)
                report = final.values.get("final_report", "")
                if not report:
                    raise RuntimeError("Graph ended without a report")
                from open_deep_research.execution import persist_artifact
                await asyncio.to_thread(persist_artifact, config, "result", "final", {"report": report, "quality": final.values.get("quality", {})})
                # Export directly usable Markdown in addition to structured artifacts.
                path = directory / "report.md"
                temporary = directory / "report.md.tmp"
                from open_deep_research.execution import safe_text
                temporary.write_text(safe_text(str(report)), encoding="utf-8")
                os.replace(temporary, path)
                quality = final.values.get("quality", {})
                store.update(task_id, status="completed" if quality.get("passed", False) else "partial")
                store.event(task_id, "finished", {"quality": quality, "report": str(path)})
        except (asyncio.CancelledError, KeyboardInterrupt):
            store.update(task_id, status="interrupted", error="Worker interrupted")
            store.event(task_id, "interrupted", {})
            raise
        except Exception as exc:
            from open_deep_research.execution import safe_text
            store.update(task_id, status="failed", error=safe_text(f"{type(exc).__name__}: {exc}"))
            store.event(task_id, "failed", {"error": safe_text(str(exc)), "type": type(exc).__name__, "traceback": safe_text(traceback.format_exc())})
        finally:
            heartbeat_task.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat_task
            store.update(task_id, elapsed=task["elapsed"] + time.monotonic() - started)
            frozen_task_settings.reset(token)
    return store.get(task_id)


def main():
    """Expose task operations without requiring a hosted UI or external scheduler."""
    load_dotenv()
    parser = argparse.ArgumentParser(description="Durable research employee")
    parser.add_argument("--root", default=".research_tasks")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("prompt")
    create.add_argument("--settings", help="JSON file containing non-secret Configuration values")
    for name in ["run", "resume", "status", "events"]:
        commands.add_parser(name).add_argument("task_id")
    commands.add_parser("list")
    args = parser.parse_args()
    store = TaskStore(args.root)
    try:
        if args.command == "create":
            settings = json.loads(Path(args.settings).read_text(encoding="utf-8")) if args.settings else {}
            result = {"task_id": store.create(args.prompt, settings)}
        elif args.command in {"run", "resume"}:
            result = asyncio.run(run_task(store, args.task_id))
        elif args.command == "status":
            result = store.get(args.task_id)
        elif args.command == "events":
            result = store.events(args.task_id)
        else:
            with store.connect() as db:
                ids = [row[0] for row in db.execute("SELECT id FROM tasks ORDER BY created DESC")]
            result = [{key: task[key] for key in ["id", "status", "elapsed", "error"]} for task in map(store.get, ids)]
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        if isinstance(result, dict) and result.get("status") == "failed":
            raise SystemExit(1)
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (ValueError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
