# PHASE 03 — 资产管理

实现 Asset/AssetVersion、staging、格式/尺寸/hash 校验、来源追踪、版本策略、审核状态、查询和报告引用。

默认新版本，不覆盖；不移动或删除用户既有 UE Content；不只凭文件名判断相同。

验收：同名不同内容产生不同版本；重复 hash 可识别；来源可追溯；未经审核不标记 approved。
