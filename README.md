# 合同审查台

本地NLP模型根据合同条款段落判断风险级别与缺失条款，展示判断依据并将模糊条款交给人工复核。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 合同登记 | `contract` | 合同 | 合同编号、合同名称、签约主体 |
| 条款抽取 | `clause` | 条款 | 条款编号、条款内容、条款分类 |
| 风险模型 | `risk_model` | 风险模型 | 模型版本、训练样本、准确率值 |
| 风险评估 | `risk_result` | 风险评估 | 评估编号、条款编号、风险等级 |
| 人工复核 | `review` | 人工复核 | 复核编号、原评估结果、复核意见 |
| 条款模板 | `template` | 条款模板 | 模板名称、条款分类、标准表述 |
| 缺失条款 | `gap` | 缺失条款 | 合同编号、缺失类型、影响程度 |
| 签约主体 | `party` | 签约主体 | 主体名称、信用等级、历史纠纷 |
| 期限管理 | `deadline` | 期限 | 期限编号、起算日期、截止日期 |
| 修订记录 | `amendment` | 修订记录 | 修订编号、修订内容、修订原因 |
| 关键词库 | `keyword` | 关键词 | 关键词、风险权重、匹配模式 |
| 训练样本 | `train_data` | 训练样本 | 样本编号、条款原文、标注结果 |
| 版本比对 | `compare` | 版本比对 | 比对编号、源版本号、目标版本 |
| 法规库 | `statute` | 法规 | 法规编号、法规名称、发布单位 |
| 纠错反馈 | `feedback` | 纠错 | 纠错编号、原预测项、正确结果 |
| 义务矩阵 | `obligation` | 义务矩阵 | 义务编号、责任主体、义务内容 |
| 违约金条款 | `penalty` | 违约金 | 条款编号、触发条件、计算方式 |
| 历史合同 | `history` | 历史合同 | 合同编号、合同摘要、履行状态 |
| 批量审核 | `batch` | 批量审核 | 批次编号、合同数量、审核进度 |
| 审核报告 | `report` | 审核报告 | 报告编号、合同编号、风险汇总 |

## 关键词命中裁定（分句语境规则）

旧的关键词识别是“子串见到就计分”，无法区分「免除赔偿」与「仍须赔偿」。
现已在 `backend/app/domain/hit_rules.py` 实现分句语境命中裁定，并由
`app/services/risk_ruling.py` 编排词库版本、候选、签字冲突与回执：

- **先切分句**：按 `，。；、` 与转折连词（但/但是/然而/却…）切分，每处命中带
  全局偏移、所在分句原文与边界词；免责效力只覆盖所在分句，不跨越下一个约定。
- **逐处裁定**：命中处于免责辖制（免/免除/豁免/免责/不承担/无需…）范围内判
  `排除`、不计分；处于明确承担辖制（仍须/应当/必须/承担/负责/予以…）范围内判
  `有效`、参与计分；裸命中按词库适用范围策略处理。每处裁定都带原文片段、
  裁定理由与实际依据（规则编号 + 词库裁定版本 + 规则快照）。
- **词库裁定版本**：关键词库「适用范围」每次调整都发布不可变版本
  （`KWV-0001`、`KWV-0002`…，快照存于 sqlite 表 `keyword_ruling_versions`）。
  策略含 `分句语境裁定`（新默认）、`全条款子串命中`（旧规则）、`仅明确承担`。
- **登记即分类**：`POST /api/clause`（现有登记入口）提交条款原文后自动完成
  裁定、把证据挂到条款记录并生成一条「待确认」风险评估候选。
  题面原句 `一般情况免赔偿但故意违约仍须赔偿` 的裁定为：前一个「赔偿」
  （`免赔偿`）排除，后一个（`仍须赔偿`）有效；把免责移到后一分句
  `一般情况仍须赔偿但故意违约免赔偿` 后两处有效性互换。
- **签字冲突与重算**：`POST /api/risk_result/{id}/actions`
  `{"action":"评估确认"}`（或 `POST /api/risk_result/{id}/sign`）签字时核对
  候选钉住的词库版本与当前版本；不一致返回 `ok:false`、`data.code=
  RULING_VERSION_CHANGED`，并附一套按当前版本计算的可核对证据与
  `recompute` / `return_to_clause` 两个处理选项，冲突评估保持待签，
  绝不混用新旧计分。`POST /api/risk_result/{id}/recompute` 按当前版本重算
  待签候选；`POST /api/risk_result/recompute-pending` 批量重算。
- **旧签字可追溯**：签字成功生成冻结回执（sqlite 表 `sign_receipts` 与
  风险记录 `签字记录`），含原文、两处（全部）判据、当时等级与词库版本；
  `GET /api/risk_result/{id}/signature` 随时打开，词库后续调整不影响旧回执；
  已签字评估不可重算覆盖（`SIGNED_FROZEN`）。

相关接口：

| 方法与路径 | 作用 |
| --- | --- |
| `POST /api/risk-rulings/analyze` | 对任意原文做分句命中裁定（body：`text`/`条款内容`，可带 `ruling_version_id`） |
| `POST /api/clause/classify` | 同上的分类别名入口 |
| `GET /api/keyword-rulings` / `GET /api/keyword-rulings/{version_id}` | 词库裁定版本列表 / 某版规则快照 |
| `POST /api/keyword-rulings/scope` | 调整适用范围并发布新版本（`changes` 按关键词/规则编号） |
| `POST /api/keyword/{id}/scope`、`PUT/PATCH /api/keyword/{id}` | 单关键词范围调整；通用更新含「适用范围」时自动发布新版本 |
| `GET /api/risk_result/{id}/evidence` | 候选、版本一致性与当前可核对证据 |
| `POST /api/risk_result/{id}/recompute` | 按当前词库重算待签候选 |
| `POST /api/risk_result/{id}/sign` | 版本核对后签字，返回签字回执 |
| `GET /api/risk_result/{id}/signature` | 打开历史签字回执（原判据 + 当时等级） |

验收场景测试：`backend/tests/test_hit_ruling_scenario.py`（服务 + HTTP
TestClient 全链路）。前端风险评估行新增「命中裁定 / 签字记录」弹窗与冲突
证据展示，关键词库行新增「调整适用范围」弹窗（`frontend/src/components/RulingTable.vue`）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
