# UVPS Permission Matrix (P0)

> Status: **P0 read-only verification — awaiting human review**. No security code changed.

## 1. Existing Access Control

Source: `mcp_server/security/access.py`, `mcp_server/security/enterprise.py`

### role_allows (`access.py:33-45`)

| Role | Rule | Effective access |
|---|---|---|
| `admin` | allow all | all routes |
| `enterprise` | only GET/HEAD/OPTIONS; path must start with `/api/v1/tasks` or `/api/v1/assets` | read-only tasks/assets API only |
| `operator` | no admin prefixes; no DELETE; GET/HEAD/OPTIONS allowed; other verbs allowed | create/modify, no delete/shell/backup/account admin |
| `viewer` (default non-admin non-enterprise) | GET/HEAD/OPTIONS only; admin prefixes denied | read-only except admin prefixes |

Admin prefixes: `/api/shell`, `/api/v1/backups`, `/api/v1/auth/users`, `/api/v1/cpp`.

### Enterprise Token / Scope

- `enterprise.py` verifies RuoYi-issued JWT (HMAC signature, iss, exp, username, projects). 
- `scope_from_request()` builds `EnterprisePrincipal` from request state.
- `project_visible(project_code, principal)` allows if code in principal.projects, or unscoped code when `include_unscoped`.
- `lan_guard()` sets `request.state.enterprise_projects`, `enterprise_unscoped`, principal info.

## 2. Project Scoping Reality

| Resource | Scoping field | Writer exists | Observed baseline |
|---|---|---:|---|
| tasks | `tasks.enterprise_project_code` | **No** | 184/184 NULL |
| assets | indirect via task.project_code subquery | N/A | effective only when task has project code |
| drama projects | own project model | Yes (drama domain) | 1 drama project exists |

**G4 impact:** enterprise project filtering is structurally present but operationally inert for tasks/assets because no writer populates `enterprise_project_code`.

## 3. UVPS Endpoint Impact

Planned UVPS API namespace: `/api/v1/uvps/...` (per design).

| Concern | Current behavior | Required P1 action |
|---|---|---|
| Enterprise role access | `role_allows` returns False for `/api/v1/uvps` (not tasks/assets prefix) | **Explicit reviewed change** to allow intended methods/paths. Do not silently broaden. |
| Admin/operator/viewer | normal rules apply; viewer read-only, operator no delete/admin prefixes | Define UVPS method matrix before implementation. |
| Project isolation | depends on task/project_code assignment | Define UVPS object ownership and project_code propagation. |
| LAN guard | enterprise token gives enterprise role | Ensure UVPS endpoints pass through same auth guard. |

## 4. Proposed UVPS Permission Matrix (for review, NOT implemented)

| Endpoint class | admin | operator | viewer | enterprise |
|---|---|---|---|---|
| List/get plans/runs | allow | allow | allow (read) | allow GET/HEAD/OPTIONS within project scope |
| Create/compile plan | allow | allow | deny | deny (unless explicitly approved) |
| Submit runtime/generate | allow | allow | deny | deny |
| Delete/cancel destructive ops | allow | deny by operator rule? (needs decision) | deny | deny |
| Admin/debug/internal | allow | deny | deny | deny |

**Note:** This table is a P0 proposal for human review only. No access.py changes made.

## 5. Decision Gates

- **G6 (blocker):** Adding `/api/v1/uvps` to enterprise allowlist requires explicit security review, minimal-path change, and tests proving no privilege escalation.
- **G4 (blocker):** Enterprise project scoping meaningless until project assignment/write path exists and is tested.
- **Audit requirement:** all UVPS mutating actions should emit audit events with actor, project, request_id, and object ids.