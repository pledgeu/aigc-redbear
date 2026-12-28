# 现有查询的两个可选索引

以 `f9738954` 独立版 Django 表为准。只在隔离 PostgreSQL 验证过，均未安装到现有站点。候选项彼此独立，均不依赖 `hs_mm`。本目录不会被站点初始化流程调用。不要在主站共享库运行这些脚本。

## 选择依据

| 目标 | 代码与访问模式 | 候选索引及成本 |
| --- | --- | --- |
| `history` | [生成历史](../../../applications/hidata_backend/hidata_common_backend/src/service/open_generation_reads.py#L236) 以应用和单个公开模型筛选，关联任务核对所有者，按创建时间、UUID 倒序取 20 条。原 `ix_open_gen_app_created` 在本次样本还需要滤掉 4,138 条其他模型记录。 | `ix_hsmm_generation_model_history` 在 `open_generations(application_id, public_model, created_at DESC, id DESC)` 上提供筛选和稳定排序。每个已受理请求都需维护一个额外索引。保留旧索引供无模型筛选的请求使用。 |
| `webhook` | [事件扫描](../../../applications/hidata_backend/hidata_common_backend/src/service/open_webhook_service.py#L258) 先找状态为 `awaiting` 且任务已结束的事件，按创建时间取前 100 条。原 `ix_open_hook_due` 和 `ix_open_hook_lease` 仍用于后续重试、租约到期。 | `ix_hsmm_hook_awaiting` 在 `open_webhook_deliveries(created_at) INCLUDE (id, generation_id) WHERE status='awaiting'` 上按序提供候选事件。进入及离开等待状态都增加维护代价，仍需关联任务判断终态。 |

另测过 [pending 任务重新投递](../../../applications/hidata_backend/hidata_common_backend/src/mapper/generation_mapper.py#L330) 的 `COALESCE(last_dispatch_at, submitted_at), id` 部分索引。带人工核账、轮询时间 JSON 条件时，优化器仍选位图扫描后排序。独立试验中 PG16 的一次前后中位值为 2.464 和 2.533 ms，收益不稳定，交付中剔除了该索引。优先评估独立的可调度时间列和租约状态，再决定是否增加索引。

## 一条命令演练

在 `hispeed/` 下以普通用户运行。需要 Python 3.9+ 与完整 PostgreSQL 16 或 17 工具目录。macOS 示例使用 Homebrew 的 16 版，其他环境把参数换成对应 `pg_config --bindir` 目录。

```sh
python3 database/multimodal/optimization/benchmark.py --bindir /opt/homebrew/opt/postgresql@16/bin --plans
```

[benchmark.py](benchmark.py) 不接收连接串。它创建独占的临时目录和新集群，仅监听私有 Unix socket，以白名单子进程环境运行，不读取项目配置。按顺序执行 [空库基线](../00_baseline.sql)、[合成数据](./_fixture.sql)、两组查询前测、逐项并发建索引、后测、回退和误操作检查，最后关闭并清理该集群。不要单独向任何业务库加载基线或样本。去掉 `--plans` 可省略执行计划 JSON。

每组 SQL 模拟对应 ORM 的主要查询。单应用、200 个模型、10 万任务、10 万应用请求、10 万回调，其中 2 万条等待事件中有 1 万条关联已结束任务。加载后执行 `VACUUM (ANALYZE)`。每个阶段先取结果预热一次，再执行 3 次 `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`。下表列出 2026-12-16 本机某次实验的执行时间中位值和该次根节点共享块访问量（hit + read，可重复计数）。

| PostgreSQL | 目标 | 之前 ms | 之后 ms | 共享块访问前 → 后 | 额外索引字节 |
| --- | --- | ---: | ---: | ---: | ---: |
| 16.15 | history | 0.398 | 0.135 | 247 → 123 | 7,708,672 |
| 16.15 | webhook | 2.891 | 0.291 | 1,012 → 703 | 1,187,840 |
| 17.11 | history | 0.386 | 0.117 | 247 → 123 | 7,708,672 |
| 17.11 | webhook | 2.745 | 0.288 | 1,012 → 703 | 1,187,840 |

两版均验证历史页从旧索引加增量排序切到新索引，回调从位图扫描加排序切到新索引的 Index Only Scan，前后结果及顺序完全一致。分别验证重复安装、重复回退、错误库名、错误批次、版本不符、同名异构、同名无标记和异名同定义的处理。测试没有接入私有数据、业务进程、上游模型或真实 Webhook。

这些结果取决于数据分布及缓存。样本中的回调时间唯一，线上时间并列的顺序由现有查询决定。热写表可见性、等待队列头部长期未完成的任务、通用参数化执行计划、模型别名列表、深分页和额外计数查询都会影响收益。实验没有测线上 P95、并发吞吐、WAL 放大或复制延迟。应在真实分布的脱敏副本核对计划及写入成本，仅选择有收益的目标。

## 本次新增的 Django 接入与对照

[django_indexes.py](django_indexes.py) 的 `index_definitions()` 返回两组 Django 模型和 PostgreSQL BTreeIndex 对象。仅供显式的新库初始化步骤在两个原表创建完毕后调用 `schema_editor.add_index(model, index)`。导入不会修改模型声明或执行建表。仅使用这一新库路径创建的索引没有安装批次标记，后面的并发回退脚本会拒绝将其删除。已有库仍按下节逐项并发操作，不能在已有大表上直接执行新库建索引逻辑。

在完整 `hispeed/` 源码根目录用项目 Python 3.12 与 Django 环境运行。省略 `--orm` 仍可用上面的无依赖脚本。增加 `--plans` 可查看三次采样中耗时居中的计划。

```sh
.venv/bin/python database/multimodal/optimization/benchmark.py --bindir /opt/homebrew/opt/postgresql@16/bin --orm
.venv/bin/python database/multimodal/optimization/benchmark.py --bindir /opt/homebrew/opt/postgresql@17/bin --orm
```

[django_probe.py](django_probe.py) 在实验空表上用 Django 创建索引，取得目录定义后回滚。再在 10 万行夹具上分别安装两个并发索引，核对两种路径的实际定义完全一致。调用原 `history()` 读取指定模型第一页和总数，调用原 `sweep()` 选择 100 条事件，在写入和发送前拦截。只读事务内捕获 Django 发出的分页及候选事件两条 SQL，用原参数执行 `EXPLAIN (ANALYZE, BUFFERS)`，同时检查实际命中的索引。重复验证无索引、双索引、仅回调索引和仅历史索引四种状态，所有页面结果和事件 ID 顺序一致。两个索引各有批次，回退任意一条后，另一条仍被选用。

2026-12-16 本机 ORM SQL 三次热缓存中位数如下。下表的耗时不包括 Python、历史总数查询、网络、通知生成或投递。

| PostgreSQL | 模型历史 ms | 待回调扫描 ms | 历史共享块访问 | 回调共享块访问 |
| --- | --- | --- | --- | --- |
| 16.15 | 0.258 → 0.032 | 2.256 → 0.108 | 238 → 123 | 1,012 → 703 |
| 17.11 | 0.237 → 0.030 | 2.307 → 0.118 | 238 → 123 | 1,012 → 703 |

另用 `LIKE INCLUDING INDEXES` 在同一实验库复制列和当时所有索引，从合成数据中固定取 5,000 行。每轮清空副本，再记录 `EXPLAIN (ANALYZE, WAL, BUFFERS)` 的 WAL 字节数。每项取三次中位数，整个测量事务最后回滚。PG16 与 PG17 在本次实验的字节数相同。

| 写入操作 | 原索引 WAL 字节 | 增加对应索引后 | 增幅 |
| --- | ---: | ---: | ---: |
| 插入 5,000 个受理链接 | 3,600,992 | 4,401,196 | 22.2% |
| 插入 5,000 个 awaiting 事件 | 2,658,980 | 3,300,624 | 24.1% |
| 5,000 个事件从 awaiting 改为 pending | 3,003,236 | 3,003,236 | 0% |

在这批数据中，每条受理链接新增约 160 字节 WAL，每条新等待事件新增约 128 字节。实际成本取决于页面分裂、数据分布、检查点、通知使用率和清理速度。副本不含原外键、触发器和其他业务并发。状态变更时本轮持平，后续清理旧索引项仍会消耗资源。不能把这个比例套用到整个站点的日志或复制带宽上。

## 安装与回退边界

以下是未来获准变更时的操作示例。本次设计只通过上述隔离命令验证。脚本需要直连目标库的全新 psql 会话和表所有者权限，禁止 `-1` 或外层事务。预先确认独立站的主机、端口、库名、备份、长事务、磁盘及复制余量，确保同名对象没有其他 DDL 并行操作。为每次实际安装生成新的 UUID，把连接目标、UUID、目标名及 psql 输出记录到变更单。连接通过已有的本机安全认证配置提供。

```sh
# 在 hispeed/ 下，先指定经核对的 PGHOST、PGPORT、PGUSER、PGDATABASE。
: "${PGHOST:?}" "${PGPORT:?}" "${PGUSER:?}" "${PGDATABASE:?}"
target=history    # 或 webhook，一次只处理一个目标
run_id="$(python3 -c 'import uuid; print(uuid.uuid4())')"
psql -X -v ON_ERROR_STOP=1 -d "$PGDATABASE" -v hsmm_database="$PGDATABASE" \
  -v hsmm_target="$target" -v hsmm_run="$run_id" -f database/multimodal/optimization/apply.sql
```

[防误操作检查](./_guard.sql) 核对库名、独立 v1 标记、三张表的布局，取得本组脚本共用的会话级 advisory lock，限制单语句 30 分钟、等锁 5 秒。[安装脚本](./apply.sql) 跳过定义完全相同的有效索引，保留其原标记。发现同名异构、失效或已改作其他用途的索引时停止。只有本轮 `CREATE INDEX CONCURRENTLY` 成功并核对定义后才写入包含数据库、批次、名称和 OID 的注释。

如发现写入延迟、WAL 或磁盘开销超过预算，用变更单中**原值**恢复 `target` 和 `run_id`，确认相同的主机、端口、数据库与所有者，另开会话运行 [回退脚本](./rollback.sql)。

```sh
psql -X -v ON_ERROR_STOP=1 -d "${PGDATABASE:?}" -v hsmm_database="$PGDATABASE" \
  -v hsmm_target="${target:?}" -v hsmm_run="${run_id:?}" -f database/multimodal/optimization/rollback.sql
```

回退只对有效、定义完全匹配且批次与 OID 标记均匹配的索引执行 `DROP INDEX CONCURRENTLY`。对象缺失则跳过，异名等价对象始终保留。并发建索引、标记及并发删除分属独立语句，会话锁只能协调遵循该锁的脚本。超时、中断、恢复副本改变 OID 或其他 DDL 介入时，可能留下无标记或 INVALID 索引。此时停止自动操作，结合变更前目录快照、`pg_stat_progress_create_index`、`pg_index`、`pg_get_indexdef` 和注释核对对象来源，再单独评审处置。切勿按名称批量删除或补写标记绕过校验。
