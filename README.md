# 行伴：AI 多人旅行规划助手

行伴是一款面向多人出行场景的 AI 旅行规划与协作产品。用户可以通过自然语言提出目的地、日期、预算和偏好，由 Agent 生成结构化行程；系统随后结合高德地图、天气、营业时间、预算和时间约束完成校验，并允许同行成员共同讨论、调整和确认方案。

项目以 **Web 系统**作为课程代码仓库与主要交付成果，同时提供一个基于 Capacitor 封装的 Android 演示版本，用于移动端交互与视觉展示。

## 在线体验

- Web：<https://travel-agent-bf1.pages.dev/>
- API 基础地址：<https://travel-agent-api-e9fw.onrender.com/api/v1>

线上后端部署在 Render，空闲后首次访问可能需要等待服务唤醒。在线环境依赖外部 AI、地图、天气等服务，部分功能可能受服务额度或网络状态影响。

## 核心流程

1. 用户创建行程，填写出发城市、目的城市、日期、人数、预算和旅行偏好。
2. Agent 生成包含活动、住宿、餐饮和跨城交通的结构化候选行程。
3. 后端对候选结果执行 Schema、时间、预算、营业时间、POI 和路线校验，并使用高德数据回填地点 ID 与坐标。
4. 用户查看候选方案后确认应用，也可以发起局部重排或整体调整。
5. 同行成员通过协作大厅共享需求、讨论方案，并由有权限的成员确认变更。
6. 最终行程在地图与日程视图中呈现，可查询交通方式、跳转地图导航，并记录费用和旅行手帐。

## 已实现功能

### AI 行程规划

- 基于 DeepSeek 的初次生成、整体修订和局部重排。
- 模型输出 JSON 规范化、Schema 校验和自动修复循环。
- AI 先生成候选，用户确认后再应用，避免直接覆盖现有行程。
- 支持从文字或攻略截图中抽取候选地点，经用户选择与高德校验后加入行程。
- 对 AI 调整提供自然语言摘要、变更项目和费用变化说明。

### 地点、路线与天气

- 高德 POI 查询、行政区划校验和地点坐标回填。
- 步行、骑行、驾车和公共交通四种路线查询。
- 地图按实际交通路线展示活动间连线，并支持跳转外部地图导航。
- 和风天气按城市与日期查询，生成后随行程保存。
- 外部服务暂时不可用时返回明确的降级提示，不伪造查询结果。

### 多人协作

- 行程成员邀请与所有者、可编辑、仅查看权限管理。
- 协作大厅群聊、`@Agent` 候选生成、系统变更消息和未读状态。
- 按行程隔离的 Agent 私聊和对话记录。
- 同行者需求填写、共享、代填与共同编辑。
- 基于版本号的乐观锁和 `409 Conflict` 冲突保护。
- 只读版本历史与自然语言变更摘要。

### 行程管理与旅行记录

- 活动新增、编辑、删除、拖动排序与跨天移动。
- 活动时间联动重排、营业时间、交通时长和费用展示。
- 费用记录、等额或按比例分摊、结算建议与结算标记。
- 旅行手帐、高光图片和文字记录。
- 用户头像、个人资料、旅行备忘录和 Agent 设置。

## 系统架构

```mermaid
flowchart LR
    U[Web / Android 演示端] --> F[React + TypeScript + Vite]
    F -->|REST / Bearer Token| B[FastAPI]
    B --> D[(PostgreSQL)]
    B --> L[DeepSeek]
    B --> A[高德 Web 服务]
    B --> Q[和风天气]
    B --> O[百度 OCR]
    F --> J[高德 JS API]
```

- 前端负责行程工作台、地图、协作大厅、费用、手帐和用户界面。
- 后端负责鉴权、权限、数据持久化、并发控制、Agent 编排、业务校验及外部服务接入。
- AI 结果不会直接写入正式行程，而是先经过结构化校验并形成候选，再由用户确认应用。

## 技术栈

| 模块 | 技术 |
| --- | --- |
| 前端 | React 19、TypeScript、Vite、Tailwind CSS、Lucide React |
| 后端 | Python 3.12、FastAPI、Pydantic、SQLAlchemy Async |
| 数据库 | PostgreSQL、Alembic |
| AI | DeepSeek Chat、JSON Schema、候选确认与自动纠错 |
| 地图与路线 | 高德 Web 服务 API、高德 JS API |
| 天气 | 和风天气 API |
| 图片文字识别 | 百度智能云 OCR |
| 测试与质量 | Pytest、Ruff、TypeScript Build |
| 部署 | Cloudflare Pages、Render |
| 移动端展示 | Capacitor Android 封装 |

## 仓库结构

```text
.
├── frontend/                 # React Web 前端
│   └── src/
│       ├── api/              # 统一 API Client 与类型
│       ├── components/       # 通用组件
│       ├── pages/            # 行程、协作大厅、工具、我的等页面
│       └── assets/           # 图片与视频素材
├── backend/                  # FastAPI 后端
│   ├── app/
│   │   ├── api/v1/           # REST 接口
│   │   ├── db/               # 数据库与模型
│   │   ├── integrations/     # AI、高德、天气、OCR 适配器
│   │   ├── schemas/          # 请求、响应和领域 Schema
│   │   └── services/         # Agent 与业务服务
│   ├── migrations/           # Alembic 数据库迁移
│   └── tests/                # 单元、集成和外部服务测试
├── docs/                     # 协作规则、Schema、Prompt 与联调文档
├── deploy/cloudflare/        # Web 部署说明
├── Project_Kickoff.pdf       # 课程项目要求
└── render.yaml               # Render 部署配置
```

## 本地运行

### 1. 环境要求

- Python 3.12+
- Node.js 20.19+ 或 22.12+
- PostgreSQL

### 2. 启动后端

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
cp .env.example .env
```

根据本机 PostgreSQL 配置修改 `backend/.env` 中的 `DATABASE_URL`，然后执行：

```bash
alembic upgrade head
uvicorn app.main:app --reload
```

后端默认运行在 <http://127.0.0.1:8000>，接口文档位于 <http://127.0.0.1:8000/docs>。

### 3. 启动前端

另开一个终端：

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

前端默认运行在 <http://localhost:5173>。`VITE_API_BASE_URL=auto` 时，页面会自动连接当前主机的 `8000` 端口，便于在同一局域网内使用手机测试。

## 环境变量

项目只提交 `.env.example`，请勿提交包含真实密钥的 `.env` 或 `.env.local`。

### 后端 `backend/.env`

| 变量 | 用途 |
| --- | --- |
| `DATABASE_URL` | PostgreSQL 异步连接地址 |
| `JWT_SECRET` | 登录令牌签名密钥 |
| `LLM_USE_FAKE` | 是否使用本地 Fake LLM；接入真实模型时设为 `false` |
| `DEEPSEEK_API_KEY` | DeepSeek API 密钥 |
| `AMAP_API_KEY` | 高德 Web 服务 API Key |
| `QWEATHER_API_HOST` | 和风天气专属 API Host |
| `QWEATHER_API_KEY` / `QWEATHER_JWT_TOKEN` | 和风天气鉴权信息，按鉴权方式二选一 |
| `BAIDU_OCR_API_KEY` / `BAIDU_OCR_SECRET_KEY` | 攻略截图文字识别凭据 |

### 前端 `frontend/.env.local`

| 变量 | 用途 |
| --- | --- |
| `VITE_API_BASE_URL` | 后端 API 地址；本地联调可使用 `auto` |
| `VITE_AMAP_JS_KEY` | 高德 Web 端 JS API Key |
| `VITE_AMAP_SECURITY_CODE` | 高德 JS API 安全密钥 |

高德 JS API Key 与后端的高德 Web 服务 Key 属于不同类型，不能混用。

## 测试与构建

后端静态检查与测试：

```bash
cd backend
source .venv/bin/activate
ruff check .
pytest
```

真实 PostgreSQL 与真实外部服务测试默认跳过，避免误用密钥或消耗额度；需要时可显式开启：

```bash
RUN_DB_INTEGRATION=1 pytest -q tests/test_backend_e2e_db.py
RUN_LIVE_EXTERNAL=1 pytest -q tests/test_live_external_e2e.py
```

前端生产构建：

```bash
cd frontend
npm run build
```

## 部署

当前线上版本采用：

- Cloudflare Pages：托管前端静态资源。
- Render：托管 FastAPI 后端。
- PostgreSQL：保存用户、行程、协作消息、AI 运行记录和旅行记录。

部署所需变量、构建命令和常见问题参见 [`deploy/cloudflare/README.md`](deploy/cloudflare/README.md)。线上密钥应只配置在部署平台的环境变量中，不能写入代码或提交到仓库。

## Android 演示版本

项目另有一个使用 Capacitor 将现有 React 前端封装而成的 Android 演示版本：

- 应用名称：行伴
- Android 包名：`com.xingban.travel`
- 与 Web 版共享业务逻辑及线上后端服务。
- 当前 Debug APK 仅用于内部测试和设计展示，没有公开下载地址。
- Android 工程由组员在本地生成，暂未纳入本仓库；本仓库的正式代码交付仍以 Web 系统为准。

## 设计原则与限制

- AI 负责提出方案，确定性代码负责校验，用户负责最终确认。
- POI、路线、天气和营业信息尽量采用外部服务结果；无可靠来源时明确标注估算或暂缺。
- DeepSeek、高德、和风天气和百度 OCR 均为外部依赖，可能受到额度、限流或网络波动影响。
- 费用模块仅提供记录与分摊建议，不处理真实支付。
- 历史版本用于追溯，不提供自动回滚。

## 相关文档

- `Project_Kickoff.pdf`：课程要求与最终展示标准。
- `AI 多人旅行规划助手 · 项目完整指导书 (1).docx`：项目完整指导书。
- `backend/README.md`：后端能力、配置和测试说明。
- `frontend/README.md`：前端配置和联调说明。
- `docs/`：多人协同、行程边界交通、Schema、Prompt 和联调资料。
