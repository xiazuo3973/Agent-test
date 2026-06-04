from __future__ import annotations

from typing import Any

from agentops_assessment.agent.planner import PlanStep
from agentops_assessment.agent.state import InMemoryRunStateStore, RunState, StepState
from agentops_assessment.agent.tools import ToolRegistry


class Executor:
    def __init__(
        self,
        registry: ToolRegistry,
        state_store: InMemoryRunStateStore | None = None,
    ) -> None:
        self.registry = registry
        self.state_store = state_store or InMemoryRunStateStore()

    def execute(
        self,
        run_id: str,
        plan: list[PlanStep],
        context: dict[str, Any],
    ) -> RunState:
        """Execute a deterministic tool plan and return public business state."""
        state = RunState(
            run_id=run_id,
            status="running",
            steps=[
                StepState(
                    step_id=step.id,
                    tool_name=step.tool_name,
                    status="pending",
                )
                for step in plan
            ],
        )
        self.state_store.save(state)
        outputs: dict[str, dict[str, Any]] = {}
        on_tool_call = context.get("on_tool_call")
        on_step_update = context.get("on_step_update")
        get_completed_step = context.get("get_completed_step")

        try:
            for step, step_state in zip(plan, state.steps, strict=True):
                args = self._render_args(step.input_template, context, outputs)
                if step.tool_name == "knowledge.search":
                    args["user_permissions"] = context.get("user_permissions", [])
                missing_inputs = [
                    name
                    for name in step.required_inputs
                    if args.get(name) in (None, "")
                ]
                if missing_inputs:
                    missing = ",".join(missing_inputs)
                    raise ValueError(f"missing_required_input:{missing}")

                if get_completed_step:
                    completed_output = get_completed_step(step)
                    if completed_output is not None:
                        outputs[step.tool_name] = completed_output
                        step_state.output = completed_output
                        step_state.status = "completed"
                        self.state_store.save(state)
                        continue

                step_state.status = "running"
                if on_step_update:
                    on_step_update(step, "running", args, None, 0, None)
                self.state_store.save(state)

                output = self.registry.call(step.tool_name, args)
                attempts = self.registry.last_call_attempts.get(step.tool_name, 1)
                outputs[step.tool_name] = output
                step_state.output = output
                step_state.status = "completed"
                if on_step_update:
                    on_step_update(step, "completed", args, output, attempts, None)
                if on_tool_call:
                    on_tool_call(step.tool_name, args, output, attempts, None)
                self.state_store.save(state)

            state.status = "completed"
            state.result = self._build_result(plan, outputs)
            self.state_store.save(state)
            return state
        except Exception as exc:
            state.status = "failed"
            for step_state in state.steps:
                if step_state.status == "running":
                    step_state.status = "failed"
                    step_state.error = exc.__class__.__name__
            if on_step_update:
                on_step_update(
                    step,
                    "failed",
                    args,
                    None,
                    self.registry.last_call_attempts.get(step.tool_name, 1),
                    exc,
                )
            if on_tool_call:
                on_tool_call(
                    step.tool_name,
                    args,
                    None,
                    self.registry.last_call_attempts.get(step.tool_name, 1),
                    exc,
                )
            self.state_store.save(state)
            raise

    def _render_args(
        self,
        template: dict[str, Any],
        context: dict[str, Any],
        outputs: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        inventory = outputs.get("erp.get_inventory", {})
        values = {
            **context,
            **inventory,
            **outputs.get("bi.get_sales", {}),
            **outputs.get("supplier.get_risk", {}),
        }

        def render(value: Any) -> Any:
            if isinstance(value, str) and value.startswith("$"):
                return values.get(value[1:])
            if isinstance(value, dict):
                return {key: render(item) for key, item in value.items()}
            return value

        args = {key: render(value) for key, value in template.items()}
        return {key: value for key, value in args.items() if value is not None}

    def _build_result(self, plan: list[PlanStep], outputs: dict[str, dict[str, Any]]) -> dict[str, Any]:
        inventory = outputs.get("erp.get_inventory", {})
        sales = outputs.get("bi.get_sales", {})
        knowledge = outputs.get("knowledge.search", {})
        supplier = outputs.get("supplier.get_risk", {})
        approval = outputs.get("oa.create_approval_draft", {})
        executed_tools = [step.tool_name for step in plan]
        intent = plan[0].intent if plan else "unsupported"
        result: dict[str, Any] = {
            "sku": inventory.get("sku"),
            "warehouse": inventory.get("warehouse"),
            "stock_gap": inventory.get("stock_gap"),
            "forecast_units_next_14d": sales.get("forecast_units_next_14d"),
            "supplier_risk": {
                key: supplier.get(key)
                for key in ("supplier_id", "risk_level", "lead_time_days", "recent_delay_count")
                if key in supplier
            },
            "citations": knowledge.get("citations", []),
            "recommended_action": self._recommended_action(intent),
            "executed_tools": executed_tools,
        }
        if sales and not inventory:
            result["sku"] = sales.get("sku")
            result["forecast_units_next_14d"] = sales.get("forecast_units_next_14d")
        if knowledge and not inventory:
            result["citations"] = knowledge.get("citations", [])
            result["filtered_doc_ids"] = knowledge.get("filtered_doc_ids", [])
        if supplier and not inventory:
            result["supplier_risk"] = {
                key: supplier.get(key)
                for key in ("supplier_id", "risk_level", "lead_time_days", "recent_delay_count")
                if key in supplier
            }
        if "approval_draft_id" in approval:
            result["approval_draft_id"] = approval["approval_draft_id"]
        return result

    def _recommended_action(self, intent: str) -> str:
        return {
            "inventory_lookup": "inspect_inventory",
            "sales_forecast_lookup": "inspect_sales_forecast",
            "knowledge_lookup": "search_policy",
            "supplier_risk_lookup": "inspect_supplier_risk",
            "replenishment_analysis": "analyze_inventory",
            "replenishment_recommendation": "analyze_inventory",
            "replenishment_approval_create": "create_replenishment_approval",
        }.get(intent, "analyze_inventory")
