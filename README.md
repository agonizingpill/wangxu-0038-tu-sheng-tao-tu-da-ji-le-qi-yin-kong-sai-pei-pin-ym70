# 土声 · 陶土打击乐器音孔塞配频

桂陶工坊有一位验收师和三位试奏技师。现用 `碰哨塞配深度表.csv` 将器身、物理塞号及频谱抄在同一表里。塞件配给另一器身后有重复交割风险，单次谐波偏差会影响建议，实际验证不足可能造成出库后重配。土声把序列号、测量片段、拟合深度及三次最终试奏锁进一只套件。样本频率与工坊均为模拟。

## 启动与入口

```bash
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://localhost:18617/health
```

Nginx 18617、FastAPI 19617、PostgreSQL 18117，与 Python worker、Redis 为五服务。接口说明位于 `/openapi.json`。域代码位于 `backend/domain/`，表约束在 `backend/migrations/`。本地可安装后端 requirements 并设置 `PROJECT_ID`、`DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`，分别启动 `uvicorn main:app` 和 `python -m core.queue_worker`。种子创建两器身和两塞件，重复播种保留实测。MIT License。

使用 `/auth/login` 获取 JWT。验收师 `admin / admin-wangxu-demo` 管器身库存和签交割，技师 `operator / operator-wangxu-demo` 记录实测和拟合，观察者 `viewer / viewer-wangxu-demo` 查询音片和配套号。

## 当班流程

1. 09:00 查看桂陶碰哨 `GUI-BODY-A` 的 12.3 mm 孔径、435 Hz 目标及允许 ±4 Hz 偏差。
2. 09:15 配 `GUI-STOP-A` 启试奏；不合孔径的塞件拒绝开工。
3. 09:30 从 1 至 7 mm 做七个不同深度的扫试，为各片段挂音频编号。
4. 09:45 拟合三个频峰的共同基本频率，找最接近目标的塞深。
5. 10:00 按拟合深度复试一次偏高音，交割前单凭建议被拒。
6. 10:15 重新连续试奏三次，每次都核对试音段、塞深、基频及谐波一致性。
7. 10:30 另一位验收员锁定物理配套号，领用人员可查已封的三个试奏。
8. 11:00 再试图借用已配塞件给另一件器身，系统拒绝。

应用用测量峰值除谐波阶数转换到基础频率，与深度平方和二三阶校正共同拟合 Huber 回归。保留训练摘要、离群峰数和系数，用实测深度区间搜索建议。探针 `probe` 和验收 `check` 定义于 `tones.py` 与调音迁移。交割要求最后三条为不同片段，塞深与建议各差不超过 0.20 mm，三峰归一化跨度不超过 6 Hz，三次基频跨度最多 4 Hz，每次基频在器身目标容差内。配套唯一性由串行物理库存锁和数据库唯一约束执行。

## 窑场批次开裂召回

窑场报告某批陶土塞件可能开裂时，给该批开告警（`POST /stopper-batches/{batch}/alerts`），规则落在 `domain/recalls.py` 与迁移 `050_batch_recall.sql`：

```bash
curl -fsS -X POST http://localhost:18617/stopper-batches/KILN-K1/alerts \
  -H "Authorization: Bearer $ADMIN" -H 'Content-Type: application/json' \
  -d '{"alert_ref":"ALERT-K1","reason":"烧成后塞件可能开裂"}'
curl -fsS http://localhost:18617/alerts/ALERT-K1 -H "Authorization: Bearer $VIEWER"
```

1. 给该批号开告警后，`GET /alerts/{alert}` 列出**同批全部已交割套件**，原三次复试合格的套件同样在内；每套带原配套单内容。未记批次的老塞件在 `legacy_undetermined` 单列，工坊用 `POST /alerts/{alert}/legacy-policy` 决定 `include`/`exclude` 前既不算进召回也不跳过后补入，`include` 后这些老套件与老台一并计入。
2. 告警解除（`POST /alerts/{alert}/clear`）前，该批不再开新台（`POST /sessions` 拒绝），已开的台在 `GET /alerts/{alert}/sessions` 中列为停台；停台与新台同样只能记新复试、不能扫探针、拟合或交割。
3. 清了挂起要在告警之后、按原器身和原塞深重新连做三次复试；告警前的旧片段不作数。原塞深取告警前最后一次复试深度，没有则取最近一条拟合建议。`GET /sessions/{code}/recall` 说明原塞深、已有复试与能否清挂起，`POST /sessions/{code}/recall/clear` 通过三项复试核对后解除该台挂起。告警解除后重开告警，旧清挂起不算数，需重新复试。
4. 退回按套号登记 `POST /sets/{set_no}/return`：重试同一内容返回原退回记录且不重复建单，改动内容原地覆盖、旧内容不可恢复；原交割单与三次复试在 `GET /sets/{set_no}` 照旧可查。`GET /sets/{set_no}/return` 按套号返回退回记录与该批去向。

## 目录结构

```text
├── backend/                 FastAPI 应用、业务处理和后台任务
│   ├── main.py              应用入口，注册 API 路由并在启动时执行数据库迁移
│   ├── Dockerfile           构建 API 和 worker 共用的 Python 镜像
│   ├── requirements.txt     Python 依赖清单
│   ├── core/                运行配置、权限、数据库、审计与任务队列
│   │   ├── config.py        读取数据库、Redis 和应用运行配置
│   │   ├── auth_routes.py   登录和身份查询接口
│   │   ├── jobs.py          后台任务入队与状态查询
│   │   └── queue_worker.py  从 PostgreSQL 取任务，执行后记录结果并更新 Redis 心跳
│   ├── domain/              陶土乐器和塞件、试奏测量、配频拟合及套件交接
│   │   ├── routes.py        业务 API 的路由入口
│   │   ├── tones.py         登记试奏频谱测量
│   │   ├── harmonic_fit.py  按谐波观测拟合塞件深度建议
│   │   ├── fit_records.py   保存配频模型计算结果
│   │   ├── handoffs.py      核对验证证据并登记成套交接
│   │   ├── recalls.py       批次开裂召回、退回登记、停台与清挂起
│   │   ├── recall_routes.py 批次告警、退回与停台路由
│   │   ├── tasks.py         为 worker 注册本项目的异步任务
│   │   └── seed.py          准备业务演示数据
│   ├── migrations/          按编号执行的 PostgreSQL 迁移，覆盖器身塞件、试奏台架、配频模型、成套记录和批次召回
│   │   ├── 001_core.sql     创建账号、审计事件和任务队列表
│   │   └── 050_batch_recall.sql 批次、告警、退回与停台清挂起
│   └── scripts/             演示环境初始化命令
│       └── seed_demo.py     初始化演示账号并导入业务样例
├── gateway/                 Nginx 网关配置
│   └── default.conf         转发 HTTP 请求到 API，并限制登录频率
├── .env.example             本地启动所需的环境变量示例
└── docker-compose.yml       编排网关、API、worker、PostgreSQL 与 Redis
```
