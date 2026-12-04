# 行伴：AI 多人旅行规划助手

行伴是一款面向多人出行场景的 AI 旅行规划与协作产品。用户可以通过自然语言提出目的地、日期、预算和偏好，由 Agent 生成结构化行程；系统随后结合高德地图、天气、营业时间、预算和时间约束完成校验，并允许同行成员共同讨论、调整和确认方案。

项目以 Web 系统作为主要交付成果，同时提供一个基于 Capacitor 封装的 Android 演示版本。

## 在线体验

- Web：<https://travel-agent-bf1.pages.dev/>
- API 基础地址：<https://travel-agent-api-e9fw.onrender.com/api/v1>

线上后端部署在 Render，空闲后首次访问可能需要等待服务唤醒。在线环境依赖外部 AI、地图、天气等服务，部分功能可能受服务额度或网络状态影响。

## 核心流程

```text
用户需求 → Agent 生成候选 → 地图/天气核验 → Schema 与业务规则校验
→ 自动修复或降级 → 用户确认 → 版本化保存与多人协同
```

初次生成采用“快速初稿 + 后台质量门”模式：模型先产出结构化初稿，前端立即展示；后台继续核验真实地点、路线和天气，最终通过质量门后才写入正式行程。前端通过 SSE 展示实时阶段进度，外部查询使用短期缓存和同查询并发去重。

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
    F -->|REST / SSE / Bearer Token| B[FastAPI]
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
│   │   ├── api/v1/           # REST 与 SSE 接口
│   │   ├── db/               # 数据库与模型
│   │   ├── integrations/     # AI、高德、天气、OCR 适配器
│   │   ├── schemas/          # 请求、响应和领域 Schema
│   │   └── services/         # Agent 与业务服务
│   ├── migrations/           # Alembic 数据库迁移
│   └── tests/                # 单元、集成和外部服务测试
├── docs/                     # 质量评测和联调文档
├── deploy/cloudflare/        # Web 部署说明
└── render.yaml               # Render 部署配置
```

## 本地运行

### 启动后端

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
cp .env.example .env
alembic upgrade head
uvicorn app.main:app --reload
```

### 启动前端

另开一个终端：

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

项目只提交 `.env.example`，请勿提交包含真实密钥的 `.env` 或 `.env.local`。

## 测试与构建

后端静态检查与测试：

```bash
cd backend
source .venv/bin/activate
ruff check .
pytest -q
```

当前离线测试结果：**104 passed，2 skipped**；前端 `npm run build` 已通过。真实配置测试、延迟采样和限制说明见 [`docs/agent-quality-evaluation.md`](docs/agent-quality-evaluation.md)。

真实 PostgreSQL 与真实外部服务测试默认跳过，需要时可显式开启：

```bash
RUN_DB_INTEGRATION=1 pytest -q tests/test_backend_e2e_db.py
RUN_LIVE_EXTERNAL=1 pytest -q tests/test_live_external_e2e.py
```

## 部署

- Cloudflare Pages：托管前端静态资源。
- Render：托管 FastAPI 后端。
- PostgreSQL：保存用户、行程、协作消息、AI 运行记录和旅行记录。

部署所需变量、构建命令和常见问题参见 [`deploy/cloudflare/README.md`](deploy/cloudflare/README.md)。线上密钥只能配置在部署平台的环境变量中。

## 设计原则与限制

- AI 负责提出方案，确定性代码负责校验，用户负责最终确认。
- POI、路线、天气和营业信息尽量采用外部服务结果；无可靠来源时明确标注估算或暂缺。
- DeepSeek、高德、和风天气和百度 OCR 均为外部依赖，可能受到额度、限流或网络波动影响。
- 费用模块仅提供记录与分摊建议，不处理真实支付。
- 历史版本用于追溯，不提供自动回滚。

## 项目仓库

- GitHub：<https://github.com/Charlie9929/travel_agent>
- 后端接口说明：见 [`backend/README.md`](backend/README.md)
- 部署说明：见 [`deploy/cloudflare/README.md`](deploy/cloudflare/README.md)
