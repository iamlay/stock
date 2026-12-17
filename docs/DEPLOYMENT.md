# 部署手册

> 日常维护、故障排查、回滚请看 [运维操作手册](OPERATIONS.md)。：Vercel + Railway + GitHub Actions

> 架构：Next.js 部署 Vercel；FastAPI + PostgreSQL 部署 Railway；ETL 由 GitHub Actions 定时触发。

```text
浏览器
  │
  ├─ Vercel (Next.js, SSR)
  │      │ API_BASE_URL / NEXT_PUBLIC_API_BASE_URL
  │      ▼
  └─ Railway (FastAPI + PostgreSQL)

GitHub Actions ──(公网 DATABASE_URL)──► Railway PostgreSQL
```

---

## 1. 前置条件

- GitHub 仓库：`iamlay/stock`
- Railway 账号（Hobby 即可）
- Vercel 账号（商业用途需 Pro）
- 一个可用的域名（可选）

---

## 2. Railway：API + PostgreSQL

### 2.1 创建项目

1. Railway → **New Project** → **Deploy from GitHub repo** → 选择 `iamlay/stock`。
2. 服务设置：
   - **Root Directory**：仓库根目录（留空）
   - Railway 会自动读取根目录的 `railway.json`，使用 `apps/api/Dockerfile`。
3. 同一项目内 **New → Database → PostgreSQL**。

### 2.2 配置 API 变量

在 API 服务的 **Variables** 中添加：

| 变量 | 值 |
|---|---|
| `STOCKLAB_DATABASE_URL` | `${{Postgres.DATABASE_URL}}`（Railway 引用变量） |
| `STOCKLAB_ENV` | `production` |
| `STOCKLAB_CORS_ORIGINS` | `https://你的域名.vercel.app` |
| `STOCKLAB_CORS_ORIGIN_REGEX` | `https://.*\.vercel\.app`（可选，放行 Preview） |
| `STOCKLAB_JWT_SECRET` | 随机 32 字节以上 |
| `STOCKLAB_OTP_SECRET` | 另一条随机 32 字节 |
| `STOCKLAB_AUTH_DEV_MODE` | `false`（邮箱登录不受影响；手机号验证码会返回 503） |
| `STOCKLAB_SMS_PROVIDER` | `none`（接入短信后改） |
| `STOCKLAB_GUEST_DAILY_LIMIT` | `20` |
| `STOCKLAB_FREE_DAILY_LIMIT` | `50` |
| `STOCKLAB_REGISTRATION_INVITE_CODE` | 可选；固定邀请码 |
| `STOCKLAB_REGISTRATION_INVITE_REQUIRED` | `true` 时注册必须使用有效邀请码 |
| `STOCKLAB_SMTP_HOST` | SMTP 主机，例如 `smtp.qq.com` |
| `STOCKLAB_SMTP_PORT` | `465`（SSL）或 `587`（STARTTLS） |
| `STOCKLAB_SMTP_USERNAME` | SMTP 登录名，通常是邮箱 |
| `STOCKLAB_SMTP_PASSWORD` | SMTP 授权码 / API Key，不是邮箱登录密码 |
| `STOCKLAB_SMTP_FROM` | 发件人，例如 `StockLab <hi@yourdomain.com>` |
| `STOCKLAB_SMTP_STARTTLS` | `true`（587 端口） |
| `STOCKLAB_SMTP_SSL` | `true`（465 端口） |
| `STOCKLAB_FRONTEND_URL` | 前端公网地址，用于拼接验证/重置链接 |

> `postgres://` / `postgresql://` 会被自动规范化为 `postgresql+psycopg://`，不需要手改。

### 2.2.1 邮箱服务（验证 + 重置密码）

生产环境必须配置 SMTP。常用免费方案：

| 服务 | 主机 | 端口 | 说明 |
|---|---|---|---|
| QQ 邮箱 | `smtp.qq.com` | `465` | `SMTP_SSL=true`，密码填授权码 |
| 163 邮箱 | `smtp.163.com` | `465` | 同上 |
| Gmail | `smtp.gmail.com` | `587` | `STARTTLS=true`，使用应用专用密码 |
| Resend | `smtp.resend.com` | `587` | 用户名 `resend`，密码 API Key，发件域名需验证 |

示例（QQ 邮箱）：

```text
STOCKLAB_SMTP_HOST=smtp.qq.com
STOCKLAB_SMTP_PORT=465
STOCKLAB_SMTP_USERNAME=your@qq.com
STOCKLAB_SMTP_PASSWORD=授权码
STOCKLAB_SMTP_FROM=StockLab <your@qq.com>
STOCKLAB_SMTP_SSL=true
STOCKLAB_SMTP_STARTTLS=false
STOCKLAB_FRONTEND_URL=https://stocklabweb-production.up.railway.app
```

未配置 SMTP 且 `AUTH_DEV_MODE=false` 时，注册会返回 503，不会创建无法验证的账号。

### 2.2.2 Railway 发不出邮件：改用 HTTPS API

Railway 容器可能无法访问 `smtp.qq.com:465`，日志表现为：

```text
OSError: [Errno 101] Network is unreachable
```

这不是授权码问题，是出站网络限制。改用 HTTPS 邮件 API：

**Resend（推荐，免费额度）**

1. 注册 [resend.com](https://resend.com)，验证域名（如 `iamlay.com`）；
2. 创建 API Key；
3. Railway 变量：

```text
STOCKLAB_EMAIL_PROVIDER=resend
STOCKLAB_RESEND_API_KEY=re_xxxxxxxx
STOCKLAB_EMAIL_FROM=StockLab <noreply@iamlay.com>
STOCKLAB_FRONTEND_URL=https://stock.iamlay.com
STOCKLAB_AUTH_DEV_MODE=false
```

**Brevo（可验证单个发件邮箱，不一定要域名）**

```text
STOCKLAB_EMAIL_PROVIDER=brevo
STOCKLAB_BREVO_API_KEY=xkeysib-xxxxxxxx
STOCKLAB_EMAIL_FROM=StockLab <your@163.com>
```

> `EMAIL_FROM` 必须与 Resend 验证的域名或 Brevo 验证的发件人一致。
> `FRONTEND_URL` 只能填一个地址，不能逗号并列。

### 2.3 生成域名

API 服务 → **Settings → Networking → Generate Domain**，得到：

```text
https://stocklab-api-production-xxxx.up.railway.app
```

访问 `/healthz` 应返回：

```json
{"status":"ok","service":"stocklab-api","version":"0.1.0"}
```

### 2.4 迁移

容器启动命令已包含 `alembic upgrade head`，首次部署自动建表。若失败，查看 Deploy Logs。

### 2.5 数据库公网地址（给 GitHub Actions）

PostgreSQL 服务 → **Variables** → 复制 `DATABASE_PUBLIC_URL`，改写成：

```text
postgresql+psycopg://postgres:密码@xxx.proxy.rlwy.net:PORT/railway?sslmode=require
```

存入 GitHub Secret：`STOCKLAB_DATABASE_URL`。

---

## 3. Vercel：前端

1. Vercel → **Add New Project** → 导入 `iamlay/stock`。
2. **Root Directory** 选择 `apps/web`。
3. Framework 自动识别 Next.js；若未识别，手动选 Next.js。
4. 环境变量（Production / Preview 都加）：

| 变量 | 值 |
|---|---|
| `API_BASE_URL` | Railway API 域名（服务端 SSR 用） |
| `NEXT_PUBLIC_API_BASE_URL` | 同一个 Railway API 域名（浏览器用） |

5. Deploy。

> 若 Vercel 提示找不到 pnpm workspace：
> - 项目设置里开启 **Include source files outside of the Root Directory**；
> - Install Command 改为 `cd ../.. && pnpm install --frozen-lockfile`；
> - Build Command 改为 `cd ../.. && pnpm --filter @stocklab/web build`。

6. 绑定自定义域名后，把新域名加入 Railway 的 `STOCKLAB_CORS_ORIGINS`（逗号分隔）。

### 3.1 自定义域名（示例：stock.iamlay.com）

前端绑定 `https://stock.iamlay.com` 后，API 侧同步改两个变量：

```text
STOCKLAB_CORS_ORIGINS=https://stock.iamlay.com
STOCKLAB_FRONTEND_URL=https://stock.iamlay.com
```

- `CORS_ORIGINS` 不更新，浏览器登录/注册会被 CORS 拦截；
- `FRONTEND_URL` 不更新，验证邮件和重置密码邮件里的链接仍指向旧域名；
- 旧域名如果还要保留，用逗号并列：`https://stock.iamlay.com,https://old.example.com`。

> 切换域名后，`localStorage` 里的 JWT 属于旧 origin，用户需要在新域名重新登录一次。

---

## 3.5 推荐：Railway Cron 跑盘后每日 ETL（避免 GitHub Actions 定时延迟）

GitHub Actions 免费 `schedule` 在高峰期可能出现 10+ 小时排队延迟甚至漏触发，推荐直接在 Railway 内建一个盘后 Cron 服务（走内网连接，准点执行且不依赖公网数据库）：

1. 同一项目 → **New → GitHub Repo** → 选同一个仓库；
2. 服务设置：
   - Root Directory：仓库根目录
   - Builder：Dockerfile
   - Dockerfile Path：`apps/api/Dockerfile`（与 API 复用同一镜像，已包含 `etl` 与 `app`；也可用 `etl/Dockerfile`）
3. 变量：

```text
STOCKLAB_DATABASE_URL=${{Postgres.DATABASE_URL}}
STOCKLAB_APNS_TEAM_ID=<与 API 服务一致>
STOCKLAB_APNS_KEY_ID=<与 API 服务一致>
STOCKLAB_APNS_PRIVATE_KEY_PEM=<与 API 服务一致>
STOCKLAB_IOS_BUNDLE_ID=com.iamlay.stocklab
```

（若需要触发邮件提醒，一并配置邮件相关变量；若未配置 APNs 变量，盘后提醒只会写站内记录而跳过 iOS 推送；若不想在此任务触发提醒，请加 `--skip-alerts` 交由独立提醒任务执行，避免多任务抢先去重导致漏推。）

4. **Settings → Deploy → Custom Start Command**：

```bash
python -m etl.cli daily-all
```

`daily-all` 会按顺序一次性完成：
- ETF 增量日线（近 30 天）+ 份额 + 估值 + 交易日历；
- 全市场 4,800+ 个股最新收盘价、涨跌幅、市值、PE/PB 与股息率重算；
- 已建 K 线历史个股的**当日收盘 K 线增量写入**（含盘中/非交易日保护与除息日自动重刷前复权历史）；
- 自选/持仓实时行情快照强制校准 + 自选提醒检查。

5. **Settings → Cron Schedule**：

```text
30 10 * * 1-5
```

Railway Cron 使用 UTC，`10:30 UTC` 即北京时间工作日 `18:30`。不需要公网域名。

6. 首次全量：把 Start Command 临时改成：

```bash
python -m etl.cli sync-all --start 2016-01-01 --delay 0.2 && python -m etl.cli sync-shares && python -m etl.cli sync-valuation
```

手动触发一次，跑完再改回 `python -m etl.cli daily-all`。

> 该方案不需要 `DATABASE_PUBLIC_URL`，也不需要 GitHub Secret；GitHub Actions 的 `etl.yml` 可继续保留作为手动补跑与兜底（重复执行幂等）。

## 3.6 邀请码过期 Cron（可选）

> 如果按 3.7 建一个 5 分钟维护 Cron，用 `etl.cli cron` 会同时处理邀请码过期，**不需要单独建本服务**。

每天把过期但未使用的邀请码标记为 `expired`。

1. 同一项目 → **New → GitHub Repo** → 选同一个仓库；
2. 服务设置：
   - Root Directory：仓库根目录
   - Builder：Dockerfile
   - Dockerfile Path：`apps/api/Dockerfile`
3. **Settings → Deploy → Custom Start Command**：

```bash
python -m app.cli expire-invites
```

4. **Settings → Cron Schedule**：

```text
0 19 * * *
```

Railway Cron 使用 UTC，`19:00 UTC` 即北京时间次日 `03:00`。

5. 变量：

```text
STOCKLAB_DATABASE_URL=${{Postgres.DATABASE_URL}}
```

6. 不需要公网域名，也不需要额外 Secret。

运行日志应出现：

```text
expired invites: 3
```

> 后台打开邀请码列表、批次、导出时也会惰性执行过期标记；Cron 只是保证没人访问时状态也能更新。

## 3.7 5 分钟股票报价（GitHub Actions）

当前使用独立 `.github/workflows/stock-quotes.yml`，Actions 中名称为 **Stock Quotes**。推送到默认分支后启用定时触发：工作日北京时间09:00–15:59每5分钟；命令内部按北京时间跳过午休和非交易时段。当前时段判断不识别法定节假日，节假日可能读取上一交易日快照，界面仍显示原始报价时间。

- 复用仓库 Secret `STOCKLAB_DATABASE_URL`（Railway公网连接），与现有ETL一致。
- 执行 `python -m etl.cli stock-watchlist-quotes`，合并自选股和未归档账本当前持仓。只更新股票报价，不跑全市场ETL、ETF报价、邀请码维护或数据库迁移。
- 支持 **Actions → Stock Quotes → Run workflow**；非交易时段验收可勾选 `force`，定时执行不强制刷新。
- 同一任务不并发执行，超时10分钟；缺Secret或抓取失败明确报错。现有18:30 ETL保持不变。
- 无需新增或更新Railway Cron服务；如果另有旧Cron执行同样任务，避免重复启用。
- GitHub定时任务只在默认分支执行，可能排队延迟，并非严格实时；公网仓库长期无活动也可能停用定时任务。见[GitHub官方说明](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)。

验收日志示例：`stock watchlist quotes codes=... rows=... latest=...`；非交易时段正常输出 `skip: outside A-share trading session`。先确保既有API迁移已部署，再运行本任务。本次不新增迁移。

### 备选：Railway Cron（仅供选择，不是当前默认部署）

1. 同一项目 → **New → GitHub Repo** → 选同一个仓库；
2. 服务设置：
   - Root Directory：仓库根目录
   - Builder：Dockerfile
   - Dockerfile Path：`apps/api/Dockerfile`
3. **Settings → Deploy → Custom Start Command**：

```bash
python -m etl.cli cron
```

`cron` 每次会：

1. 把过期未用邀请码标记为 `expired`；
2. 交易时段内刷新ETF、自选股及未归档账本当前持仓股票的最新报价；
3. 非交易时段跳过报价，只做邀请码过期。

4. **Settings → Cron Schedule**：

```text
*/5 1-7 * * 1-5
```

- UTC 01:00–07:59 覆盖北京时间 09:00–15:59；
- 脚本内部会跳过午休、非交易日和收盘后；
- 不需要公网域名。

5. 变量：

```text
STOCKLAB_DATABASE_URL=${{Postgres.DATABASE_URL}}
```

日志应出现：

```text
cron: quotes=20 latest=2026-10-20T14:35:00 expired_invites=0
```

> 仓库根目录的 `railway.json` 指向 `apps/api/Dockerfile`，所以 cron 服务也复用这个镜像；镜像里已包含 `etl` 代码。
> 如果 Railway 仍按 `etl/Dockerfile` 构建，改成 `apps/api/Dockerfile`。
> 手动测试加 `--force`：`python -m etl.cli cron --force`。

---

## 4. GitHub Actions：ETL

工作流：`.github/workflows/etl.yml`

- 定时：工作日 18:30（北京时间）；
- 手动：Actions → ETL → Run workflow；
- 首次部署勾选 **full**，拉取 2016 年至今全量；
- 之后每天增量 30 天 + 份额 + 估值 + **个股最新价/股息率重算**；
- 个股分红：每周一 19:00 由 `stock-dividends.yml` 刷新。

个股相关任务：

| 工作流 | 时间 | 内容 |
|---|---|---|
| `etl.yml` | 工作日 18:17（兜底，推荐改由 Railway Cron 跑 `daily-all`） | ETF 日线 + 个股价格/指标 + 当日个股 K 线增量 |
| `stock-dividends.yml` | 周一 19:00 | 个股批量分红 + TTM 重算 |
| `stock-seed.yml` | 手动 | 首次灌 500 只 + 行业 |
| `stock-full.yml` | 手动 | 扩到 5,000 只 + 批量分红 + 粗行业 |
| `stock-bars.yml` | 每周日 20:19 | 高股息前 2,000 只 K 线补全与缺口修复 |
| `stock-financials.yml` | 每月 1 日 21:00 | 全市场 5,000 只年报/季报 |
| `stock-industry-detail.yml` | 每季度首日 20:30 | 高股息前 500 只三级行业 |

必须配置的 Secret：

| Secret | 值 |
|---|---|
| `STOCKLAB_DATABASE_URL` | Railway `DATABASE_PUBLIC_URL`（带 `+psycopg` 和 `sslmode=require`） |
| `STOCKLAB_ALERT_WEBHOOK` | 可选，质量检查失败时的 Slack/Discord/飞书 Webhook |

---

## 5. 首次上线检查清单

- [ ] Railway API `/healthz` 返回 200
- [ ] Railway 日志无迁移错误
- [ ] GitHub Actions 手动跑一次 `full=true`，`etl.cli status` 有数据
- [ ] 创建管理员：本地或 CI 执行
      `STOCKLAB_DATABASE_URL=... python -m app.cli create-admin --phone 139xxxxxxxx`
- [ ] 用邮箱注册/登录 → 个人中心 → 生成兑换码 → 兑换 → 回测 → 历史
- [ ] 未验证邮箱登录返回 403，验证后可登录
- [ ] 收到验证邮件，点击链接后个人中心显示“已验证”
- [ ] 退出登录 → 忘记密码 → 收到重置邮件 → 设置新密码 → 旧密码失效
- [ ] Vercel 域名加入 CORS
- [ ] 手机号验证码登录在短信服务接入前应返回 503（`AUTH_DEV_MODE=false`）
- [ ] 页脚可打开用户协议、隐私政策、免责声明
- [ ] 备份 Railway PostgreSQL（每日自动备份需在 Railway 开启）

---

## 6. 成本

| 项 | 费用 |
|---|---|
| Railway API（0.25 vCPU / 512 MB） | ≈ $10/月 |
| Railway PostgreSQL（0.25 vCPU / 512 MB + 10 GB） | ≈ $12/月 |
| Vercel（商业用途 Pro） | $20/月 |
| GitHub Actions | 免费额度足够 |
| **合计** | **≈ $42/月** |

如果 PostgreSQL 用 Neon 免费版，可降到 ≈ $30/月。

---

## 7. 常见错误

### `The executable pnpm could not be found`

这不是 API 代码的问题，而是 Railway 没有走 Dockerfile，正在用 Nixpacks 或自定义 Start Command 启动仓库。

修复顺序：

1. **Service → Settings → Source**
   - Root Directory 留空（仓库根目录），不要选 `apps/api`。
2. **Service → Settings → Build**
   - Builder 选 `Dockerfile`
   - Dockerfile Path 填 `apps/api/Dockerfile`
3. **Service → Settings → Deploy**
   - Custom Start Command **清空**（使用 Dockerfile 里的 uvicorn 命令）
   - Healthcheck Path 填 `/healthz`
4. 重新 Deploy。

构建日志应该出现：

```text
Using Dockerfile
...
Successfully built ...
```

启动日志应该是：

```text
alembic upgrade head
INFO:     Uvicorn running on http://0.0.0.0:8000
```

而不是 `pnpm install` / `pnpm start`。

> 如果 Root Directory 必须是 `apps/api`，当前 Dockerfile 不适用（它按仓库根目录复制 `apps/api/...`）。此时要么把 Root Directory 改回仓库根目录，要么单独维护一份 context 为 `apps/api` 的 Dockerfile。

### Vercel 构建找不到 workspace

见第 3 节的 pnpm workspace 配置。

### 页面仍显示「示例数据」

API 已返回真实数据，但 Next.js 服务端组件连不上 API，通常是 Web 服务缺少：

```text
API_BASE_URL=https://你的-api.up.railway.app
```

`NEXT_PUBLIC_API_BASE_URL` 只影响浏览器，服务端组件用的是 `API_BASE_URL`。
检查变量没有末尾 `/`，保存后重新部署 Web。

---

## 8. 已知限制

- Railway 容器启动时会跑迁移，多副本部署会并发执行；当前单副本没问题。
- GitHub Actions 依赖 Railway 公网数据库，需确保 `DATABASE_PUBLIC_URL` 可用。
- Vercel Preview 域名默认被 CORS 拦截，需配置 `CORS_ORIGIN_REGEX` 或手动加域名。
- `NEXT_PUBLIC_API_BASE_URL` 是构建时变量，换 API 域名要重新部署前端。
- 本方案不包含短信服务商、支付回调、对象存储。


### V2-38 权益迁移发布说明

先执行 Alembic 升级到 `e6a2c9f08314`，再发布 API，最后发布 Web。新 Web 依赖 `/me.entitlements`。
迁移会增加 `users.trial_started_at`、`entitlement_source`，保留已有试用到期时间；未使用的旧 trial 码改为 7 天。可追溯的历史试用兑换者即使已升级付费，也会保留已领取标记。

旧兑换表没有逐次使用明细；如曾发放多次使用 trial 码，需根据业务留存记录补齐早期领取用户的 `trial_started_at`，否则数据库无法识别这些历史领取者。不要通过清空领取标记重新发放试用。

回滚应用时保留新增列和领取记录；不要将数据库降级作为常规回滚步骤，以免丢失一次性领取记录。前台试用入口由 V2-39 接入。

并发回归使用隔离 schema，不连接生产库：

```bash
STOCKLAB_TEST_POSTGRES_URL=postgresql+psycopg://USER@HOST/TEST_DB \
  .venv/bin/python -m pytest apps/api/tests/test_membership_concurrency.py -q
```

测试账号须可创建/删除 schema；未设置变量时，这组 PostgreSQL 专用测试会跳过，不能据此宣称并发验收通过。


### V2-39 试用入口发布说明

本次不新增数据库迁移，依赖 V2-38 的 `e6a2c9f08314`。先部署 Railway API（包含只读 `GET /api/v1/backtests/quota`），再部署 Web；不要仅凭 GitHub 推送成功认定 API 部署或迁移已完成。

在内部验证账号上检查个人中心：首次点击才领取，领取前后回测已用次数不变，展示准确到期时间，重复点击不续期；已有会员不显示领取按钮。过期后高级功能关闭、基础能力保留。网络失败/403/429 不得显示开通成功。

现有 `.github/workflows/ci.yml` 已增加 `pnpm --filter @stocklab/web test:trial`；数据抓取、提醒、备份等定时 workflows 无需修改。尚未执行线上领取或真实支付；正式灰度遵循开发计划 19.6 的发布门槛。


### V2-40 登录与购买上下文发布说明

无新增数据库迁移。先部署接受 `next_path` 的 API，再部署 Web。回跳 URL 现在会合并 `payment=return`、真实订单号和安全 `next`；自定义配置原有的其他参数与锚点保留。若使用自定义回跳页面，推荐指向本站 `/account`，该页面提供手动返回原研究页面的入口。

上线后以测试账号验证：研究页面进入定价，选择支付方式，登录后仍显示原套餐/方式且未自动创建订单；主动支付后回跳保留原页面。不要据 `payment=return` 或用户已有会员状态判定新订单已支付，V2-41 已在本地接入按订单确认，部署后应以该接口响应为准。

策略页只在用户提交“运行回测”时计算；登录与支付返回时保留参数、移除执行标记。`next` 不保存尚未提交到 URL 的表单草稿，也不自动重放添加自选等写操作。


### V2-41 订单确认发布说明

本次无数据库迁移。API 新增订单查询字段 `delivered_at` 并设置 `Cache-Control: no-store`，只允许查询本人在线订单；新增 `python-multipart` 依赖以支持支付通道的 POST 表单回调。应先确认 API 部署成功，再验收 Web。若 Web 先上线、旧 API 尚缺少交付时间字段，会显示“暂无法确认”，而不会误报成功；API 更新后可手动重试。

支付回跳需带 `payment=return&order=实际订单号`；默认和自定义地址会由后端补入。个人中心按订单串行查询，最多 60 秒、每次请求最多 10 秒，超时可手动重试。已有会员的新待支付订单必须保持待确认；浏览器参数不得用于认定付款。订单交付成功后会员资料刷新失败，应保留订单成功状态并提示刷新资料。

CI 的 API job 使用独立 PostgreSQL 16 服务和测试凭据，自动执行并发与事务回滚测试，不使用 Railway 数据库或生产 Secret。数据抓取、提醒、备份等 workflows 未改动。上线验证仍需检查 GitHub Actions 与 Railway/Web 部署日志；本地模拟回调通过不等同于真实支付通道验收。

### V2-42 高级价值预览发布说明

新增迁移 `f7b3d1a29465`（前置 `e6a2c9f08314`），为 `users` 添加可空 `advanced_preview_code`。Railway API 的现有启动命令会先执行 `alembic upgrade head`；需确认迁移及 API 健康检查成功，再验收 Web。若 Web 先部署，旧 API 会使预览显示加载失败，但原会员权限不变。无需修改数据抓取、提醒、备份 workflows。

API 环境变量（无需前端构建变量）：

| 变量 | 默认值 | 用途 |
|---|---|---|
| `STOCKLAB_ADVANCED_SAMPLES_ENABLED` | `true` | 三类匿名固定教学样例；设 false 后隐藏样例，保留原升级入口 |
| `STOCKLAB_STOCK_PREVIEW_ENABLED` | `false` | 个人单标的预览总开关；关闭后读写均停止，保留绑定 |
| `STOCKLAB_STOCK_PREVIEW_USER_IDS` | 空 | 内部测试账号 ID，逗号分隔；仍需开启总开关 |
| `STOCKLAB_STOCK_PREVIEW_PERCENT` | `0` | 0–100 的稳定账号分桶比例；与内部名单取并集 |

先开启总开关，仅填内部验证账号、比例保持 0；V2-44 关键事件就绪并通过开发计划 19.6 门槛后，再考虑设为 10 开始灰度。本次交付不启用线上灰度，不自动开始试用。个人预览只对已验证邮箱且没有有效高级权益的账号开放。

`GET /api/v1/previews/samples` 不读取个人数据，返回固定虚构标的、日期、用途和示例标记。`GET /api/v1/previews/personal` 返回本人可选股票自选或已绑定预览；`POST` 仅接受 `{"code":"六位股票代码"}`，使用用户行锁防止并发换标的，重复绑定相同股票幂等。禁止额外字段、查询参数、分页及日期范围；只展示三档网格、最新日线 20 期布林和最新一期两项财务指标。完整高级接口仍校验会员/试用权益。

绑定在网格/布林/财务之间共用，删除自选或升级到期不会重置；已删除的自选须重新加入才能继续查看。ETF 暂不纳入此股票预览，可看固定样例及原有 ETF 基础能力。回滚应用或关闭开关时保留新列及绑定，生产环境不要执行数据库降级来清空预览次数。

### V2-43 场景升级与任务恢复发布说明

本次无新增数据库迁移或环境变量，正常发布 Web 即可；依赖现有 `/me.entitlements`、套餐及订单交付查询接口。API 的现有权限校验与收费规则保持不变，V2-42 的预览灰度开关也不变。

验收时检查：

1. 免费账号股票 + ETF 合计达到 10 个后，再添加时显示价格和升级入口；500、邮箱权限等其他错误只显示错误，不提示付费解决。
2. 自选页套餐链接保留分组与筛选；股票/ETF 详情保留代码、查询及锚点。提醒高级选项作为草稿保存在返回 URL 中，不代表已经保存或开通。
3. 免费账号保存普通提醒请求只包含 `price_pct`、`dividend`、`email`，不会因附带会员参数而失败；高级提醒在有有效权益后需手动保存。提醒加载失败可重试，不把所有网络故障都当成未登录。
4. 当前订单确认为 `delivered` 后出现对应任务返回链接；已有会员的待付款订单不能提前展示此入口。返回提醒时核对草稿后保存，返回策略时确认参数后再运行，返回自选标的时再次点击加入。
5. 回测历史升级返回 `/account#history`；会员区续费返回 `/account#membership`。过期会员显示续费入口，套餐加载失败不显示缓存或硬编码价格。

GitHub Actions 新增 `pnpm --filter @stocklab/web test:task-context`，验证草稿过滤、免费提醒请求字段、筛选恢复、安全返回及自选上限识别。原有 CI 和 Railway 自动部署继续使用现有配置。浏览器模拟流程通过不等同于线上支付验收。
