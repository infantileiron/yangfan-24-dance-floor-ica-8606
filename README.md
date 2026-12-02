# 踏汐舞台·压力舞板信号拆分

把联体排练舞板的混合压力读数拆成左右区域脚步信号，给音响组生成触发对照表。

踏汐舞台互动装置组，7 人维护 4 套巡演压力舞板。排练时四个公共拉桥传感头同时感知左右舞板。技术员人工逐拍对照参考压力垫，把候选触发分别填入左右区。

- 空间串扰让独踩被登记为双区触发。
- 逐场换线后传感头权重变化，旧固定组合失准。
- 只有顺序触发清单的结果才可导入音响控制流程。

**上游** 四路去零的压力传感头读数，以及标定和留出阶段两块独立压力垫的参考值。

**下游** 音响编程员取得左右区强度、双触发候选、静默拍号与每个通道的 cue 清单。

## 业务接口

| 模块 | 接口 |
|---|---|
| 舞板读数版本 | `GET /api/datasets` 查询，`POST /api/datasets` 按内容哈希登记 CSV |
| 压力解混运行 | `POST /api/runs` 提交异步计算，`GET /api/runs/{id}` 读取状态、结果和指标 |
| 左右区触发结果 | `GET /api/domain/sound-cues/{run_id}` 提供下游结构化数据，`GET /api/runs/{id}/csv` 导出明细 |
| 音响 cue 通道表 | `POST /api/runs/{id}/review` 复核签发，`GET /api/runs/{id}/handoff.csv` 导出已签发项目 |
| 盲测数据版本 | `POST /api/evaluations/uploads` 按内容哈希登记分段 CSV，`GET /api/evaluations/uploads/{id}` 查看分段概要 |
| 解混模型盲测 | `POST /api/evaluations` 提交同批对比，`GET /api/evaluations/{id}` 读取进度与揭晓结果，`GET /api/evaluations/models` 列出可评模型 |
| 审计 | `GET /api/audit` 读取导入、计算、签发、退回记录 |

## 模型与输入

**FastICA 两源分离与独立参考对齐**

仅用参考拍拟合两成分 FastICA。用参考压力垫的最大总绝对相关确定成分顺序，再用最小二乘固定符号、幅度与零点。留出拍独立计算每区 MAE。待处理拍的双区强度分别与阈值比较，交接表按左右通道排列。

| CSV 字段 | 含义 | 格式 |
|---|---|---|
| `sample_id` | 样本编号 | text |
| `split` | 阶段 | 参考 / 留出 / 待处理 |
| `bridge_1` | 传感头 1（mV） | -30–30 |
| `bridge_2` | 传感头 2（mV） | -30–30 |
| `bridge_3` | 传感头 3（mV） | -30–30 |
| `bridge_4` | 传感头 4（mV） | -30–30 |
| `left_ref` | 左参考压力 | -10–10 · 可空 |
| `right_ref` | 右参考压力 | -10–10 · 可空 |

运行参数 `trigger_force` 默认 1.6，范围 0.25–6。对比去零后两区的压力强度，达到阈值即列入该通道。

数据不足或输入口径不成立时，任务返回 `failed` 及诊断信息。演示使用固定种子；可用数据版本 SHA-256、运行参数与依赖版本复现。

## 解混模型盲测

在用模型与候选模型是否换版，由同一批盲测采样段裁决。排练压力数据常拆开上传，系统按 `segment_id` 归并多个数据版本；同一采样段的拍子不允许分到训练和盲测两边，同内容拍子自动去重，内容冲突即拒绝。

- 提交批次时即钉死在用与候选两套模型（名称与参数），计算中途不可更改。
- 逐段逐区（左/右）计算平均绝对误差；全部单元不增且至少一处下降才判定换版，否则保留在用模型。
- 整批算完才公布结果；批次进行中接口只返回进度，看不到盲测段的压力垫读数与分段成绩。
- 揭晓过的采样段永久退出选模型池；进行中的批次独占其盲测段，并发盲测不能占用同一采样段。
- 中断后按原批续跑，已算完的段不重算；多次中断或拟合失败的批次标记 `failed` 并释放未揭晓的段。

盲测上传 CSV 在运行数据字段基础上改用分段口径：`segment_id`（采样段）、`sample_id`、`role`（训练 / 盲测）、`bridge_1`–`bridge_4`、`left_ref`、`right_ref`（均必填）。每批至少 40 训练拍，每个盲测段至少 6 拍。已揭晓的段可作为训练拍继续使用，但不能再作盲测段。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19503/healthz
```

API `http://127.0.0.1:19503`，OpenAPI 入口 `/docs`，数据库端口 `18003`（loopback）。
网关、FastAPI、计算 worker、MySQL 8、Redis 均由 Compose 管理。SQLAlchemy 负责持久化，scikit-learn/NumPy 与 SciPy 用于计算。

默认演示账号的邮箱为 `analyst@demo.local`、`reviewer@demo.local` 和 `viewer@demo.local`，统一密码 `Yangfan-demo-2026`。

| 角色 | 权限 |
|---|---|
| 分析员 `analyst` | 导入 CSV、提交计算、读取结果与导出 |
| 复核员 `reviewer` | 检查业务结果、签发或退回复核 |
| 观察员 `viewer` | 读取数据、计算、交接与审计 |

```bash
curl -fsS http://127.0.0.1:19503/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}'
```

携带返回的 `token`，以 `Authorization: Bearer <token>` 访问业务接口。

## 演示班次

种子数据 `踏汐_双区压感复排_2026-11-29.csv` 的文件可从数据版本接口导出。

1. 08:35 读取四路传感头桥式电压与独立压力垫。
2. 08:50 上传 240 参考拍、64 留出拍和 6 待处理 cue。
3. 09:03 提交 1.6 强度门槛的解混。
4. 09:05 对照留出 MAE 和两区对齐相关。
5. 09:10 核对 TX-P01 左区、TX-P02 双区和 TX-P03 静默。
6. 09:20 复核后交给音响员导入左右通道 cue 表。

## 维护

- 在容器内重播 seed，执行 `docker compose exec -T backend python -m scripts.seed_demo`。同内容只登记一次。
- 本地开发可安装 `backend/requirements.txt`，进入 `backend/` 后为 API 与 worker 设置相同的数据库和 Redis 连接，再分别运行 `uvicorn src.main:app` 和 `python -m src.worker`。
- 盲测流程的验收用例在 `backend/tests/`，进入 `backend/` 后运行 `python -m pytest`（使用临时 SQLite 与本地 Redis 配置，不影响命名卷）。
- `backend/src/business` 存放数据生成、核心算法和业务交接，`models/routes/services` 管理存储、认证、任务和复核，`scripts/seed_demo.py` 与 `migrations` 负责初始化。
- `BACKEND_PORT`、`DB_PORT` 控制本机端口，`SEED_DEMO` 控制启动演示数据，`DB_PASSWORD` 和 `JWT_SECRET` 配置连接与签名。部署时使用独立签名密钥及数据库密码，并关闭演示数据。
- `Role`、`Stage`、`Decision` 位于 `src/constants/workflow.py`，用于 JWT、运行响应和复核接口。
- 停止本项目用 `docker compose down`，保留数据库与计算产物命名卷。

本项目采用 MIT 许可，详见 LICENSE。
