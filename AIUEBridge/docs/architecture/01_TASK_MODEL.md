# 任务模型、状态机与恢复

## 实体
Task：用户生产目标。TaskStep：单个可执行步骤。TaskEvent：状态和执行事件。每个步骤保存输入快照、输出引用、attempt_count、幂等键、资源类别、超时、错误和时间戳。

## Task 状态
`DRAFT → VALIDATING → QUEUED → RUNNING → SUCCEEDED`
其他状态：`FAILED`、`CANCELLED`、`NEEDS_REVIEW`、`NEEDS_RECONCILIATION`。

Step 状态：`PENDING`、`READY`、`RUNNING`、`SUCCEEDED`、`FAILED`、`RETRY_WAIT`、`CANCEL_REQUESTED`、`CANCELLED`、`SKIPPED`、`UNKNOWN_OUTCOME`。

状态转换必须集中实现。

## 执行流程
接收请求 → Agent plan → Validator → 事务创建 Task/Steps → 返回 task_id → Scheduler 选取依赖满足且资源可用的步骤 → Adapter 执行 → 写事件/结果 → 编排下一步或失败 → 生成报告。

## 幂等
每步有稳定 idempotency_key。文件先写 staging 再原子归档。UE 导入前检查来源 hash 和目标；材质默认不覆盖。无法确认 UE 操作是否完成时标记 UNKNOWN_OUTCOME，禁止盲目重跑。

## 重试与取消
仅网络暂断、可确认未执行的超时等可重试；参数错误、路径越权、资产冲突不可自动重试。指数退避且最大次数固定。ComfyUI 中断需确认；UE 只在插件支持安全取消时中断。

## 重启恢复
扫描非终态任务；查询 Adapter 实际状态；确认成功则补记成功，确认未执行则重排，无法确定则人工核对。禁止把所有 RUNNING 重置为 PENDING。
