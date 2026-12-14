# Blender 实时会话桥（Natural Language → 已打开的 Blender）

批处理桥（`adapters/blender/`）解决「提交一个文件，后台减面/导出」；
实时桥解决「我开着 Blender，说一句话就改当前场景」。

两者共用同一套 UE 导出预设与错误语义，但互不依赖：

| 能力 | headless 批处理 | 实时会话桥 |
|------|----------------|-----------|
| 入口 | `run_blender_job` / `blender_*.py` | `blender_live_*` |
| Blender 形态 | `blender --background` 新进程 | 用户正在操作的 GUI |
| 结果 | 异步任务 + 产物入库 | 同步返回，直接改场景 |
| 适合 | 资产流水线、LOD、批量导出 | 摆场景、调材质、打灯、预览渲染 |

## 1. 安装插件

插件目录：`mcp_server/adapters/blender/live_addon/`

先生成两种安装包：

```bash
cd mcp_server
python adapters/blender/scripts/pack_live_addon.py
```

产物在 `mcp_server/adapters/blender/dist/`：

**方式 A：传统插件（4.2 – 5.x 均可）**

1. `Edit > Preferences > Add-ons > Install from Disk…`
2. 选择 `dist/blender_live_addon.py`
3. 勾选 **AIUEBridge Live Bridge** 启用

**方式 B：扩展（Blender 4.2+，推荐）**

`Edit > Preferences > Get Extensions > Install from Disk…` 选择 `dist/live_addon.zip`。

启用后：`3D 视图 > 侧边栏 (N) > AIUEBridge` 面板 → **启动**。

默认监听 `127.0.0.1:9877`，只接受本机回环连接（`verify_request` 直接拒绝其他来源）。

## 2. 服务端配置（`mcp_server/.env`）

```ini
# 实时桥（连接已打开的 Blender）
BLENDER_LIVE_HOST=127.0.0.1
BLENDER_LIVE_PORT=9877
# 必须与插件偏好里的「访问令牌」一致；留空 = 不校验（仅本机可用）
BLENDER_LIVE_TOKEN=
# 普通操作超时；渲染/导出/导入/保存会自动放宽到 300–900s
BLENDER_LIVE_TIMEOUT=30
# 是否允许 blender_live_exec 执行任意 bpy 代码（高风险，默认关闭）
BLENDER_LIVE_ALLOW_EXEC=false
```

插件偏好里还有：

- **输出目录**：渲染 PNG、导出的 FBX/GLB/OBJ/STL、`save_blend` 只能写到这里，路径越界会被拒绝。
- **允许执行 Python 代码**：`blender_live_exec` 的第二道闸门（服务端 `BLENDER_LIVE_ALLOW_EXEC` 是第一道，工具参数 `confirm=true` 是第三道）。
- **随 Blender 启动**：打开 Blender 后自动开启实时桥。

修改端口/令牌后需要点一次「停止 → 启动」，服务端也要重启（配置在启动时读取）。

## 3. 工具

| 工具 | 作用 |
|------|------|
| `blender_live_status` | 探测连接；返回 Blender 版本、当前 `.blend`、引擎、请求数 |
| `blender_live_scene` | 场景对象/选中项/材质/面数；传 `object_name` 返回修改器、集合、自定义属性 |
| `blender_live_apply` | 结构化写操作（下表） |
| `blender_live_exec` | 执行一段 bpy Python（三重闸门） |

### `blender_live_apply` 支持的 op

| op | 关键参数 |
|----|----------|
| `create_object` | `primitive`(cube/sphere/cylinder/cone/plane/torus)、`name`、`location`、`rotation`(角度)、`scale`、`size`、`smooth`、`material_name`、`base_color`、`metallic`、`roughness` |
| `delete_object` | `names`（单个或数组） |
| `transform_object` | `name` + `location`/`rotation`/`scale` 至少一个 |
| `duplicate_object` | `name`、`new_name`、`offset`、`linked` |
| `rename_object` | `name`、`new_name` |
| `assign_material` | `object`、`material_name`、`base_color`、`metallic`、`roughness`、`alpha` |
| `add_light` | `type`(point/sun/spot/area)、`name`、`energy`、`color`、`location`、`rotation`、`size`、`spot_size`、`spot_blend` |
| `set_camera` | `name`、`location`、`rotation` 或 `look_at`、`lens`、`make_active` |
| `select_objects` | `names`、`active`、`deselect_all` |
| `set_frame` | `frame` |
| `render_preview` | `file_name`、`resolution_x/y`、`samples`、`engine`(eevee/cycles/workbench)、`camera`、`film_transparent` |
| `save_blend` | `file_name`、`make_current`（默认用 `copy` 方式，不改当前文件路径） |
| `import_file` | `path`（绝对路径，FBX/GLB/GLTF/OBJ/STL）、`prefix` |
| `export_scene` | `file_name`、`format`(fbx/glb/obj/stl)、`selected_only`、`apply_modifiers` |

约定：

- `rotation` 一律是**角度制**，插件内部转弧度。
- 颜色接受 `#RRGGBB` 或 `[r, g, b]`（0–1）。
- 未知参数会直接报 `LIVE_PARAM_UNKNOWN`（防止模型拼错键名被静默忽略）。
- 中文报错会原样回传给模型，便于它自我纠正。

## 4. HTTP 接口（前端/调试）

只允许本机：

```text
GET  /api/v1/blender/live/status
GET  /api/v1/blender/live/scene?object_name=Cube
POST /api/v1/blender/live/apply   {"op":"create_object","params":{"primitive":"cube"}}
POST /api/backend/tool/execute    {"tool":"blender_live_status","params":{}}
```

`/api/backend/tool/execute` 同时服务 stdio MCP：外部客户端（Claude Desktop / Cursor / OpenCode）
通过 `mcp_server/server.py` 调用 `blender_live_*` 时，会转发到 8080 的 AIUEBridge，
而不是 UE 插件。

## 5. 线程模型与安全

```text
TCP 线程（socketserver） ──入队──▶ bpy.app.timers(主线程) ──执行 bpy.ops──▶ 结果
        │                                    │
        └── 只做 JSON 编解码 / 鉴权            └── 唯一允许碰 bpy 的地方
```

- **主线程约束**：socket 线程绝不直接调用 `bpy`；Blender 弹窗/渲染阻塞时，
  指令会排队并最终返回 `LIVE_TIMEOUT`，不会崩。
- **回环限制**：`verify_request` 只放行 `127.0.0.1 / ::1 / ::ffff:127.*`。
- **令牌**：`hmac.compare_digest`，不写日志。
- **请求大小**：单行上限 1MB；响应超过 8MB 客户端直接拒绝。
- **exec 三重闸门**：服务端开关 + 插件开关 + `confirm=true`，
  另有静态黑名单（`quit_blender`、`subprocess`、`shutil.rmtree` 等）。
  即便如此，exec 仍然等价于「把 bpy 控制权交给调用方」，只应在本机可信环境开启。
- **输出目录**：渲染/导出/保存 `.blend` 只能写插件配置的输出目录，
  `../`、盘符、绝对路径一律拒绝。

## 6. 常见问题

| 现象 | 原因 / 处理 |
|------|-------------|
| `BLENDER_LIVE_OFFLINE` | Blender 没开、插件没启动、端口不一致 |
| `LIVE_AUTH_FAILED` | 服务端 `BLENDER_LIVE_TOKEN` 与插件「访问令牌」不一致 |
| `BLENDER_LIVE_TIMEOUT` | Blender 正在渲染/弹窗；把超时调大或先在界面上处理弹窗 |
| `LIVE_OBJECT_NOT_FOUND` | 对象名不对；先 `blender_live_scene` 查真实名字 |
| `LIVE_EXEC_DISABLED` | 服务端或插件未开启 Python 执行 |
| 点「启动」报「插件偏好不可用」 | 旧版插件在**扩展安装**下把模块名错算成 `bl_ext`，导致偏好找不到。用 `dist/` 里最新包重装后**重启 Blender**（已修：`ADDON_ID = __package__ or __name__`） |
| `BLENDER_VERSION_UNSUPPORTED` | 这是 headless 侧 4.2–4.4 的限制；实时桥本身兼容 4.2+ / 5.x |

## 7. 测试

```bash
cd mcp_server
python -m pytest tests/test_blender_live.py -q
```

覆盖：参数契约、路径防穿越、TCP 协议（成功/错误/鉴权/离线/超时/坏包）、
插件纯函数、Web 分发与 exec 闸门。无需真实 Blender。
