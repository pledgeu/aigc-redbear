# HiSpeed 数据库服务角色

适用于独立站 PostgreSQL 16 及以上版本、v1 基线和已装 P0 至 P2 的库。安装仅新增三个不可登录的组角色、两套专用视图和对象授权。未更换运行账号、创建密码、设置成员关系、改变原函数的执行身份或修改业务数据。**只有进程以对应的普通登录账号重新建立连接后，角色隔离才会实际生效。**

## 使用边界

|组角色|对应进程与权限|边界|
|---|---|---|
|`hs_mm_observer`|内部目录对照、销售价复算和采购核对。可查发布、费率、渠道地址与凭据引用、必要的历史计价信息|不能读取用户账号原文、密码、Key 摘要、密文、任务提示词、完整请求快照或余额。不能修改业务表或调用钱包|
|`hs_mm_pilot`|单一受信任的受理与执行进程。可预留、结算、释放、退回，处理任务、回调摘要和文件状态|无登录认证、密钥解密、改价、改路由、维护分区和删除业务数据的授权。调用前由原入口验证用户和 Key。当前仅供隔离演练|
|`hs_legacy_runtime`|原独立站用户 API 与任务进程的候选角色。读取原登录、模型连接与系统配置，按需写用户、订单、钱包和任务|无法进入新模块，无建表与迁移权限。未开放模型发布、配置写入、物理删除文件等管理操作，不能直接部署为原站所有进程共用账号|

[精确对象权限](./_acl.sql)由安装与撤回共同使用。没有按整库、全部函数或未来对象批量授权。表和函数仍归原维护账户所有。[只读视图](./_views.sql)按 ORM 的查询列保留结构，遮蔽凭据、回调地址和系统配置中的无关条目。销售价复算直接引用旧表 `generate_tasks.pricing_snapshot`，对照组保留该列读取权限。采购查询通过 `hs_mm_observe` 只看所需字段，账号仅可识别专用测试前缀。不要把查询结果原文写入应用日志。

旧执行器成功交付前会先调用 `GenerationMapper.delete_task_outputs` 清理同单待重做的输出，再通过 `AssetService.create_task_assets` 创建用户作品。仅旧角色有 `generate_task_outputs` 的表级 DELETE 和 `user_assets` 的 SELECT、INSERT 权限。三个角色都不能删除 GT、作品和文件记录。表级权限无法限制某一个 GT，旧执行器必须同时检查用户、任务及新旧归属，禁止从外部直接执行 SQL。完整独立站必须有作品表，只有带专用标记的 33 表合成夹具允许省略。

这是服务级授权。没有逐租户行隔离，业务层仍须校验用户、应用、Key 和 GT 的归属。原函数为调用者权限，Django 仍同步会员积分，因此灰度服务可以直接改钱包余额、冻结、流水元数据和部分任务列。行锁还需要部分表的单列更新权，详见授权清单。不能把这些角色交给用户或无约束 SQL 客户端。部署到商业流量之前应验证资金变动仅来自受控服务、新旧 GT 执行互斥、签名与回调、会员补发及邀请奖励、管理后台、清理和撤权。如需对服务账号本身强制仅通过结算函数改余额，应先将会员入账和积分变动收敛到专用接口。不能仅把现有函数提升为超级用户执行。

## 安装和核验

在独立站 `hispeed/` 目录执行。先核对目标环境、实例、备份和对象所有者。连接由受控环境提供，使用可创建角色和授权现有对象的维护账号。在已恢复的独立测试集群演练后再决定生产安装。传入事先核准的数据库名，脚本与当前连接核对。组名在整个集群内唯一，已有同名角色或视图 schema 时整笔回滚。不要在同集群的多个库重复部署。

```sh
set -eu
: "${PGHOST:?}" "${PGPORT:?}" "${PGUSER:?}" "${PGDATABASE:?}"
target=hsmm_pilot
dir=database/multimodal/roles
psql -X -v ON_ERROR_STOP=1 -v target_db="$target" -f "$dir/install.sql"
psql -X -v ON_ERROR_STOP=1 -v target_db="$target" -f "$dir/verify.sql"
```

`install.sql` 在事务内校验数据库、v1 标志、角色和关键权限。`verify.sql` 可用维护账号在只读事务重复运行，关注 `rolcanlogin`、`rolsuper` 均为假，初装时三个 `members` 均为零。脚本检查关键有效权限及意外提权，不替代对每个实际登录账号、默认授权、其他数据库和连接策略的审计。若集群把持久建表或关键写权限给了 PUBLIC，先核查授权来源，安装不会自动撤掉原站授权。数据库默认的 CONNECT 和 TEMP 策略维持原值。

为各进程单独配置非超级用户登录账号，凭据交给部署密钥管理。仅赋予对应一组的继承权，禁止切换角色和转授。PG16 演练示例假定 `trial_observer` 已存在且无其他业务权限。

```sql
GRANT hs_mm_observer TO trial_observer WITH INHERIT TRUE, SET FALSE, ADMIN FALSE;
ALTER ROLE trial_observer IN DATABASE hsmm_pilot SET default_transaction_read_only=on;
ALTER ROLE trial_observer IN DATABASE hsmm_pilot
  SET search_path=pg_catalog,hs_mm_observe,hs_mm_access,hs_mm,hidata_common,pg_temp;
```

若 Django 在连接时覆盖 `search_path`，需把相同的路径显式传给连接参数并验证 `SHOW search_path`。只读默认值用于防误操作，实际限制依靠 ACL。灰度进程使用 `pg_catalog,hs_mm_access,hidata_common,pg_temp`，不要加入 `hs_mm_observe`，否则对照视图会遮蔽写入对象。旧站进程保留既有路径。分别用真实普通登录连接确认 `session_user`、`current_user` 和禁止访问的列，排除超级用户连接池或其他继承权限。保持旧凭据回退通道，排空旧连接后再收回旧授权。

## 演练、备份与回退

[exercise.py](./exercise.py) 只创建私有 Unix socket 的临时空集群，使用 45 张 Django 模型表和合成数据。测试账号仅存在于该临时集群，不加载站点 DSN，不向网络发请求。以下命令分别在 PostgreSQL 16.15 和 17.11 通过。

```sh
for pg in 16 17
do
    bindir="/opt/homebrew/opt/postgresql@${pg}/bin"
    .venv/bin/python database/multimodal/roles/exercise.py --bindir "$bindir" || exit 1
    .venv/bin/python -m database.multimodal.procurement.verify --bindir "$bindir" --with-roles || exit 1
done
```

三次非超级用户连接覆盖原 Key 鉴权、Webhook 预留、重复受理、取消、主渠道拒绝、备用渠道结果未知、按同一提交号查单、回调、清算、文件归属、只读目录与积分对照。旧角色在单独回滚的事务中冻结 11 分、领取 GT、替换指定用户的旧输出、保留文件、创建作品并结算 8 分。另测其他角色拒删输出、拒写作品、发现额外账号读取权、错误库名、重复安装、已有成员时阻止撤回、撤回后订单仍在、备份带 ACL 恢复。没有连接现有站点、真实上游或支付系统。

**备份恢复**　组角色是集群对象，单库备份不会包含组的定义。对已安装本批权限的备份，在新的独立集群创建空库，先用 [restore_groups.sql](./restore_groups.sql) 创建三组和目标库标记，再恢复带权限的备份。备份中引用的其他角色也须预先存在。以下命令仅用于空的独立恢复库。不要在已有业务库上运行，不要加 `--no-acl`，否则原函数的 PUBLIC 撤权与业务授权都会丢失。

```sh
set -eu
: "${PGHOST:?}" "${PGPORT:?}" "${PGUSER:?}" "${PGDATABASE:?}" "${DUMP:?}"
target=hsmm_role_restore
dir=database/multimodal/roles
test "$PGDATABASE" = "$target"
psql -X -v ON_ERROR_STOP=1 -v target_db="$target" -f "$dir/restore_groups.sql"
pg_restore --no-owner --exit-on-error --single-transaction -d "$target" "$DUMP"
psql -X -v ON_ERROR_STOP=1 -v target_db="$target" -f "$dir/verify.sql"
```

安装前的旧备份先直接还原，再执行安装。服务登录账号、成员关系、密码及访问策略按独立的账号清单恢复。若同集群重命名数据库或复用角色，先核对标记和授权。禁止将生产备份恢复到同一集群的第二个库后直接开放连接，组授权可能跨库生效。

**回退**　先停新准入、排空在途任务与旧连接，恢复上一版进程连接配置。撤回已分配的组成员关系，再核对本批角色标记与 `members=0`。使用同一维护账号执行下列单独事务。仅撤回列明的授权，删除专用视图、空 schema 和带标记组。遇到未处理依赖时停止，不级联删除，不回写或覆盖订单。

```sh
psql -X -v ON_ERROR_STOP=1 -v target_db=hsmm_pilot -f database/multimodal/roles/rollback.sql
```
