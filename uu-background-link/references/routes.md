# 一次配置，同一套收发

两端解压同一版，先看 manifest.json 并运行 python -B -X utf8 scripts/selftest.py。仅在本机写 ~/.config/uu-background-link/host.json，字段 role 为 A 或 B，root 为现有直连信箱项目绝对路径，python 为独立解释器绝对路径，registry 为本机配对表路径。A 的窗口诊断还要 peer_name。不要跨机复制 host.json、凭据、密钥、运行库和授权。若项目和信箱在不同目录，root 选同时含 scripts/direct_link.py 与 runtime/direct/mail.sqlite3 的信箱目录。配对表可在项目目录另存。本公开包仅供已有兼容信箱的用户接入。先读[联机前提](control.md)。

## 查路由

--project 填对端已登记的绝对路径。普通 Windows 盘符绝对路径容许斜杠、末尾分隔符和常规大小写差异。全角与半角不同，不折叠 ..，不解析链接。其余路径按原文匹配。同名有两个匹配就停止，另用原线程号消歧。签收仍逐字核原绑定。

登记多对会话时，每对用途和编号唯一。发送前由本机按当前发件线程与目标反查唯一登记；探测也用该用途、双方精确原线程和当前连接。未恢复的旧单沿原事项号接续；不得按相似标题另发。B 端已登记的反向路线可沿原生入口直接返回。

在原会话按实际身份执行，下面的入口以技能根为工作目录，跨目录使用脚本绝对路径。生产脚本不允许来件传入路径或发件身份。

```powershell
python -B -X utf8 scripts/uu_link.py status
python -B -X utf8 scripts/uu_link.py routes
python -B -X utf8 scripts/uu_link.py plan --to "【项目】skill管理"
python -B -X utf8 scripts/uu_link.py inbox
```

省略 --to 时只接受唯一的已配对目标。可用用途名、目标原对话名称或精确 ID；重名加 --project 目标项目路径。--direction 'B>A' 或 'A>B' 限 plan 使用。实际发件从真实本机角色取方向。inbox 只给本角色未读摘要。

## 发送与收件

收件侧 take、received、show、trace 的简报保留 confirmed。seen 为空表示未签，seen 有值且 confirmed 为空表示已签待确认，confirmed 有时间表示对端已收到签收。首次取件只显示当时快照，后续按原号 trace 复核，不重复执行。发件侧仍看 delivered 与 observed。业务结果另核。旧实现缺少字段不能据此判断失联。


sent 的 delivery_state 依次为 submitted（本机已提交）、mailbox_delivered（对端信箱已落地）、peer_read（对端已签收）。native_receipt_verified=false 表示这笔本机存根不能证明原生插入。若在提交后断线，恢复时由传输层续送原件，不换号。宿主可能已失效，仍须核原对话消息项或原号回执，勿把到信箱算成对话已办。

已配对的日常原生消息用 send --to 对话名 --text 正文。能力声明为 probe 时，客户端先通过原数据通道检查 B 当前授权宿主、连接和剩余寿命。只有对端确认当前能投递才写消息。当前运行号的 stop 标记识别为 stopping，不预检、不新发；历史运行号标记不拦新会话。宿主不可用或状态过期时返回未发送；不转成静默信或排队。plan --to SKILL --probe 可单独核当前状态。探测结果只证明当时就绪，实际送达另核原生消息项。

注册表中的 delivery 按方向填写。例如 A 端可原生接收、B 端已验证支持实时探测，填 {"A>B":"probe","B>A":"native"}。未提供探测的 B 主机不要凭版本号登记，未知留空，停用填 unavailable。plan 默认核 native，主动查信只用于双方已明确约定的恢复场景。缺能力、链路不新鲜、方向不符时不写出件。声明不是执行凭据，收件后仍核真实回合。

1. 已授权新事项用 send --to 对话名 --text "正文"。同一配对发送相同正文时，复用原号，不重复投递。已有原单直接带 --ticket 32位小写十六进制原号；用户明确要求另办相同内容时才生成新事项号。多阶段进度可用 --stage 标识，正文变化需使用新阶段。真实材料才另发附件并附号、长度和摘要。
2. 接收方 show --id 消息号 读原文，核用途、来源和原号；再 received --id 消息号 --sha 完整摘要。角色和方向从本机登记表取得。用户意图和本机权限优先。
3. reply --id 收到的消息号 --text "结果"。它从已读原件取同一事项号并自动附原文摘要。sent --id 已发消息号 查状态。超时或不明确只查原号。
4. 若宿主仅在限时窗口有效，登记表的 native_window 按方向记录 until（UTC 秒）、sid（当前配对连接号）和 target（目标原生线程）。到期、连接变化或目标不符时不能继续发送。收到应用通知后再核原件，与对话事先轮询收件箱分开记证。
5. 复用原号运行 trace --to SKILL --ticket 原事项号，在本机同一只读快照中查看双向消息的送达、实收、确认及回复引用。仅返回元数据，不回显聊天正文。支持旧版普通消息；没有标准引用头时不能推定它回复了哪一条。回复引用的长度或摘要不一致会报错，不能凭时间猜测。完成情况另核业务成果。

## 以后如何自动匹配

两端既有项目清单分别提供最小元数据，只含 side、platform、project_key、title、thread、archived。合并为本地 JSON 数组，运行 propose --inventory 清单路径。按明确的跨机项目对应键和规范化标题唯一匹配。档案、活动状态不明、缺端和歧义不得自动启用。先排除同名不同职责，核准原对话及方向后再合入两端登记表。未登记的内容不会根据正文或昵称自建路由。

registry 为 JSON 对象，version=1，routes 为数组。每项 name 用 2–16 个大写字母，code 用 05 开头的五位小写十六进制，避开保留编号，enabled 为布尔值，directions 为允许的方向数组（A>B、B>A）。A 和 B 两个对象各含 platform、thread、title、project。thread 为唯一原生 ID，project 填该端项目绝对路径。新增项由项目维护者按用户要求核实，同步本机通知器登记，先离线再真人原对话逐向验收。真实登录名、线程和路径保存在各自管理区，不写入通用脚本。

## 平台交接

UU 只负责运到对端。Codex 使用原配对与本机原生对话入口；同机由 local-app-handoff 处理。DSH 先在目标机核工作区、会话和授权方向；反重力须核原项目与原会话；WorkBuddy 收件适配已退役。对这些平台可用 plan --platform dsh、agy 或 workbuddy 检查接入条件。当前不冒充已有跨平台直达能力，不绕过本机许可。后续只在验证对应适配器后注册，返回沿原事务和相反方向核权限。

## UU-CAP/2 宿主适配

仅限双机确认后由维护者为指定路线登记 cap_protocol=2，原 delivery A>B 仍为 probe。主件编号、正文、原件引用不变。协议 1 的请求与回答格式原样保留。不能靠更改本机标记让对面获得写入能力。

- A 端先按真实原发件人查重。原件已在库只查原号。同号改正文拒绝。新件用 uu_runtime.request 发 a0650002 加 24 位随机十六进制号，B 回复 b0650002 同尾号。传输层两件均为 file、alert=0。只有能力探测静默，原正文仍为 text、alert=1。
- B 端在现有单实例收件器加载 scripts/uu_runtime.py。不新起监听，不传宿主端点。独立本地持久库 DeliveryBook(path) 只保存代次、事件摘要与投递状态。每路从本机受管登记生成 r，包含 name、code、enabled、directions 和 A/B 端 platform、thread。以实际授权期限 acquire(r,run,until,now)，只有仍获授权的持有者可 update(owner,until,now)，正常释放 until=0。使用 UTC 秒，登录重建不得沿用失效授权。
- B 先核真实信箱 ID、类型、alert、长度、原始摘要和 JSON 唯一键。q 是已验证的原始字节 raw 解码对象。拒绝其他机器、非原始方向、未启用路线或未受管项目。用 answer(owner,r,sid,q,raw,now,supported=...,available=...,reason=...,scope=...) 生成回件。scope 只可为 turn、session、app 或 unknown。没有真实宿主证据就不能填 ready。空 event、digest 仅查状态。1.5.0 的预检保留短期校验信息，不占执行号。正文到达才在事务中 claim 一次。只允许未执行的同号同摘要重新预检，旧连接、旧代次、冲突摘要及结果未知的事件不重做。
- 原文到达时，先核原有历史去重、原信封 ID 和全文摘要、原生身份、目标、暂停和期限。在准备提示前与写入前各取一次本地快照，same_target 比较原线程、回合或空闲标识、代次和安全状态。紧接着 claim(owner,r,sid,event,raw,now,expected_turn) 仅一次预留，使用新鲜时间。此处 raw 是正文原封字节。用本机原生方法一次写入。支持 expectedTurnId 才可标原子约束，使用受管转交必须另核原生项。拿到真实证据后 confirm(owner,r,event,turn,item,now)。超时、崩溃、原生回合不明都只查原号，不重发。如没有发送，不能把 offered 当成实收。
- 未升级的路线沿原 1 版。升级路线的新件必须有匹配许可，不能按 1 版绕开；已发布的旧件按原账本只读恢复。未决件先核实，不能直接切换。失败时先冻结该路新写入，保留账本和原能力，核对未决件，再由两端维护者同步回退。doctor 只查证据，绝不发正文。
- 本版本移植 [Happier 固定提交](https://github.com/happier-dev/happier/tree/0f6df8dc10430aa01a6391c616757a3d2143098e) 的 publishInFlightSteerCapability.ts 和 sessionHandoffPrepareTargetJobLease.ts 中的状态、精确租约判断。对缺少实时能力的情况采取拒绝策略，使用已有 SQLite 做原子预留。MIT 许可见 Happier-LICENCE.txt。未引入上游服务。

日常 --brief 仅压缩返回字段，不改变原件与权限。需要现场原因或原生证据时不加该参数。历史 offered 仅为预检记录，不能认定为已执行。

## 原线程一次核件

可靠的普通项目直信使用 take --id 事件号 --bytes 原字节数 --sha 完整摘要 --brief。只允许对应原生线程执行，按本地绑定和原信封实际字节核校，回复还须核前件方向、原号、摘要及长度。通过后按本机旧 received 入口记录实收并返回内容，只省略已核实的引用头。签收证明原线程脚本已经取件，不等于模型已理解、已执行或验收。已签件不再返回待执行正文。结果不明只用 show 查看，禁止因终端中断重做。需先审阅再签名的内容继续分步办理。同一个有效配对只读一次信箱快照、逐件核完整摘要。单条坏配置只隔离该项及同名、同码、同启用双端身份的冲突组，其他独立有效路线继续可用。登记文件根结构或 JSON 重复键无法可信解析时整份停止，不自动恢复旧授权。原对话手工 received 与 take 使用同一锁、当前身份、回复前件及摘要核验；显示名变化不改变原收件身份，线程/项目/方向/启用状态变化仍拒绝。若签收回执可能已写入而正文输出中断，按原号 show 只读核回已存原文与业务状态，不重复签收或执行。旧版接收端继续使用 show 和 received。
