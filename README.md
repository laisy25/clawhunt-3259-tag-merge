# 会员空间平台 · 标签合并服务（S2-TAX-004）

字典与标签中心的「标签合并」工单：`POST /api/taxonomy/tags/{id}/merge {into_id}`。
合并后源标签转为 `merged` 并记录 `merged_into_id`，源标签名称并入目标的别名，
所有业务对象（会员企业、供需条目、能力卡、活动）对源标签的引用在**同一个事务**内迁到目标标签并去重，
提交后发出 `taxonomy.tag_merged` 事件；跨字典合并一律 400。

技术栈与平台约定一致：Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16（本地实测 16.9）。
测试跑在真实 PostgreSQL 上（不 mock 数据库、不 `create_all` 绕过迁移），共 62 条用例。

## 一、实现要点

| 要求 | 落点 |
| --- | --- |
| 源标签状态改 `merged`、记录 `merged_into_id` | `app/services/tag_merge.py::merge_tag`；`taxonomy_tag.status/merged_into_id/merged_at/merged_by`，DB 侧 `ck_tag_merged_needs_target` 兜底 |
| 源标签名称加入目标标签别名 | `_merge_aliases()`：目标原别名 + 源 name + 源别名，保序去重，等于目标名的跳过；GIN 索引 `ix_tag_aliases` |
| 所有引用在同一事务内迁移、去重 | `_migrate_reference_table()` 两段式：先软删「对象已指向目标」的重复引用，再整批改 `tag_id`；由 `app/references.py` 注册表逐表驱动 |
| 引用表通过注册表登记 | `ReferenceRegistry` + `ReferenceTable`（四类对象各一张 `<object>_tag` 表），`REGISTRY.validate()` 上线前核对表/外键/部分唯一索引 |
| 发布 `taxonomy.tag_merged` | `app/events.py` 事务性发件箱：事件行与业务写入同事务，提交后 `dispatch`；`relay_pending` 用 `FOR UPDATE SKIP LOCKED` 补发 |
| 合并只能在同一字典内 | `merge_tag` 校验 `dictionary_id`，否则 400 `cross_dictionary_merge` |
| 中途失败整体回滚 | 服务内 `try/except: rollback; raise`；测试在四张引用表上分别装真实 PG 触发器制造失败 |
| 合并后不再冒出指向源标签的新引用 | `assign_tags()` 对 merged 标签默认 409 `tag_merged`（回 `merged_into_id`），显式 `follow_merge=True` 才重定向；打标签与合并都先锁标签行 |

## 二、目录结构

```
app/
  config.py           环境变量配置（DSN、默认租户、合并链上限、别名长度…）
  db.py               引擎与会话工厂（pool_pre_ping、UTC）
  models.py           字典、标签、四类业务对象、四张引用表、合并流水、事件发件箱
  references.py       引用表注册表 + 结构自检
  events.py           事务性发件箱、进程内事件总线、补发
  seed.py             臆造数据工厂
  services/
    tags.py           标签查询、引用统计、别名解析、对象打标签
    tag_merge.py      合并事务（本单核心）
  api/
    deps.py           租户/站点/操作人（请求头）
    routes.py         合并、标签详情、别名解析、引用统计、健康检查
  main.py             应用装配
migrations/versions/3259a1_tag_merge.py   Alembic 迁移（12 张表、部分唯一索引、检查约束）
tests/                62 条用例（真库 + 真迁移）
scripts/
  http_demo.py        真实 HTTP 往返记录 → evidence/http-transcript.txt
  collect_evidence.py pytest 全量输出、PG 版本、真实 DDL
docs/design.md        事务时序、锁顺序、去重规则、错误码
evidence/             tests.txt / http-transcript.txt / pg-version.txt / pg-ddl.sql
```

## 三、运行与测试

```bash
# 1) 安装依赖
pip install -r requirements-dev.txt

# 2) 准备一个 PostgreSQL 16 实例，并指向它
export TAXONOMY_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/taxonomy
python -m alembic upgrade head

# 3) 起服务
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 4) 跑测试（连接 127.0.0.1:55831 上的 PostgreSQL 16.9，会话级建库 + alembic upgrade head）
export TAXONOMY_TEST_PG_PORT=55831
python -m pytest                       # 62 passed

# 5) 重新生成证据
python scripts/http_demo.py
python scripts/collect_evidence.py
```

测试库由 `tests/conftest.py` 自动 `DROP/CREATE`（默认 `taxonomy3259_test`），
迁移用例单独用 `taxonomy3259_mig`；用例前 `TRUNCATE` 全部业务表，互不污染。

## 四、接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/taxonomy/tags/{tag_id}/merge` | 请求体 `{"into_id": "<tag uuid>"}`；200 返回迁移/去重计数、别名增量、事件 id |
| GET | `/api/taxonomy/tags/{tag_id}` | 标签详情：状态、`merged_into_id`、合并链、按对象类型的引用统计 |
| GET | `/api/taxonomy/tags/{tag_id}/references` | 各引用表有效引用数 |
| GET | `/api/taxonomy/tags/resolve?dictionary_id=&name=` | 按名称或别名解析（合并后旧名仍能命中目标） |
| GET | `/api/taxonomy/tags?dictionary_id=&include_merged=&keyword=` | 字典下标签列表，中文关键字走 ILIKE + 转义 |
| GET | `/api/taxonomy/healthz` | 健康检查 + 注册表现状 |

请求头：`X-Org-Id`、`X-Site-Id`、`X-Actor`（缺省用环境变量里的默认值）。

错误码：`cross_dictionary_merge`(400)、`merge_into_self`(400)、`merge_into_descendant`(400)、
`tag_not_found`(404)、`source_already_merged`(409)、`target_deprecated`(409)、`merged_chain_*`(409)。

## 五、对接点（依赖工单尚未合并时先用接口桩）

- 会员企业对象：本仓库 `member_enterprise` 表是 S2-CRM 核心对象的**接口桩**，
  只保留 `id/name/industry` 与平台统一的 `org_id/site_id/审计列`；CRM 工单合入后，
  把 `member_enterprise_tag.enterprise_id` 的外键指到 CRM 企业表、并在注册表里换 `model` 即可，
  合并服务与测试不用改。
- 业务对象删除：引用表外键是 `ON DELETE CASCADE`，CRM 侧删企业时引用自动清掉；
  合并侧只做软删，不动业务对象本身。
- 事件消费：`taxonomy.tag_merged` 由发件箱投递，下游（搜索索引、商机推荐）按 `event.id` 幂等消费。

## 六、数据与保密

仓库内所有企业名、标签名、活动名都是**臆造的测试数据**，不含任何真实个人信息或企业信息，
也不出现客户名称。配置与密钥只从环境变量读取，代码里没有 DSN、没有第三方境外 SDK。

## 七、证据

- `evidence/tests.txt`：`python -m pytest` 全量输出，末行 `62 passed`；
- `evidence/http-transcript.txt`：uvicorn 真实端口 + 真实 PostgreSQL 的 11 次 HTTP 往返
  （合并、幂等回放、别名解析、跨字典 400、中文检索）；
- `evidence/pg-version.txt`：PostgreSQL 16.9 / UTF8 / collate C（因此中文检索用 ILIKE + 转义，不用 pg_trgm）；
- `evidence/pg-ddl.sql`：`pg_dump --schema-only` 的真实表结构，含 4 张引用表的部分唯一索引。
