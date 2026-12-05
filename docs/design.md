# 标签合并：事务时序、锁顺序与去重规则

## 1. 一次合并的时序

```
BEGIN
  ├─ SELECT ... FROM taxonomy_tag WHERE id IN (source, target) ORDER BY id FOR UPDATE   -- 固定顺序加锁
  ├─ 校验：同租户、同字典、非自身、目标不是自己的子孙、目标非 deprecated
  ├─ 目标已 merged？→ 顺链解析到最终标签（最多 max_merge_chain 跳，带环检测）
  ├─ 源已 merged？→ 同一目标：幂等回放；不同目标：409 source_already_merged
  ├─ for spec in REGISTRY.specs():                          -- 注册表顺序 = 迁移顺序
  │    UPDATE <table> src SET deleted_at=now
  │      WHERE src.tag_id=source AND src.deleted_at IS NULL
  │        AND EXISTS (目标已有同一对象引用的行)             -- ① 去重（软删）
  │    UPDATE <table> SET tag_id=target WHERE tag_id=source AND deleted_at IS NULL  -- ② 迁移
  ├─ 别名并入：target.aliases += [source.name, *source.aliases]（去重、跳过等于目标名的）
  ├─ 子标签改挂：UPDATE taxonomy_tag SET parent_id=target WHERE parent_id=source
  ├─ 源标签：status='merged', merged_into_id=target, merged_at, merged_by
  ├─ INSERT taxonomy_tag_merge（一源一条，幂等回放的依据）
  └─ INSERT domain_event(name='taxonomy.tag_merged', payload=...)
COMMIT
  └─ outbox.dispatch(bus)：投递订阅方并回写 published_at/attempts
```

任何一步失败 → `rollback`：源标签仍 `active`、引用仍在源标签上、目标别名不变、
合并流水与事件都不落库。

## 2. 为什么是「先去重、再迁移」而不是一条 UPDATE

每条引用表都有部分唯一索引：

```sql
CREATE UNIQUE INDEX uq_<obj>_tag_live
    ON <obj>_tag (org_id, <obj>_id, tag_id) WHERE deleted_at IS NULL;
```

如果直接把 `tag_id` 从源改成目标，而同一对象已经挂着目标标签，就会撞这个唯一索引
（整事务失败）。所以先软删「源引用中、对象已有目标引用」的那些行（它们的信息在合并后
是冗余的，但保留 `deleted_at` 便于审计「去重了多少条」），再把剩下的整批改指向。
两段都是集合级 SQL，不存在按行循环的性能问题；计数直接取 `rowcount`。

去重行不物理删除：`taxonomy_tag_merge.deduped` 里按对象类型记了数量，
需要追溯时可以按 `(org_id, tag_id, deleted_at)` 定位到具体对象。

## 3. 锁顺序与并发

- 只锁**标签行**，两个 id 一起 `IN (...) ORDER BY id FOR UPDATE`。固定顺序是避免
  两个方向相反的合互相等待的前提（`test_opposite_direction_merge_does_not_deadlock`）。
- `assign_tags()`（对象打标签）也先对标签行加 `FOR UPDATE`，所以「合并迁移引用」与
  「给对象打源标签」天然串行。
- 光靠串行还不够：合并提交之后，老客户端仍可能拿旧 id 打标。`assign_tags()` 因此对
  `status='merged'` 的标签**默认拒绝**（409 `tag_merged`，带上 `merged_into_id` 让调用方改指目标），
  只有显式 `follow_merge=True` 才自动纠正到最终目标标签——保证「合并后不会再产生指向源标签的新引用」
  是入口层面的硬规则，而不只是迁移当下的时序巧合
  （`test_assign_to_merged_tag_is_rejected_without_writing`、`test_assign_after_merge_redirects_old_tag_to_target`）。
- 同一源标签的两个并发合并：后到的那个在锁释放后重读，看到 `status='merged'`，
  同一目标走幂等回放、不同目标返回 409；不会产生第二份迁移或第二个事件
  （`test_concurrent_merges_of_same_source_serialize`）。
- 事件投递的补发路径用 `FOR UPDATE SKIP LOCKED`，多实例可并行补发而不会重复抢占。

## 4. 别名保留

合并时把源标签的 `name` 与它已有的 `aliases` 并入目标的 `aliases`：

- 保序（目标原别名在前，源 name 次之，源别名最后），去重；
- 与目标 `name` 相同的候选跳过（避免「清洁能源」既当名字又当别名）；
- `resolve` 只匹配 `status != 'merged'` 的标签，所以旧名命中目标**只能**靠别名，
  这正是「别名保留」的验收点；`merged` 的源标签只作为指针（墓碑）保留，
  `GET /api/taxonomy/tags/{id}` 会顺 `merged_into_id` 给出最终标签。

## 5. 注册表

```python
ReferenceTable(object_type="member_enterprise", label="会员企业", model=MemberEnterpriseTag)
```

`model` 必须提供 `__tablename__` 与 `object_fk`。注册时校验标识符（防 SQL 拼接注入），
`REGISTRY.validate(session)` 在启动/CI 时核对：表存在、有 `tag_id` 与外键列、
有 `(org_id, 对象外键, tag_id) WHERE deleted_at IS NULL` 的部分唯一索引。
新增对象类型只需建表 + 注册一行，合并服务、引用统计、别名解析都不用改。

## 6. 事件语义

- 事件与业务写入**同一个事务**：没有「业务成功、事件丢了」的窗口；
- 提交成功才投递；投递失败不影响已提交的合并，事件留在 `domain_event`（`published_at IS NULL`），
  由 `relay_pending` 至少一次补发，消费方按 `event.id` 去重；
- 幂等回放**不**再发事件（`test_merge_is_idempotent_on_replay`）。

## 7. 错误码

| code | HTTP | 场景 |
| --- | --- | --- |
| `cross_dictionary_merge` | 400 | 源与目标不在同一字典（验收 3） |
| `merge_into_self` | 400 | `into_id == 源 id`，或重定向后落回自己 |
| `merge_into_descendant` | 400 | 目标是源标签子树内的标签（递归 CTE 判定） |
| `tag_not_found` | 404 | 标签不存在 / 不属于当前租户 / 已软删 |
| `source_already_merged` | 409 | 源已合并到别的目标 |
| `target_deprecated` | 409 | 目标已废弃 |
| `merged_chain_cycle` / `merged_chain_too_long` / `merged_target_missing` | 409 | 历史合并链异常，需人工修复 |
| `invalid_name` | 422 | 别名解析传空 |

## 8. 已知边界

- 单个合并的引用量按「万级」设计：两段 UPDATE 都是集合操作，不开事务内游标循环；
  十万级以上建议先做分批离线迁移并只保留在线去重（本单不涉及）。
- 标签层级只有一层 `parent_id` 自引用，子树判定用递归 CTE；层级过深（>1000）时
  CTE 会变慢，属字典中心整体的层级设计问题。
- 合并后源标签的 `aliases` 原样保留（不清理），便于回放时还原；如需要腾空间可离线清理。
