# 商业试用隔离演练

供广州 HiSpeed 独立站应用基线 `f9738954` 和已完成 P0 至 P2 安装的 PostgreSQL 16 副本使用。可重放已验证的图像和语音订单。脚本没有接入正式站点的 HTTP 服务、工作队列或钱包。执行结果和上线限制见[本轮记录](../../../deploy/releases/20261216-mm-trial/README.md)。

## 订单归属及退款

- [control.py](control.py) 的受理函数限定库名、Unix socket、登录角色、用户、应用、Key、发布版本、能力、模态及单笔上限。仅支持受信任的图音回放载荷。幂等占位仍用旧表，遇到归属、版本或上限冲突回滚整个事务。已选中灰度的失败请求绝不另走旧入口下单。
- [legacy.patch](legacy.patch) 使用服务端生成的 `pricing_snapshot.hs_mm` 标记隔离 GT。旧调度、任务领取、超时追回、取消、状态回写、输出清理及钱包函数跳过或拒绝这些任务。历史查询和配额统计继续使用同一份 GT。补丁适配原积分审计及日报，保留采购成本，退差与实扣全退分别入账。[fixture.patch](fixture.patch) 仅在临时测试源码中为精简的轮询模型增加真实定价列，让原模拟查询断言也检查归属条件。原测试的时戳及失败断言保留。
- [exercise.py](exercise.py) 在尝试提交前落库。超时保持冻结，按原键查单，只有明确失败才解冻。模拟重复通知、过期执行权、无输出结算回滚、旧进程越权以及全退。已结算的文件如果确认无法交付，由授权管理员处理。先检查重复退款、通知、已知的新旧文件复用，再隔离文件并退回净扣，同事务同步会员积分及审计。原交付时间不改，退款日按退款流水统计。跨日验证仅在内存内移动演练流水的时间。
- 没有为旧客户编写新的文本业务。独立的[目录限制补丁](../compatibility/media-only.patch)控制原入口。仅在加载补丁的演练进程内设置 `HISPEED_MEDIA_PILOT_UIDS=all`，检查整个目录。该开关不转移扣费权。线上没有启用。

## 操作方法

从独立站源码目录 `hispeed/` 生成演练包。只从与目标镜像对应的受信源码生成，包中含离线模板和改过的临时应用文件，不能作为生产发布包。打包前运行变更基线检查。

```sh
git diff --exit-code f9738954 -- applications scripts deploy/Dockerfile.python compose.yaml
git apply --check database/multimodal/pilot/legacy.patch database/multimodal/compatibility/media-only.patch
bash database/multimodal/pilot/bundle.sh > "$PRIVATE_DIR/replay.tar"
```

在存有已核验备份及对应 Docker 镜像的主机私有目录执行以下命令。解包要保留文件读取权限。只使用可信来源的数据库备份，因为恢复会执行归档内的 SQL。不要将数据库备份、生产环境文件或私有密钥放入解包目录。

```sh
set -eu
umask 077
: "${DB_IMAGE:?}" "${APP_IMAGE:?}" "${DUMP:?}" "${DUMP_SHA:?}" "${PILOT_GT:?}" "${AUDIO_MS:?}"
export DB_IMAGE APP_IMAGE DUMP DUMP_SHA PILOT_GT AUDIO_MS
export REPLAY_GT="${REPLAY_GT:-$PILOT_GT}"
tar -xpf "$PRIVATE_DIR/replay.tar"
bash database/multimodal/pilot/clone.sh
```

- 两个 IMAGE 值须是已核验的本地镜像 SHA-256 ID。DUMP 为受保护的 PG 自定义格式快照，DUMP_SHA 为经核验的摘要。使用独立站首批上线后的数据，原 3 个核对能力、2 个渠道和销售价目需可复核，不能有灰度实单或灰度采购价。库内不应预先装本轮角色及视图。脚本不连接原库。
- PILOT_GT 指向第一次图音视频三单验收中任一 GT。REPLAY_GT 可指向同一批，或本次独立账号的图音订单之一。AUDIO_MS 取实际 MP3 解码时长。首次为 4440，本轮为 4032。两轮图像均是 2688×1512。试用代码固定按本轮样本规格和版本回放。不要将这些上限、费率、时长或凭据用作其他订单依据。
- [clone.sh](clone.sh) 启动限资源禁网临时容器，PG 数据目录为 tmpfs。仅在私有父目录共享 socket，控制器运行前限制本机身份并验证拒绝管理连接。只有本次临时镜像里的四个演练登录角色可通过共享 socket 进入。三种业务组受限权限独立核对。额外诊断角色只读目录、连接及配置，不能修改钱包。它在隔离副本可查敏感列，不能向客户开放。应用容器使用只读挂载，无生产服务卷。脚本验证权限安装、回退及重装、回执计量、全量目录和新订单，退出时停止并移除本次数据库容器。若进程遭强制终止，应按实际容器 ID 检查残留，禁止按名称模糊清理。
- [verify_captures.sql](../procurement/verify_captures.sql) 核验独立回执、采购计量行、价格版本和整单积分。副本中 4 次捕获包括 2 次随后全退，回放两遍的采购金额不计入实单支出。

## 后端回归

下列命令分别从父仓库根目录执行。仅对临时源码副本应用补丁，不复制真实环境变量文件。所有供应商、Redis 和对象存储均按离线测试配置。

```sh
.dev/venv/bin/python -B hispeed/database/multimodal/pilot/check_overlay.py
.dev/venv/bin/python -B hispeed/database/multimodal/pilot/check_overlay.py --canary
.dev/venv/bin/python -B hispeed/database/multimodal/pilot/check_overlay.py --media
.dev/venv/bin/python -B hispeed/database/multimodal/compatibility/check_http.py
```

默认只验证任务分流和退款。第二条将媒体限制加入候选，仅在名单外跑旧客户端契约。第三条主动暴露全量切换时的旧契约冲突，预期仍会非零退出，不能跳过或计为通过。最后一条验证候选入口的新规则。没有重新构建前端，也没有进行浏览器跨版本操作。

## 上线前缺口

生产受理仍需沿用入口鉴权、请求校验、音色权限、客户端 IP、并发限额和可信实时估价，原异步、恢复、退款进程必须先具备一致的分流能力。当前回放使用独立试验账号，模拟上游应答、文件存储和通知。未接入网络派发、回执验签及新作品列表。结后撤权只适用于未投递且无已知复用的私有输出，仍需统一新旧输入锁、通知补偿、签名 URL 与缓存失效处理。保留 `hs_mm` 事件和原账本，不要通过恢复旧备份回退已发生的交易。
