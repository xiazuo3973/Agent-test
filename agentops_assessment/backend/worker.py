from __future__ import annotations

from typing import Any

from agentops_assessment.agent.executor import Executor
from agentops_assessment.agent.planner import Planner
from agentops_assessment.agent.tools import ToolRegistry
from agentops_assessment.backend import database


def execute_run(run_id: str) -> None:
    """Background run entry point."""
    with database.connect() as conn:
        database.init_db(conn)
        run = conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not run or run["status"] == "completed":
            return
        conn.execute(
            "UPDATE runs SET status = ?, started_at = ? WHERE id = ?",
            ("running", database.now_iso(), run_id),
        )
        conn.commit()

    try:
        with database.connect() as conn:
            database.init_db(conn)
            row = conn.execute(
                """
                SELECT runs.id, runs.requested_by, tasks.prompt
                FROM runs
                JOIN tasks ON tasks.id = runs.task_id
                WHERE runs.id = ?
                """,
                (run_id,),
            ).fetchone()
            if not row:
                return
            user = conn.execute("SELECT * FROM users WHERE id = ?", (row["requested_by"],)).fetchone()
            permissions = database.decode_json(user["permissions_json"], []) if user else []
            prompt = row["prompt"]

        plan = Planner().create_plan(prompt)
        intent = plan[0].intent if plan else "unsupported"
        step_seq = {step.id: index for index, step in enumerate(plan, start=1)}
        with database.connect() as step_conn:
            database.init_db(step_conn)
            for step in plan:
                existing = step_conn.execute(
                    """
                    SELECT status
                    FROM run_steps
                    WHERE run_id = ? AND step_id = ?
                    """,
                    (run_id, step.id),
                ).fetchone()
                if existing and existing["status"] == "completed":
                    continue
                database.upsert_run_step(
                    step_conn,
                    run_id,
                    step.id,
                    step_seq[step.id],
                    step.tool_name,
                    "pending",
                )
        registry = ToolRegistry.with_default_clients(retry_attempts=2)

        def get_completed_step(step) -> dict[str, Any] | None:
            with database.connect() as step_conn:
                database.init_db(step_conn)
                return database.get_completed_step_output(step_conn, run_id, step.id)

        def record_step_update(
            step,
            status: str,
            args: dict[str, Any],
            output: dict[str, Any] | None,
            attempts: int,
            error: Exception | None,
        ) -> None:
            with database.connect() as step_conn:
                database.init_db(step_conn)
                database.upsert_run_step(
                    step_conn,
                    run_id,
                    step.id,
                    step_seq[step.id],
                    step.tool_name,
                    status,
                    attempts=attempts,
                    input_payload=args,
                    output_payload=output,
                    error=error.__class__.__name__ if error else None,
                )

        def approval_create_already_logged(conn, draft_id: str | None) -> bool:
            if not draft_id:
                return False
            rows = conn.execute(
                """
                SELECT payload_json
                FROM audit_logs
                WHERE action = 'approval.draft.create'
                """
            ).fetchall()
            return any(
                database.decode_json(row["payload_json"], {}).get("approval_draft_id") == draft_id
                for row in rows
            )

        def record_tool_call(
            tool_name: str,
            args: dict[str, Any],
            output: dict[str, Any] | None,
            attempts: int,
            error: Exception | None,
        ) -> None:
            payload: dict[str, Any] = {
                "args": database.redact(args),
                "attempts": attempts,
                "status": "failed" if error else "completed",
            }
            if error:
                payload["error"] = error.__class__.__name__
            else:
                payload["output"] = database.redact(output or {})
            with database.connect() as event_conn:
                database.init_db(event_conn)
                database.insert_run_event(
                    event_conn,
                    run_id,
                    "tool.call",
                    payload,
                    tool_name=tool_name,
                )
                database.insert_audit_log(
                    event_conn,
                    actor_id=row["requested_by"],
                    action="tool.call",
                    resource=run_id,
                    payload={
                        "tool_name": tool_name,
                        "attempts": attempts,
                        "status": "failed" if error else "completed",
                        "intent": intent,
                    },
                    decision="deny" if error else "allow",
                )
                if tool_name == "oa.create_approval_draft" and not error:
                    draft_id = (output or {}).get("approval_draft_id")
                    if not approval_create_already_logged(event_conn, draft_id):
                        database.insert_audit_log(
                            event_conn,
                            actor_id=row["requested_by"],
                            action="approval.draft.create",
                            resource=run_id,
                            payload={
                                "tool_name": tool_name,
                                "sku": args.get("sku"),
                                "approval_draft_id": draft_id,
                            },
                        )

        state = Executor(registry).execute(
            run_id,
            plan,
            {
                "prompt": prompt,
                "user_permissions": permissions,
                "get_completed_step": get_completed_step,
                "on_step_update": record_step_update,
                "on_tool_call": record_tool_call,
            },
        )
        with database.connect() as conn:
            database.init_db(conn)
            conn.execute(
                """
                UPDATE runs
                SET status = ?, result_json = ?, token_cost = ?, finished_at = ?
                WHERE id = ?
                """,
                (
                    state.status,
                    database.encode_json(database.redact(state.result)),
                    max(1, len(prompt.split())) + 24,
                    database.now_iso(),
                    run_id,
                ),
            )
            conn.commit()
    except Exception as exc:
        with database.connect() as conn:
            database.init_db(conn)
            conn.execute(
                """
                UPDATE runs
                SET status = ?, error = ?, finished_at = ?
                WHERE id = ?
                """,
                ("failed", exc.__class__.__name__, database.now_iso(), run_id),
            )
            conn.commit()
