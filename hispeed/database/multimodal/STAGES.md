# 两项索引与 P0、P1、P2 分阶段验证

2026-12-16 · [数据库架构](README.md) · [索引与回退](optimization/README.md) · [资金核账](finance/README.md) · [SQL 演练](VERIFICATION.md)

**结果**　两个索引和三个阶段均已在 PostgreSQL 16.15、17.11 的新建临时库通过。已有数据库没有连接或变更。没有把新表装入原站，也没有修改 API、ORM 模型或任务进程。当前请求继续按原路径执行。

## 一、从索引到 P2

[stages.py](stages.py) 每次启动一个新集群，按独立站的 Django 注册表建 45 张表，另建 v1 标记。先验两项索引，再预检 33 张相关原表，之后每阶段先装入依赖再断言。新表计数不含子分区。

|阶段|已验证的交付|独立站接入前的判据|
|---|---|---|
|索引|模型历史复合索引、等待回调部分索引。可分别创建和回退，原索引保留|在脱敏副本逐条复测，比较目标请求延迟、写入延迟、WAL、磁盘余量和复制积压|
|P0，新增 17 张|[目录与鉴权](gateway/catalog.py) 对应 [10_catalog.sql](10_catalog.sql)。能力版本、端口组合、别名、渠道、密钥策略和审计独立可用|先用 `shadow` 对照候选供应商、发布版本、禁用状态与访问授权，配置不完整时停止切换|
|P1，新增 15 张，累计 32 张|[受理与结算](gateway/billing.py)、[计量](gateway/metering.py) 对应 20、21、22、30、31。按应用幂等，原 GT 与原钱包记账，按请求记录多次 HTTP、采购与销售|先回放可核实的历史价格、用量和回执。所有差异可解释，钱包、预留、批次、流水和 Key 预算一致后，才允许每笔新订单选定唯一写入方|
|P2，新增 5 张，累计 37 张|[异步处理](gateway/worker.py)、[媒体授权](gateway/media.py) 对应 [40_async.sql](40_async.sql)。领取、主动取消、查单、回调去重、文件关联和交付|先隔离旧执行路径，再验证真实队列、签名、上传回执和重试。对已受理任务保留原执行器至结束|

### 索引读写代价

[基准脚本](optimization/benchmark.py) 从原站 `history()` 和 `sweep()` 获取实际 ORM 查询。10 万条合成样本上，预热后三次执行的中位数如下。核对了结果集及顺序、执行计划、重复安装、单独回退、异构索引和错误批次。

|目标|PG16 执行时间|PG17 执行时间|两版共享块访问|每 5,000 行插入的 WAL 增量|
|---|---:|---:|---:|---:|
|按应用、模型翻查历史首页|0.258 → 0.032 ms|0.237 → 0.030 ms|238 → 123|800,204 字节，约 22.2%|
|扫描等待回调事件|2.256 → 0.108 ms|2.307 → 0.118 ms|1,012 → 703|641,644 字节，约 24.1%|

分页计数、API 网络往返、回调发送均不计入。WAL 在复制了索引的实验表分别测量，不能外推整站增幅。只对有对应查询压力的站点启用。若收益相近，先试不含回调投递逻辑的历史索引，观察写入后再决定第二条。

## 二、场景与断言

**P0**　[目录用例](tests/catalog_orm.py) 在还没有 `hs_mm.requests` 时验证发布权限、版本不符、别名冲突、下架重放授权、禁用账号、IP 网段及过期 Key。旧范围与新增白名单取交集。混合输入用例要求图片、视频、音频共同输入，支持文本和可选音频输出。仅文本到文本的配置被拒绝。只读对照只执行 SELECT，结果和审计均不含凭据引用。

**P1**　[三笔合成订单](tests/billing_orm.py) 用每积分 0.01 元的测试费率。先按计价步长统计每个维度，用精确数值相加，整单除以积分单价并向上取整一次。实际扣分不超过报价，超出部分平台承担，不透支。汇率采用受理时快照。

|订单|冻结|实扣|释放|计量证据|
|---|---:|---:|---:|---|
|图像生成|13|7|6|按两张预估，交付一张 1024 × 1024 高清图。重复清算不再扣分|
|语音合成|21|11|10|61 秒按两个 60 秒区间计采购价。0.01 美元回执 × 7 × 1.5 为 0.105 元。缺回执或传入变更后的汇率 8 会回滚|
|视频生成|10|10|0|720p 输出 4,042 毫秒，按生成 4,000 毫秒和 97 帧合计 0.0977 元。采购另按输出时长，缺实扣回执记为未知|

三单合计冻结 44、实扣 28、释放 16。余额 1,000 → 972，冻结归零。UTC 日报为三笔成功、净扣 28。用例强制检查延迟约束后回滚，后续并发测试从 1,000 分开始。

[并发用例](tests/contention.py) 对同一幂等键使用 8 条独立连接，得到一个 GT、一笔预留、一次提交后唤醒以及 8 条 HTTP 记录。另用 8 个不同幂等键竞争一个剩余并发名额，仅一笔成功。释放后可重试，回滚不遗留占位。原历史查询、Key 统计、钱包审计与新增事件一致。SQL 级另测重复冻结、捕获、释放、全退、批次退回和预算竞争。

**P2**　[任务与文件用例](tests/worker_orm.py) 中 6 个并发领取者只有一个取得提交权。领取先提交意图，再由调用方访问上游。明确拒绝可轮换，结果未知只能按原提交键查单。切换可能绕开原供应商或实际供应商限额时保留冻结，进入人工复核。已过期租约不能写回。任务取消与领取共用 GT 行锁，取消先成功则不能再领取，领取先成功则不能取消。重复取消只释放一笔。

测试还验证重复和冲突回调、私有文件越权、过期及关联丢失、伪造对象键、结算与结果同事务、应用及单任务两类通知租约。只有未提交或全部明确拒绝的指定复核情形可由管理员解冻。四笔人工解冻均有审计，最终仅成功交付一单，余额 993、冻结 0，无未完成控制记录。

## 三、复验命令

在完整独立站源码的 `hispeed/` 目录使用项目 Python 3.12 环境和普通用户执行。脚本使用临时目录和私有 Unix socket，不接受站点 DSN。只使用虚构数据，结束后停止并清理自己的集群。禁用 Python 优化模式，保留测试断言。其他安装位置可替换 bin 路径。

```sh
# 每条命令使用独立临时集群。按需选用阶段终点。
.venv/bin/python database/multimodal/stages.py --bindir /opt/homebrew/opt/postgresql@16/bin --through indexes
.venv/bin/python database/multimodal/stages.py --bindir /opt/homebrew/opt/postgresql@16/bin --through p0
.venv/bin/python database/multimodal/stages.py --bindir /opt/homebrew/opt/postgresql@16/bin --through p1

# 本轮完整复验。16 版测试并发建索引，17 版测试新库 ORM 索引与 SQL 定义一致。
.venv/bin/python database/multimodal/stages.py --bindir /opt/homebrew/opt/postgresql@16/bin
.venv/bin/python database/multimodal/stages.py --bindir /opt/homebrew/opt/postgresql@17/bin --orm-indexes
for pg in 16 17
do
    .venv/bin/python database/multimodal/optimization/benchmark.py --bindir "/opt/homebrew/opt/postgresql@${pg}/bin" --orm || exit 1
    .venv/bin/python database/multimodal/verify.py --bindir "/opt/homebrew/opt/postgresql@${pg}/bin" --full || exit 1
done
.venv/bin/python scripts/check_release.py
```

`verify.py --full` 单独使用 33 张原表的简化基线，覆盖 70 张逻辑表、631 个字段、24 个初始子分区、跨月约束、归档顺序、竞争冻结和 12 路领取。与完整 Django 复验互补。运行 `--orm-indexes` 时已存在的等价索引没有安装批次标记，因此不会被脚本回退。

**原站离线回归**　在父仓库根目录单独运行下列命令，3,618 项通过，23 条警告。数据库和队列配置均使用离线模板。该回归覆盖原站，新增模块由上面的临时 PG 脚本覆盖。

```sh
PYTHONDONTWRITEBYTECODE=1 .dev/venv/bin/python - <<'PY'
from pathlib import Path
import subprocess, sys
root = Path("hispeed").resolve()
sys.path.insert(0, str(root))
from scripts.test import env
env = {k:v for k,v in env.items() if not k.startswith("PG")}
env["PYTHON_DOTENV_DISABLED"] = "1"
suites = [str(root / "applications" / folder / "tests") for folder in
          ("hidata_aiend", "hidata_backend/hidata_common_backend", "hidata_backend/hidata_manage_backend")]
raise SystemExit(subprocess.call([".dev/venv/bin/pytest", "-c", str(root / "pytest.ini"), "-p", "no:cacheprovider",
    "-o", "pythonpath=" + str(root), "--confcutdir=" + str(root), "--tb=short", "-q", *suites], env=env))
PY
```

## 四、生产兼容性和回退

默认业务镜像和 [bootstrap](../../scripts/bootstrap.py) 不加载本模块。

1. **当前只交付文件**。不用对现有库执行回退。若只启用索引，按[原目标、库名、批次与 OID](optimization/README.md) 用独立会话逐条回退。无标记或失效对象单独核实，禁止按名称盲删。
2. **切换前**。确认对应独立站版本、备份恢复、最小权限和 [05_preflight.sql](05_preflight.sql) 结构比对。新表从 P0 起引用原表，先在副本测锁等待和注销、清理、删除。脚本按文件提交，中断时核对已成功部分，禁用新入口，保留证据。勿将 `00_baseline.sql`、测试或夹具指向站点。
3. **执行互斥**。新旧订单都使用原 GT。接入时以受理归属区分订单，在[旧派发及追回](../../applications/hidata_backend/hidata_common_backend/src/mapper/generation_mapper.py)和[旧取消与退款](../../applications/hidata_backend/hidata_common_backend/src/service/generation_service.py#L3089)前统一分流。新路径调用 `cancel_pending`，不能再走旧退款。未完成互斥验证、旧客户端回放和任务排空演练前，禁止接收真实新单。
4. **仍需真实联调**。网络入口须验证 Bearer、可信客户端地址和上游签名，供应商适配器须提供可信计量上限及回执。当前回执按人民币或受理时冻结的美元汇率验证。流式能力只验证目录。未调用 OSS、支付、上游模型、Redis 或 Celery，未测生产并发容量。结后全退仅在 SQL 用例覆盖，开放前必须适配原审计、通知补偿与文件撤权。
5. **如已产生新订单**。先停新受理，已受理任务由原执行方继续完成，查清未知提交、冻结、回执和未送达通知。按请求核对 GT、预留事件、积分批次、文件和采购成本再恢复旧准入。保留新表账证，不覆盖交易发生后的库。见[故障恢复清单](VERIFICATION.md)。
