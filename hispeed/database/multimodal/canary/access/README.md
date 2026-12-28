# HiSpeed 独立站服务账号

[install.sql](install.sql) 增加七个初始为 `NOLOGIN` 的服务身份。它复用 [roles](../../roles/README.md) 的三个组和两套受限视图，缺少整套基础组时在同一事务创建。脚本不写入密码，不修改用户、订单、任务、钱包、渠道或费率。每个进程用新账号重连并通过验证后，拆分才实际生效。

## 运行范围

|进程或职责|数据库身份|必要权限及限制|
|---|---|---|
|backend|hs_login_api|注册登录、Key 与额度、付款入账、上传文件校验、旧任务受理及积分冻结。发布锁只允许改时间戳，不可改配置和费率|
|admin-api|hs_login_admin|管理员身份核验、邀请与调账、支付处理、模型发布、配置、工单和审计。没有维护数据库或授予权限的能力|
|generation worker|hs_login_worker|读取任务和渠道密文、预约文件空间、替换任务输出、创建作品、结算与退款。只有它可删除原任务输出行|
|maintenance|hs_login_maintenance|恢复投递、会员入账、邀请奖励、供应商对账、Webhook 事件构建与租约。不能读取回调密钥和媒体渠道密文|
|webhook|hs_login_webhook|读取签名材料、检查收件范围、登记回调结果。没有支付或钱包写入权限|
|受控内部试用|hs_login_pilot|继承 hs_mm_pilot，另可查路由地址、凭据引用并创建作品。无密码摘要、媒体渠道密文、用户认证或改价权限|
|内部核对|hs_login_observer|继承 hs_mm_observer，通过受限视图查询价格和任务。默认只读，底层 ACL 拒绝业务写入|
|beat 和 aiend|无数据库登录|当前调度使用 Redis 与本地调度状态，模型进程不直接读 PostgreSQL。不要挂载含生产数据库凭据的共用文件|

具体权限见 [_acl.sql](_acl.sql) 和 [基础组授权](../../roles/_acl.sql)。没有运行账号继承旧的宽权限组 `hs_legacy_runtime`。后台、生成和维护进程仍需调用旧 ORM。旧会员奖励逻辑会加载完整用户，后台和 API 会加载完整渠道信息。这些服务是受信任进程。试用钱包函数沿用调用者权限，底表写权限不能将操作限制到单个内部账户。入口须核对内部用户、应用、Key、请求摘要、单次额度与任务归属，禁止客户端接触数据库凭据。试用账号应在验收窗口结束后停用或轮换。

## 上线检查

1. 在专用 PostgreSQL 16 或更高版本的独立站 v1 上执行。确认 `hidata_common` 的 45 张 Django 表、P0 至 P2、`public.hispeed_schema_version` 版本 1 和 `plans.code='free'` 已存在。空库初始化、迁移和分区维护继续由独立运维身份执行。已有库启动时 `scripts/bootstrap.py` 仍会读版本并尝试获取免费套餐。套餐缺失时不要临时赋予 API 写套餐的权限。
2. 在隔离副本演练且核对备份可恢复后，使用独立超级用户维护会话运行下列命令。部署包需保留相对目录和 `../../roles`。生产库名只接受 `hispeed`。演练库名只接受 `hsmm_canary`，要求关闭监听并通过本地 Unix socket 连接。脚本会检查目标、版本、组及账号身份标记，拒绝缺失、重名未标记或越权角色。再次运行可补回清单内缺失的权限，保留现有凭据和登录设置。日常只读检查使用 verify.sql。
3. 绑定真实账号前检查是否启用了 `HISPEED_STORAGE_COUNTERS=1`。若开启，应另核对可选 `hispeed_capacity` 扩展的两个触发器，给 API 和生成 worker 该 schema 的 USAGE 和 `storage_bytes`、`allocations` 两表的 SELECT。当前基础清单不包含可选扩展和离线清理、迁移、调价 CLI 权限。见 [容量扩展说明](../../../../deploy/releases/20261213-seedance-capacity/STORAGE.md)。
4. 在服务端为每个实际使用的身份独立生成 SCRAM 凭据，按需启用 LOGIN。凭据只写入对应进程的私密文件或密钥管理系统，禁止提交到代码、命令行参数、日志或镜像。确认来源网段和数据库认证规则，限制其他库的 CONNECT。不要给应用超级用户凭据。
5. 核对运行容器实际挂载的 `/app/.env`。原生产模板中的 Celery 服务共用 worker.env，需要拆开绑定，避免身份串用。注意 `scripts/runtime.py` 对环境的筛选及生产配置前缀的优先顺序。后端原搜索路径为 `hidata_common,hidata_ai,public`。试用连接单独指定 `pg_catalog,hs_mm_access,hidata_common,pg_temp`，核对连接指定 `pg_catalog,hs_mm_observe,hs_mm_access,hs_mm,hidata_common,pg_temp`。Django 连接参数会覆盖账号默认值，不能只看角色配置。
6. 按服务排空和替换连接，确认每个新会话的 `session_user=current_user`、预期身份、路径及 `rolsuper=false`。核对 API 就绪、在途任务、调度恢复、回调、冻结金额和账实一致性。若出现权限拒绝、错账或队列积压，暂停放量，恢复受影响进程原配置。只读检查覆盖敏感权限、角色继承和关键写入范围，不能替代实际接口和全量模型回归。

在 `hispeed/` 目录运行，连接目标和维护身份通过受控环境提供。

```sh
set -eu
dir=database/multimodal/canary/access
psql -X -d hispeed -v ON_ERROR_STOP=1 -v target_db=hispeed -f "$dir/install.sql"
psql -X -d hispeed -v ON_ERROR_STOP=1 -v target_db=hispeed -f "$dir/verify.sql"
```

## 回退和恢复

先关闭新受理，按原归属处理已提交任务及未决资金。供应商结果不明确的订单先查单，不能再次提交或无依据退款。恢复原进程连接配置后再停用新账号。停用时用 `ALTER ROLE … NOLOGIN` 阻止新连接，等待已有会话排空。应急回退可在此停止，保留授权和审计线索。

若确认永久撤销，先移除额外依赖这些登录账号的直接授权，再运行 [rollback.sql](rollback.sql)。它拒绝删除任何仍可登录或存在活动会话的服务角色。撤销范围只覆盖本目录权限和七个账号，账号密码随角色删除，私密文件应同步作废。脚本不使用 CASCADE，存在额外依赖时整笔回滚。基础组、视图和数据保留。若另需撤销基础组，先检查后续定价、路由等依赖，再按 [基础组回退](../../roles/README.md) 独立执行。

```sh
psql -X -d hispeed -v ON_ERROR_STOP=1 -v target_db=hispeed -f database/multimodal/canary/access/rollback.sql
```

单库备份不含角色及其集群成员关系。使用安装本批授权后的完整备份恢复到**新建、禁网、空白**的演练集群时，先运行 [restore.sql](restore.sql)，再恢复带 ACL 的归档。其他非本批角色由各自维护方单独恢复。不要使用 `--no-acl`。恢复后七个身份仍为 NOLOGIN。

```sh
set -eu
dir=database/multimodal/canary/access
test -n "${PGHOST:?}" && test -n "${PGPORT:?}" && test -n "${PGUSER:?}" && test -n "${DUMP:?}"
psql -X -d hsmm_canary -v ON_ERROR_STOP=1 -v target_db=hsmm_canary -f "$dir/restore.sql"
pg_restore --no-owner --single-transaction --exit-on-error -d hsmm_canary "$DUMP"
psql -X -d hsmm_canary -v ON_ERROR_STOP=1 -v target_db=hsmm_canary -f "$dir/verify.sql"
```

## 离线测试

[exercise.py](exercise.py) 自行创建私有 Unix socket 和空集群，使用合成数据，退出时停止并清理临时目录。它不会连接当前数据库，网络支付、外部模型、对象存储和真实回调不在该测试范围。Webhook 传输使用替身。执行账号不能是系统 root。

```sh
for pg in 16 17
do
    .venv/bin/python -B database/multimodal/canary/access/exercise.py --bindir "/opt/homebrew/opt/postgresql@${pg}/bin" || exit 1
done
```

覆盖七个普通登录的跨角色拒绝、错误目标和重名保护、ACL 漂移、重复部署、停用门禁、回退与保留 ACL 的备份恢复。Django 合成路径覆盖管理身份验证、邀请调账、审计、Key 鉴权、发布锁、上传校验、模拟支付通知重放、预留 11 分结算 8 分、任务调度失败重投及 12 分全额退款重放、输出替换、作品、会员、邀请奖励、供应商对账和回调去重。
