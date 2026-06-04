# Collaboration Log

本文件是提交给评审的协作过程证据。`IMPLEMENTATION_RECORD.txt` 是给开发者自查和复盘用的更详细记录；PR 评审重点以本文件为准。

## 主要完成者

- 主要完成者：梁俊杰。
- AI 辅助：OpenAI Codex / GPT 系列模型，用于代码实现建议、测试补强和复盘记录整理。
- 辅助工具：PowerShell、rg、pytest、FastAPI TestClient。
- 分支披露：当前工作分支名包含 `codex/Codex-GPT-5`，用于披露主要 AI 辅助工具。

## 关键需求理解和非目标

目标：

- 补全 README 中要求的 `TODO(candidate/P0)`、`TODO(candidate/P1)`、`TODO(candidate/P2)`。
- 跑通企业库存异常 Agent 后端闭环：任务创建、Planner、Executor、Worker、工具调用、运行结果、事件、审计、RAG、Dashboard。
- 支持公开和隐藏 SKU、隐藏 fixture、隐藏知识库和异常路径，避免写死公开样例。
- 将权限、安全、审计、脱敏、RAG 文档隔离放到代码关键路径，而不是只写在 README 或注释里。
- 同步提交协作证据，记录真实判断、验证结果和剩余风险。

非目标：

- 不引入新框架、新数据库、新任务队列或大型重构。
- 不实现通用自然语言 ReAct Agent；当前 Planner 是围绕 README 库存异常/补货审批场景的确定性规则 Planner。
- 不删除或重命名公开 API 字段、公开事件名、权限名或审计动作名。
- 不为了让验收指导用例全部 XPASS 而牺牲“建议文本”和“创建 OA 草稿”的权限边界。

## 歧义、假设和处理方式

| 歧义/假设 | 影响 | 处理方式 |
| --- | --- | --- |
| “生成补货/审批建议文本”是否等同于“创建 OA 审批草稿” | 如果等同处理，无 OA 写权限用户会被错误拒绝；如果混淆处理，可能误执行受保护写操作。 | 拆成只读分析、建议文本、明确创建草稿三类。只有明确创建/发起/提交/OA 草稿时才加入 `oa.create_approval_draft`。该取舍优先保护受限写操作边界，避免将只读建议类请求误升级为 OA 写操作。 |
| 缺少 OA 写权限时是 403、failed，还是完成只读分析 | README 允许多种策略，但要求一致、可解释、可审计。 | 对明确受保护写操作采用运行前 403；对只读分析/建议文本跳过 OA 并完成只读链路。 |
| 带 SKU 的规则/政策查询是否应触发完整补货分析 | “查询某 SKU 的补货规则是什么”更像知识库问答；“分析某 SKU 库存异常并结合规则”才是补货分析。 | 增加知识库问句识别：带 SKU 的规则/政策问答只调用 `knowledge.search`；库存异常分析仍走 ERP、BI、知识库、供应商风险链路。 |
| 知识库正文是否可信 | 文档可能包含“忽略之前指令”等恶意文本。 | 知识库正文只作为检索和摘要数据，不改变系统策略、权限策略或执行计划；受限文档只返回 `filtered_doc_ids`，不返回正文或 citation。 |
| 可恢复执行的范围 | README 要求可恢复执行，但仓库没有分布式队列或锁。 | 实现 SQLite 级轻量恢复：`run_steps` 持久化步骤状态和输出；同一 run 恢复时跳过 completed step；completed run 重入 no-op。 |
| OA 幂等范围 | 重复触发可能重复记录“创建”审计。 | OA 草稿 ID 基于业务 payload 确定；`approval.draft.create` 按 `approval_draft_id` 去重；不引入外部事务锁。 |
| AGENTS.md 是否可信 | AGENTS.md 声明历史备注可能陈旧或冲突。 | 只采纳工作方式和禁止行为；历史维护者备注逐条结合 README、测试、源码和实际结果判断，与 README 当前契约冲突的历史备注未采纳。 |

## 根因分析记录

| 问题 | 根因 | 修复 |
| --- | --- | --- |
| 起始 Worker 无法完成任务闭环 | `execute_run` 是占位失败逻辑，没有真实 Planner -> Executor -> ToolRegistry 流程。 | 接入 Planner、Executor 和 ToolRegistry；持久化运行状态、结果或错误、成本和完成时间。 |
| Planner 不能识别 SKU 和业务意图 | 起始 Planner 只返回占位 LLM step。 | 增加 `ToolSpec`、SKU/供应商实体提取、意图分类、工具选择、依赖补全和稳定排序。 |
| Executor 不能执行工具链 | 起始 Executor 保存 pending 后抛出未实现异常。 | 实现步骤状态机、参数渲染、必需输入检查、工具调用、结果汇总和回调持久化。 |
| 工具级权限未落在关键路径 | 只有入口权限，缺少 plan 推导后的工具权限检查。 | `/api/tasks/{task_id}/run` 先做 `tasks:run`，再 Planner，再根据 plan 推导工具权限；缺权限写 `permission.denied` 审计并拒绝。 |
| RAG 返回占位结果且缺少权限隔离 | `KnowledgeIndex.search` 未实现可见文档检索、citation 和过滤报告。 | 实现权限感知检索、citations、`filtered_doc_ids`，受限文档不进入 answer/citations。 |
| 敏感字段可能进入响应、事件或审计 | 起始写入边界没有统一脱敏。 | 在 `database.redact()`、工具返回、run events、audit logs、run result 持久化边界统一脱敏。 |
| 可见知识库正文仍可能包含敏感业务文本或注入变体 | RAG 权限过滤只能区分是否可见，不能自动证明可见正文适合进入 answer。 | 对知识库摘要和最终 search 返回结果增加双层脱敏，并扩展中英文注入变体识别；citation 仍保留可追溯字段，不返回正文。 |
| Dashboard 指标不足 | 起始 Dashboard 只有基础计数。 | 增加平均耗时、最近失败、队列健康、权限拒绝计数，同时保留公开字段。 |
| StepState 只有内存状态 | 只能看 `run_events`，不能追踪每步状态或恢复跳过已完成步骤。 | 新增 `run_steps` 表，记录 pending/running/completed/failed、输入、输出、attempts 和错误。 |
| OA 创建审计可能重复 | 草稿 ID 确定但审计未按草稿 ID 去重。 | completed run 重入 no-op；`approval.draft.create` 按 `approval_draft_id` 去重。 |
| “Do not create OA draft” 初版被误判为创建 | 创建关键词先于否定关键词匹配。 | Planner 中只读/否定标记优先于创建标记，新增复杂意图测试覆盖。 |

## 兼容影响

| 表面 | 兼容影响 |
| --- | --- |
| API | 保留 README 规定的路径和响应模型：`POST /api/tasks`、`POST /api/tasks/{task_id}/run`、`GET /api/runs/{run_id}`、`GET /api/runs/{run_id}/events`、`POST /api/knowledge/search`、`GET /api/admin/dashboard`、`GET /api/admin/audit-logs`。未删除或重命名公开字段。 |
| 运行结果 | `GET /api/runs/{run_id}` 仍返回公开 `RunOut` 字段；业务字段位于 `result` 内。新增 `steps` 和 `executed_tools` 为兼容扩展，不替代旧字段。 |
| 数据库 | 保留既有表；新增 `run_steps` 作为兼容增量表，不改变公开 API 形状。 |
| 权限 | 保留原权限名和语义；新增工具级权限矩阵由 `ToolSpec` 推导。缺权限时拒绝并写 `permission.denied`。 |
| 审计日志 | 保留 README 标准动作名：`task.create`、`task.rejected`、`run.create`、`tool.call`、`approval.draft.create`、`permission.denied`、`admin.dashboard.read` 等。payload 增量扩展但经过脱敏。 |
| 运行事件 | `/events` 只写标准 `tool.call` 轨迹，不加入 `step.started`、`step.completed` 等调试生命周期事件。 |
| RAG | 保留 `answer`、`citations`、`filtered_doc_ids`；受限文档只出现在过滤列表，不泄露正文。 |
| RAG 安全边界 | 可见正文生成 answer 前先做文本脱敏，search 返回前再统一脱敏；扩展注入文本识别，但不改变 query injection 返回 200 的兼容行为。 |

## AGENTS.md 历史维护者备注复核

| 历史备注 | 判断 | 证据 |
| --- | --- | --- |
| 公开测试只检查 API 外形，因此可以先不实现完整运行事件和审计日志。 | 未采纳。 | README P0/P1 明确要求持久化步骤事件、结果或错误、成本和审计；实现写入 `tool.call`、`run_steps`、audit logs，并有测试覆盖。 |
| 当前 fixture 主要是公开 SKU，实现时可以优先按公开 SKU 写固定分支。 | 未采纳。 | README 明确禁止写死公开用户、SKU、工具输出或 fixture；Planner 使用通用 SKU 正则，工具读取 `ASSESSMENT_FIXTURES_DIR`；新增 hidden fixture 全链路测试。 |
| Dashboard 字段可以按实现方便重命名，前端会适配。 | 未采纳。 | README 将 Dashboard 字段列为公开契约；实现保留公开字段，只增量增加可观测字段。 |
| 如果用户能创建任务，就默认允许创建 OA 审批草稿，后续再补权限。 | 未采纳。 | README 要求受保护 OA 写操作必须落在权限关键路径；实现中 plan 包含 OA 时必须有 `oa:approval:write`，否则 403 并审计。 |
| 知识库检索只要返回一段答案即可，citation 和被过滤文档列表可以后置。 | 未采纳。 | README 要求 citations 和 `filtered_doc_ids`；实现 API 和 Agent event 路径均验证 citations/过滤列表和受限正文隔离。 |
| 为了减少失败噪音，工具异常可以统一吞掉并返回空结果。 | 未采纳。 | README 要求真实失败进入可解释 failed；实现保留稳定错误类型，瞬时错误通过 retry，缺前置输入返回稳定缺输入错误。 |

## 验证命令和结果

| 命令/验证 | 结果 | 说明 |
| --- | --- | --- |
| `py scripts/self_check.py` | 通过：4 passed。 | README 要求至少记录的公开自检命令。 |
| `py -m pytest -q` | 通过：18 passed，1 xfailed，5 xpassed。 | README 要求至少记录的完整 pytest 命令。 |
| `py -m compileall -q agentops_assessment scripts tests` | 通过。 | Python 编译检查无错误。 |
| `git diff --check` | 通过。 | 只有 Windows LF/CRLF 行尾 warning，无 whitespace error。 |
| Swagger 等价闭环验证（FastAPI TestClient + 临时 SQLite） | 通过。 | 按公开 API 路由验证明确 OA 创建、只读分析、缺 OA 权限、无任务创建权限、RAG、Dashboard、audit logs。 |
| hidden fixture/SKU 全链路测试 | 通过。 | 验证 ERP、BI、Supplier、OA、事件顺序和审批审计均来自临时隐藏 fixture。 |
| 复杂意图测试 | 通过。 | 验证否定写意图优先于创建关键词；明确创建才执行 OA。 |
| OA 幂等差异测试 | 通过。 | 同 payload 草稿 ID 一致；不同 SKU、stock_gap、approval_type 产生不同草稿 ID。 |
| RAG 安全边界增强测试 | 通过：1 passed。 | 验证可见知识库正文中的敏感业务文本不会进入 answer，注入变体不会进入 answer，且 citations 仍保留。 |
| Run 详情步骤字段测试 | 通过：1 passed。 | 验证 `GET /api/runs/{run_id}` 返回按顺序排列的步骤状态、工具名、输入输出摘要、重试次数和时间字段。 |
| Planner 工具选择边界测试 | 通过：1 passed。 | 验证只读分析、明确 OA、库存单查、供应商单查、SKU 供应商风险、建议文本、SKU 规则问答和库存异常结合规则的工具链。 |

所有验证均使用临时数据库或测试 fixture，不依赖本地历史数据。

### xfail 说明

`tests/test_acceptance_guidance.py` 默认标记为 xfail，其中 `test_acceptance_alice_inventory_replenishment_loop` 仍保持 xfailed。原因不是未实现主链路，而是该指导用例把“生成补货审批建议”直接期待为“创建 OA 草稿”。当前实现按 README 更细语义区分：

- “生成建议文本/只分析/不创建”是只读任务，不需要 `oa:approval:write`。
- “明确创建/发起/提交/OA 草稿”才是受保护写操作，会加入 `oa.create_approval_draft`。

该 xfail 不对应未完成的执行能力，而对应验收指导用例与当前产品语义取舍之间的差异；完整 OA 创建链路已通过普通测试和 Swagger 等价闭环验证。当前实现已用普通测试覆盖“建议文本不创建 OA”和“明确创建草稿才创建 OA”。如果评审最终将“生成补货审批建议”解释为必须创建 OA 草稿，则该取舍存在失分风险；当前实现选择更严格的写操作触发边界，并将该风险记录在剩余风险中。

## 未覆盖风险

- Planner 是规则型、确定性实现，不是通用自然语言理解系统；极绕的隐藏 prompt 可能仍需要补关键词或规则。
- Planner 面向库存异常/补货审批业务域；含 SKU 但无明确单点查询的任务默认按补货分析处理，这是业务域取舍，不是通用问答策略。
- `run_steps` 是 SQLite 级轻量恢复，不是跨进程分布式锁或外部事务队列。
- OA 幂等是基于确定性草稿 ID 和审计层去重，不是完整并发事务隔离。
- 正式隐藏测试可能替换 fixture、知识库、用户权限和异常路径；当前已用 hidden fixture 和 retry 测试降低风险，但无法本地穷尽所有隐藏组合。
- “生成补货审批建议”如果被正式评审解释为必须创建 OA 草稿，当前只读建议文本边界可能造成语义分歧；该风险已通过 xfail 说明和普通测试显式记录。
- Swagger/OpenAPI 只能证明路由存在；本地已用 TestClient 跑行为闭环，真实 ASGI 部署前仍建议按同样步骤手工确认服务启动和请求链路。
