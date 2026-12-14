# Unreal Engine / AIUEBridge 集成

## 待审计现状
用户描述插件为 UE 5.3+ Editor 模块，HTTP Server 默认 MCPPort 18765、AutoStart，并提供 health/tools/tool execute；工具组涵盖 Asset、Blueprint、Blueprint Schema、Widget、Gameplay。PHASE 00 需核实版本、端点、线程、并发、超时和实际工具数量。

## 线程安全
HTTP handler 只解析/校验 JSON 并投递命令。UObject、AssetTools、Editor subsystem 等操作通过 UE 目标版本支持的 Game/Editor Thread 调度。跨线程只传可安全复制的数据，不持有不安全 UObject 引用。结果通过线程安全队列/Future 回传。

## 首版工具
健康/版本/项目身份；工具列表；纹理导入；受控材质模板创建；纹理参数赋值；保存；截图；返回对象路径和结构化错误。

## 契约
工具需定义 name、description、input_schema、risk_level、timeout、requires_editor、idempotency 和 approval。响应包含 success、operation_id、result、error_code、message、duration_ms。

## 安全
限制项目和 Content 路径；默认不删除、不覆盖；批量操作设上限；保存前展示目标。HTTP 200 不代表 UE 业务成功。长操作应提供 operation_id/status 查询并兼容旧同步接口。
