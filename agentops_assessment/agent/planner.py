from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

from agentops_assessment.agent.fake_llm import FakeLLM


SKU_RE = re.compile(r"\bSKU-[A-Za-z0-9_-]+\b", re.IGNORECASE)
SUPPLIER_RE = re.compile(r"\bSUP-[A-Za-z0-9_-]+\b", re.IGNORECASE)

CREATE_APPROVAL_MARKERS = (
    "create approval",
    "create approval draft",
    "create draft",
    "create oa",
    "submit approval",
    "start approval",
    "\u521b\u5efa\u5ba1\u6279",
    "\u521b\u5efa\u5ba1\u6279\u8349\u7a3f",
    "\u521b\u5efa oa",
    "\u521b\u5efaoa",
    "\u521b\u5efa\u8865\u8d27\u5ba1\u6279",
    "\u53d1\u8d77\u5ba1\u6279",
    "\u63d0\u4ea4\u5ba1\u6279",
    "\u5ba1\u6279\u8349\u7a3f",
    "oa \u8349\u7a3f",
    "oa\u8349\u7a3f",
)
READ_ONLY_MARKERS = (
    "analysis only",
    "do not create",
    "no oa",
    "\u53ea\u5206\u6790",
    "\u4e0d\u521b\u5efa",
    "\u4e0d\u8981\u521b\u5efa",
)
RECOMMENDATION_MARKERS = (
    "recommendation",
    "recommendation text",
    "\u751f\u6210\u5efa\u8bae",
    "\u8865\u8d27\u5efa\u8bae",
    "\u5ba1\u6279\u5efa\u8bae",
    "\u5efa\u8bae\u6587\u672c",
)
INVENTORY_ONLY_MARKERS = (
    "inventory only",
    "current inventory",
    "\u53ea\u67e5\u5e93\u5b58",
    "\u5f53\u524d\u5e93\u5b58",
)
SALES_ONLY_MARKERS = (
    "sales forecast",
    "forecast only",
    "\u9500\u91cf\u9884\u6d4b",
    "\u9500\u552e\u9884\u6d4b",
    "\u672a\u676514\u5929",
    "\u9884\u6d4b\u9700\u6c42",
)
KNOWLEDGE_ONLY_MARKERS = (
    "policy",
    "rule",
    "knowledge",
    "\u89c4\u5219",
    "\u653f\u7b56",
    "\u77e5\u8bc6\u5e93",
    "\u5f15\u7528",
)
KNOWLEDGE_QUESTION_MARKERS = (
    "what is",
    "which policy",
    "which rule",
    "\u662f\u4ec0\u4e48",
    "\u54ea\u6761\u89c4\u5219",
    "\u54ea\u4e2a\u89c4\u5219",
    "\u54ea\u6761\u653f\u7b56",
    "\u54ea\u4e2a\u653f\u7b56",
    "\u67e5\u8be2",
)
SUPPLIER_ONLY_MARKERS = (
    "supplier risk",
    "lead time",
    "\u4f9b\u5e94\u5546\u98ce\u9669",
    "\u4f9b\u5e94\u5546\u5ef6\u671f",
)

TOOL_ORDER = {
    "erp.get_inventory": 10,
    "bi.get_sales": 20,
    "knowledge.search": 30,
    "supplier.get_risk": 40,
    "oa.create_approval_draft": 50,
}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    keywords: tuple[str, ...]
    required_inputs: tuple[str, ...]
    produces: tuple[str, ...]
    depends_on: tuple[str, ...] = ()
    permission: str | None = None
    write_operation: bool = False


TOOL_SPECS = {
    "erp.get_inventory": ToolSpec(
        name="erp.get_inventory",
        description="Read SKU inventory, warehouse, stock gap, and supplier id.",
        keywords=("inventory", "stock", "\u5e93\u5b58", "\u7f3a\u8d27", "\u8865\u8d27"),
        required_inputs=("sku",),
        produces=("sku", "warehouse", "stock_gap", "supplier_id"),
        permission="erp:read",
    ),
    "bi.get_sales": ToolSpec(
        name="bi.get_sales",
        description="Read SKU sales forecast.",
        keywords=("forecast", "sales", "\u9884\u6d4b", "\u9700\u6c42", "\u9500\u552e"),
        required_inputs=("sku",),
        produces=("forecast_units_next_14d",),
        permission="bi:read",
    ),
    "knowledge.search": ToolSpec(
        name="knowledge.search",
        description="Search inventory and approval policies with citations.",
        keywords=("policy", "rule", "citation", "\u89c4\u5219", "\u653f\u7b56", "\u5f15\u7528"),
        required_inputs=("query",),
        produces=("citations", "filtered_doc_ids"),
        permission="knowledge:read",
    ),
    "supplier.get_risk": ToolSpec(
        name="supplier.get_risk",
        description="Read supplier risk. It needs supplier_id.",
        keywords=("supplier", "risk", "lead time", "\u4f9b\u5e94\u5546", "\u98ce\u9669"),
        required_inputs=("supplier_id",),
        produces=("supplier_risk",),
        depends_on=("erp.get_inventory",),
        permission="supplier:read",
    ),
    "oa.create_approval_draft": ToolSpec(
        name="oa.create_approval_draft",
        description="Create an OA replenishment approval draft.",
        keywords=("create approval", "approval draft", "\u521b\u5efa\u5ba1\u6279", "\u5ba1\u6279\u8349\u7a3f"),
        required_inputs=("sku", "stock_gap"),
        produces=("approval_draft_id",),
        depends_on=("erp.get_inventory",),
        permission="oa:approval:write",
        write_operation=True,
    ),
}


@dataclass(frozen=True)
class PlanStep:
    id: str
    tool_name: str
    description: str
    input_template: dict[str, Any] = field(default_factory=dict)
    required_inputs: tuple[str, ...] = ()
    intent: str = "replenishment_analysis"


def tool_permissions() -> dict[str, str]:
    return {
        name: spec.permission
        for name, spec in TOOL_SPECS.items()
        if spec.permission is not None
    }


class Planner:
    def __init__(self, llm: FakeLLM | None = None) -> None:
        self.llm = llm or FakeLLM()

    def create_plan(self, prompt: str, context: dict[str, Any] | None = None) -> list[PlanStep]:
        """Create a deterministic business tool plan."""
        self.llm.complete(prompt)
        context = context or {}
        sku = self._extract_sku(prompt, context)
        supplier_id = self._extract_supplier_id(prompt, context)
        intent = self.classify_intent(prompt, sku, supplier_id)
        selected_tools = self._select_tools(intent, prompt, sku, supplier_id)
        selected_tools = self._add_dependencies(selected_tools, sku, supplier_id)
        selected_tools = sorted(set(selected_tools), key=lambda name: TOOL_ORDER[name])
        return [
            self._build_plan_step(tool_name, prompt, sku, supplier_id, intent)
            for tool_name in selected_tools
        ]

    def classify_intent(
        self,
        prompt: str,
        sku: str | None = None,
        supplier_id: str | None = None,
    ) -> str:
        normalized = prompt.lower()
        if any(marker in normalized for marker in READ_ONLY_MARKERS):
            return "replenishment_analysis"
        if any(marker in normalized for marker in CREATE_APPROVAL_MARKERS):
            return "replenishment_approval_create"
        if any(marker in normalized for marker in RECOMMENDATION_MARKERS):
            return "replenishment_recommendation"
        if supplier_id and any(marker in normalized for marker in SUPPLIER_ONLY_MARKERS):
            return "supplier_risk_lookup"
        if any(marker in normalized for marker in INVENTORY_ONLY_MARKERS):
            return "inventory_lookup"
        if any(marker in normalized for marker in SALES_ONLY_MARKERS):
            return "sales_forecast_lookup"
        if any(marker in normalized for marker in KNOWLEDGE_ONLY_MARKERS) and (
            not sku or self._is_knowledge_question(normalized)
        ):
            return "knowledge_lookup"
        if sku and any(marker in normalized for marker in SUPPLIER_ONLY_MARKERS):
            return "supplier_risk_lookup"
        if sku:
            return "replenishment_analysis"
        return "unsupported"

    def _select_tools(
        self,
        intent: str,
        prompt: str,
        sku: str | None,
        supplier_id: str | None,
    ) -> list[str]:
        if intent == "unsupported":
            raise ValueError("missing_sku")
        if intent == "knowledge_lookup":
            return ["knowledge.search"]
        if intent == "supplier_risk_lookup":
            return ["supplier.get_risk"] if supplier_id else ["erp.get_inventory", "supplier.get_risk"]
        if intent == "inventory_lookup":
            return ["erp.get_inventory"]
        if intent == "sales_forecast_lookup":
            return ["bi.get_sales"]

        tools = [
            "erp.get_inventory",
            "bi.get_sales",
            "knowledge.search",
            "supplier.get_risk",
        ]
        if intent == "replenishment_approval_create":
            tools.append("oa.create_approval_draft")
        return tools

    def _add_dependencies(
        self,
        selected_tools: list[str],
        sku: str | None,
        supplier_id: str | None,
    ) -> list[str]:
        tools = list(selected_tools)
        for tool_name in selected_tools:
            for dependency in TOOL_SPECS[tool_name].depends_on:
                if dependency == "erp.get_inventory" and not sku and supplier_id:
                    continue
                if dependency not in tools:
                    tools.append(dependency)
        return tools

    def _build_plan_step(
        self,
        tool_name: str,
        prompt: str,
        sku: str | None,
        supplier_id: str | None,
        intent: str,
    ) -> PlanStep:
        spec = TOOL_SPECS[tool_name]
        input_template: dict[str, Any]
        if tool_name == "erp.get_inventory":
            input_template = {"sku": sku}
        elif tool_name == "bi.get_sales":
            input_template = {"sku": sku}
        elif tool_name == "knowledge.search":
            input_template = {"query": prompt, "top_k": 3}
        elif tool_name == "supplier.get_risk":
            input_template = {"supplier_id": supplier_id or "$supplier_id"}
        elif tool_name == "oa.create_approval_draft":
            input_template = {
                "sku": sku,
                "approval_type": "inventory_replenishment",
                "stock_gap": "$stock_gap",
            }
        else:
            raise KeyError(tool_name)
        return PlanStep(
            id=tool_name.split(".")[-1].replace("create_approval_draft", "approval"),
            tool_name=tool_name,
            description=spec.description,
            input_template=input_template,
            required_inputs=spec.required_inputs,
            intent=intent,
        )

    def _extract_sku(self, prompt: str, context: dict[str, Any]) -> str | None:
        match = SKU_RE.search(prompt)
        value = context.get("sku") or (match.group(0) if match else None)
        return value.upper() if isinstance(value, str) else None

    def _extract_supplier_id(self, prompt: str, context: dict[str, Any]) -> str | None:
        match = SUPPLIER_RE.search(prompt)
        value = context.get("supplier_id") or (match.group(0) if match else None)
        return value.upper() if isinstance(value, str) else None

    def _is_knowledge_question(self, normalized_prompt: str) -> bool:
        return any(marker in normalized_prompt for marker in KNOWLEDGE_QUESTION_MARKERS)
