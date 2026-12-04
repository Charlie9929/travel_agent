# 免费部署说明

当前已部署实例：

- 网页：<https://travel-agent-bf1.pages.dev>
- 后端 API：<https://travel-agent-api.onrender.com>
- API 文档：<https://travel-agent-api.onrender.com/docs>

当前采用三部分：

- Cloudflare Pages：部署 `frontend/` 静态前端，免费。
- Render Free Web Service：部署 `backend/` FastAPI，免费，但闲置 15 分钟后会休眠，首次访问可能等待约一分钟。
- Supabase Free：提供公网 PostgreSQL。免费项目低活跃时可能被暂停。

Cloudflare Containers 不在本方案中使用，它需要付费 Workers 计划。

## 1. 准备 Supabase 数据库

在 Supabase 创建 Free 项目，复制 PostgreSQL 连接串，格式需要适配本项目：

```text
postgresql+asyncpg://用户名:密码@主机:5432/postgres
```

如果 Supabase 给的是 `postgres://` 或 `postgresql://`，只需把开头改成
`postgresql+asyncpg://`，其余内容保持不变。

## 2. 部署后端到 Render

在 Render 选择 `New -> Blueprint`，连接 GitHub 仓库并选择 `main` 分支，使用根目录的
`render.yaml`。创建时填写：

- `DATABASE_URL`：Supabase 的 PostgreSQL 连接串。
- `JWT_SECRET`：一段随机长字符串，不要提交到 Git。
- `DEEPSEEK_API_KEY`：暂时没有可以留空，保持 `LLM_USE_FAKE=true`。
- `AMAP_API_KEY`：暂时没有可以留空，地图地点和路线相关能力会降级。
- 和风天气相关 Secret：暂时没有可以留空，天气能力会降级。

当前 Render 后端地址为：

```text
https://travel-agent-api.onrender.com
```

先检查：

```bash
curl https://travel-agent-api.onrender.com/health
```

## 3. 部署前端到 Cloudflare Pages

导入同一个 GitHub 仓库，设置：

```text
Root directory: frontend
Build command: npm ci && npm run build
Build output directory: dist
Production branch: main
```

添加环境变量：

```text
VITE_API_BASE_URL=https://travel-agent-api.onrender.com/api/v1
VITE_AMAP_JS_KEY=<高德 Web 端 JS API Key>
VITE_AMAP_SECURITY_CODE=<高德 JS API 安全密钥>
```

这里的高德 JS Key 与后端高德 Web 服务 Key 不是同一个配置项。

当前 Cloudflare Pages 地址已经配置到 Render 的 `CORS_ORIGINS`。如果更换网页地址，回到 Render 把它改成 JSON 数组，例如：

```json
["https://travel-agent-bf1.pages.dev"]
```

保存并重新部署后，前端才能正常调用后端。

## 4. 免费方案的限制

- Render 免费后端闲置会休眠，第一次打开接口会慢一些。
- Render 本地文件系统不持久，当前头像和旅行照片上传到 `/tmp/uploads`，重启或重新部署后可能丢失；正式使用应改接对象存储。
- Supabase Free 数据库容量有限，且低活跃项目可能暂停；适合课程展示和测试，不适合承诺长期在线。
- 没有 DeepSeek Key 时只能使用 Fake Agent；没有高德或和风 Key 时，对应地图、路线、天气功能不可完整使用。
- 所有 Key 只填在 Render/Cloudflare 的环境变量中，不要写进仓库文件。
