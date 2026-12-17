# NoneBot2 框架复用与适配器代码审查

> 历史审查记录：以下现象与行号对应 v0.4.1。v0.5.0 的修复与命名变更见[变更日志](../CHANGELOG.md)和[升级说明](../README.md#从-04x-升级到-050)。保留框架生命周期、类型化入口、模板工厂及钉钉特有的协议逻辑。

审查日期：2026-12-17。基线：`adapter-ding` v0.4.1（`73adcdd`），`uv.lock` 与本地安装的 NoneBot2 均为 2.5.0。按工作区 `AGENTS.md` 审查。本文是问题清单，不是已实施的变更，也不代表其他 NoneBot2 版本的行为。

**结论：保留现有适配器分层。** 框架已经接管任务生命周期、连接登记、事件分发、API 钩子和消息容器。最值得消除的重复是消息输入归一化、响应头兼容分支，以及项目内部各自维护的文件和卡片规则。不要为了减少方法数而删除类型化 API、消息工厂或钉钉协议处理。

优先处理四项：混合回复丢段（R01）、收件人 ID 被拆分（R02）、空下载流覆盖已有文件（N01）、ActionCard 字典还原损坏按钮（N02）。前两项来自上轮，后两项来自本次框架对照。四项都在本地复现；没有向真实收件人发送消息。

- **P1**：可能改变收件人、消息内容或已有文件。**P2**：异常、资源或参数处理不可靠。**P3**：维护性及规范问题。
- **已复现**指本地离线调用观察到结果；**源码**指按控制流得出，未做端到端验证；**建议**不是已确认故障。R01–R13 沿用上轮编号，N 为新增发现。框架复用表中与问题清单重叠的内容不重复计数。

## 1. 框架负责什么，适配器还需要做什么

源码依据为项目虚拟环境中的 `nonebot/`。下文框架路径相对此目录；[公开导出](https://github.com/nonebot/nonebot2/blob/v2.5.0/nonebot/adapters/__init__.py)指向 `internal/adapter/`。内部路径只用于定位实现，项目仍应从公开模块导入。

### 1.1 启动、连接与事件

1. `internal/driver/_lifespan.py:58–88` 在 startup 前创建任务组，随后调用 ready，shutdown 时取消任务组。[Adapter](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/adapter.py) 使用 `on_ready` 和 `driver.task_group.start_soon`，无需另建任务列表、取消循环或关闭钩子。任务取消时仍要完成本地文件清理（R03）。
2. `internal/adapter/adapter.py` 的 `bot_connect`、`bot_disconnect` 同步维护适配器和驱动的机器人登记，驱动触发连接钩子。项目传入回调是正确用法。配置中检查重复 client ID 与运行时检查重复连接发生在不同阶段，应同时保留。
3. [StreamClient](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/stream.py) 负责一次性 ticket、握手、订阅匹配、心跳、ACK、去重和重连。框架的 `Adapter.websocket()` 只检查驱动并进入连接上下文，不提供这些协议语义。当前直接注入驱动并非重复实现 WebSocket；没有必要为调用基类再套一层客户端。
4. `message.py:519` 的 `handle_event` 接手事件日志和匹配器处理。项目的 `_dispatch` 只负责 `parse_event` 和调度。`internal/adapter/event.py:33–87` 要求适配器实现会话、发送人、消息、事件名和 `is_tome` 等；`get_plaintext` 已由框架委托给 `Message.extract_plain_text()`。保留[事件类型](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/event.py)和[场景权限](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/permission.py)，框架的消息、通知、超级用户权限不能代替钉钉群管理员或组织身份。

### 1.2 API 调用：哪些包装真的可以省

调用链：`Bot.公开方法 → Bot.call_api → 调用前钩子 → Adapter._call_api → ENDPOINT_HANDLERS → 调用后钩子`。钩子可以模拟结果或修改数据。见 [NoneBot Bot](https://github.com/nonebot/nonebot2/blob/v2.5.0/nonebot/internal/adapter/bot.py)、[项目 Bot](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/bot.py) 和[端点表](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/endpoints/__init__.py)。

| 位置 | 框架已经提供 | 审查结论 |
| --- | --- | --- |
| `Bot.recall_ding`、`query_group_robots` | `Bot.__getattr__` 将未定义属性绑定到同名 `call_api` | 两者在**同名关键字调用**下确实是薄转发。动态调用不支持原有位置参数，也不提供显式签名、文档和返回类型。保留已发布接口；新接口若仅供内部调用，直接使用 `call_api`。 |
| `query_robot_plugins`、`clear_robot_plugins`、`query_group_message_read` | 动态分发按属性名原样查找 | 端点分别叫 `query_plugins`、`clear_plugins`、`query_group_read`。直接删除公开方法会查错端点，不是等价简化。 |
| `send_file`、`send_image`、`send_group_message`、`send_private_message` | 框架负责调用，不了解钉钉模板及目标 | 保留参数语义与模板选择；合并重复校验和文件推导（R08、N03）。不要从 Bot 直接调用 handler 绕开钩子。 |
| `Adapter._call_api` 与端点表 | 基类只声明抽象 `_call_api` | 表负责把 API 名映射到协议实现；与 `__getattr__` 分属不同阶段，不应删除或再建注册框架。 |
| `internal/endpoints/media.py` 的 `_resolve_url`、`_upload` | 框架没有钉钉鉴权和媒体重试 | 前者由三个入口共享，后者复用首次上传与一次重试的参数。保留复用；`_upload` 的 `bot` 形参未使用，可在改该函数时删掉。 |

### 1.3 消息与模板

- **可简化：** [Bot.send](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/bot.py#L499) 分别包装单段、将字符串变成 `Text`、把消息复制成列表。框架 `internal/adapter/message.py:108–123` 的构造器已经支持字符串、单段和可迭代段；项目的 `Message._construct` 已负责字符串转 `Text`。模板处理后可用钉钉 `Message` 构造独立容器，再分发媒体、卡片和普通回复。保留不修改原消息的语义，并先约定外部适配器消息的处理方式；构造器不会自动验证所有段属于钉钉。不能继续把未知对象无条件 `str()` 当作合法消息。
- **不强行替换：** 框架支持 `message['text']`、`get`、`has` 和 `extract_plain_text`，但它们按类型名或 `is_text()` 过滤，不检查钉钉的互斥组合，也不判断媒体的 `is_outbound`。`reply_payload` 仍需协议校验；先解决 R01，不必把每个 `isinstance` 都改为字符串筛选。
- **保留工厂：** `internal/adapter/template.py:191–202` 会按格式说明符查找消息段类的公开方法。离线执行 `Message.template('{uid:at}').format(uid='u1')` 得到 `At(user_id='u1')`。删除 `MessageSegment.at()` 这类看似纯转发的方法会破坏模板。并非所有多参数工厂都能直接作为单值格式说明符。
- **区分入口：** `internal/matcher/matcher.py:551–568` 在 `Matcher.send` 中用 `state` 格式化模板，随后才调用 `bot.send`。直接调用 `bot.send` 不经过 Matcher；项目的无参 `message.format()` 是额外支持，不是在正常链路中格式化两次。不能假定直接调用能自动取得 Matcher 状态。
- **保留子类还原：** 基类 `MessageSegment._validate` 只按 `type`、`data` 建通用段。项目 [SEGMENT_TYPES](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/message.py#L23) 要恢复 `Card`、`Image` 等具体子类，不能直接删除。但必须保证存储字段与构造参数可往返，见 N02。

### 1.4 HTTP、日志及异常

| 框架源码 | 已有能力与适配器边界 |
| --- | --- |
| `internal/adapter/adapter.py`、`internal/driver/abstract.py:299–319` | 基类有 `request()` 和 `websocket()`，没有 `Adapter.stream_request()`。流式下载应继续使用 `HTTPClientMixin.stream_request()`；不能以消除重复为由改成整包 `request()`。 |
| `internal/driver/model.py:136–158` | `Response.headers` 一定是大小写不敏感的 `CIMultiDict`。删除 `hasattr`、大小写双查和为取一个字段复制整张头表的做法（R10）。`Response` 不提供业务 JSON 校验或 `raise_for_status()`，保留网关回执处理。 |
| `internal/driver/model.py:94–110` | `Request(params=...)` 通过 `URL.update_query` 合并查询参数。普通参数可直接复用，但项目对 `processQueryKey` 里的 `/` 有严格编码要求；不应未经等价测试替换 `_base.request_json` 中的显式编码。 |
| `utils.py:395–415` | 项目已使用 `logger_wrapper`。返回的 `log` 支持 `exception=`，意外错误无需自己拼接异常类型或实现 traceback 格式化（R05）。 |
| `exception.py`、`internal/adapter/bot.py` | 框架定义异常基类和调用钩子，不解析 `errcode`、`deliverResults` 或权限范围。保留项目异常类型，但避免同一错误响应解析两次（N06）。 |

## 2. 新发现与验证方法

### N01 · P1 · 零分块下载被当成成功，可能覆盖已有文件（已复现）

[下载循环与落盘](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/media.py#L148) 只在 `async for` 内检查 HTTP 状态。NoneBot2 2.5.0 的 [HTTPX 驱动](https://github.com/nonebot/nonebot2/blob/v2.5.0/nonebot/drivers/httpx.py) 第 157–182 行和 [aiohttp 驱动](https://github.com/nonebot/nonebot2/blob/v2.5.0/nonebot/drivers/aiohttp.py) 第 180–234 行都随内容块产出 `Response`，不是先单独产出响应头。没有内容块时，适配器可能一次状态码都看不到。

**复现：** 模拟 `stream_request` 不产出任何元素，内存下载返回 `b''`；临时目录中的目标原有 `b'previous'`，落盘下载返回 `0`，目标变为 `b''`。这验证了适配器对零分块的处理，不代表已用真实网关复现某个特定 HTTP 状态。

**建议与验收：** 未收到任何 `Response` 时不应宣告成功或执行 `replace`。在共享下载循环标记是否见过响应；无响应时抛出可定位异常，目标保持原样并清理临时文件。分别测试零分块、显式 `200` 空块、非 2xx 响应及正常多块。零分块时框架无法区分合法空文件与无正文的错误；若业务必须支持前者，需要能取得状态码的依据，不能凭空推断。

### N02 · P1 · ActionCard 通过框架字典校验后按钮值变成字段名（已复现）

[MessageSegment._validate](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/message.py#L23) 对字典执行 `segment(**data)`；[ActionCard](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/message.py#L230) 接受二元组，但存储的是字典列表。将合法段的 `type` 和 `data` 交给 `nonebot.compat.type_validate_python(Message, [...])` 时，循环解包的是字典的键。

| 阶段 | 按钮标题 | 跳转地址 |
| --- | --- | --- |
| 构造后 | `go` | `https://example.test` |
| 字典还原后 | `title` | `actionURL` |

**建议与验收：** 让段内数据可以直接交回构造器，将平台按钮字段映射放在生成请求体时，或在明确的还原边界做一次有类型的转换。先核对公开 `seg.data` 契约，避免无意改变既有数据。覆盖多个按钮、单跳按钮和最终 webhook 请求体；不只断言类型正确。

### N03 · P2 · 同一文件的两个发送入口推导出不同类型（已复现）

[MessageSegment.file](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/message.py#L115) 对 `Path` 取源路径后缀；[Bot.send_file](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/bot.py#L405) 取最终文件名后缀。模拟 `src.txt` 改名 `new.csv`，消息段给出 `txt`，直接发送给出 `csv`。`send_outbound_media` 又会把段中已推导的类型当显式值传入。

**建议与验收：** 明确优先级为显式 `file_type`、最终文件名后缀、`bin`，两条路径只维护一份规则。覆盖 `Path`、字节、媒体 ID、改名及显式类型；同一输入应生成一致的 `fileName/fileType`。这也是 R13 应优先处理的具体范围。

### N04 · P2 · 主动发送与会话回复的 ActionCard 规则不一致（源码）

[Bot.send_action_card](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/bot.py#L145) 只比较 `single_title` 与 `buttons` 是否为 `None`，因此接受空按钮列表，或在提供按钮时忽略孤立的 `single_url`；[ActionCard](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/message.py#L230) 对这两类输入会拒绝。两个位置还分别生成按钮字典。

**建议与验收：** 共享单跳参数成对、按钮非空、两种形式互斥的约束，保留各自的 `msgKey` 和 webhook 外层结构。两个入口以相同样例测试，错误输入不发请求。不要把群发和会话协议整体合并。

### N05 · P2 · 异常卡片回调被当作空对象（源码）

[models/card.py](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/models/card.py#L55) 的 `_load_object` 把解析失败、非对象以及空字符串都变成 `{}`，使[事件构造](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/event.py#L158) 无法区分参数缺失和内容损坏。框架不会替适配器决定这项业务语义。项目 [RobotCallback.content](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/models/robot.py#L56) 已使用 Pydantic 的 `dict | Json[dict]` 处理对象或 JSON 字符串。

**建议与验收：** 确认平台允许的空值后，缺失字段使用默认工厂，显式损坏的数据交由模型报错并由 `_dispatch` 记录；不要改动先 ACK 的时序。分别覆盖缺失、对象、合法字符串、非法 JSON 和数组。若约定允许空字符串，应单独说明，不要一并吞掉所有错误。

### N06 · P3 · 新网关错误响应在同一调用中解析两遍（源码）

[_raise_for_error](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/endpoints/_base.py#L78) 已解码响应以判断业务错误；非业务错误转到 [NetworkFailure.from_response](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/exception.py#L18) 后再次 `json.loads`，并重复非对象回退。Stream 握手则直接使用后者。

**建议与验收：** 复用同一次解析得到的受限错误字段，保留握手独立入口。测试业务码、普通错误、权限范围、非 JSON 和空正文；错误消息只包含已有允许字段，不打印原始响应。

### N07 · P3 · 两个端点分别实现 JSON 字符串化与字节限制（源码）

[消息参数](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/endpoints/message.py#L35) 和[卡片数据](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/endpoints/card.py#L29) 都接受字典或字符串，按 UTF-8 字节计数。前者限制 15,000 字节，后者限制 256 KiB。框架 `Request(json=...)` 编码整个 HTTP 请求，不能替代内嵌 JSON 字符串。

**建议与验收：** 可在现有 `_base.py` 共享一个接收字段名和上限的函数，限制常量留在各端点。覆盖中文、多字节边界、已编码字符串不被二次编码。不要改变平台字段类型。

## 3. 上轮 13 项逐项复核

### P1：消息正确性

| 编号与依据 | 现象 | 最小处理与验收 |
| --- | --- | --- |
| R01 · 已复现 · [reply.py:38–71](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/reply.py#L38) | `markdowns and texts and others` 必须三者同时存在才拒绝。`Markdown + Link` 只剩 Markdown，`Text + Empty` 变成空回复。 | 对独占段与文本、Markdown、提及的混用明确拒绝。覆盖 `Link + At` 和 `at_sender=True`；保留已支持的文本、Markdown、提及组合。 |
| R02 · 已复现 · [bot.py:102](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/bot.py#L102)、264、273、290 | `list('123')` 使私聊收件人变成 `['1', '2', '3']`；两种撤回及 DING 也先拆分。下游只能看到合法列表。 | 在转换前拒绝裸字符串，统一由列表校验负责转换。保留约定支持的序列，检查有效集合、空集合、数量限制和错误输入零请求。 |

### P2：资源、参数和异常

| 编号与依据 | 现象 | 最小处理与验收 |
| --- | --- | --- |
| R03 · 已复现 · [media.py:231](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/media.py#L231) | `anyio.move_on_after` 取消写入后，清理时的 `await unlink()` 再次被取消，残留 `.part`。 | 仅保护必要清理，随后传播原异常。测试取消、普通异常、原目标不变及无残留。`BaseException` 用于清理并重新抛出，不应机械改为 `Exception`。 |
| R04 · 源码 · [bot.py:383](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/bot.py#L383)、[media.py](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/media.py#L65) | `read_bytes()` 先完整读取路径，之后才检查 2/20 MiB 限制。 | 复用 `MEDIA_UPLOAD_LIMITS` 有界读取至多上限加一字节。测试恰好上限、超限及空文件；不能只做事前 `stat` 而忽略文件变化。 |
| R05 · 源码 · [stream.py:106、137](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/stream.py#L106) | 解码层捕获所有 `Exception`，程序错误也被当成畸形帧丢弃。外层重连只拼异常字符串。 | 预期解析错误统一为 `StreamProtocolError`，仅在解码处捕获该类。外层保留连接隔离并用现有日志接口记录意外异常。测试坏帧后可继续、程序错误不被归为坏帧。 |
| R06 · 源码 · [下载入口](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/endpoints/media.py#L65) | 配置禁止负数，但调用参数 `max_bytes=-1` 关闭限制；`chunk_size` 未要求正数。 | 两种下载入口均拒绝负上限和非正分块。内存下载 `None` 使用配置，`0` 不限；保留[落盘默认值 0](03-robot-endpoints.md)。覆盖直接 `call_api`。 |
| R07 · 本轮已复现 · [_base.py:51](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/endpoints/_base.py#L51) | `errcode` 为字符串 `"0"` 时抛 `ReplyRejected`，`null` 抛 `TypeError`，`false` 被当作成功。 | 按现有整型契约排除布尔值；畸形值抛 `StreamProtocolError`，合法非零值抛 `ReplyRejected`。验证正常零值及 token 重试码不受影响。 |

### P3：重复实现和规范

| 编号与依据 | 复核结论与验收 |
| --- | --- |
| R08 · [主动发送目标](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/bot.py#L28) | `send_file/send_image → _send_template → send_message` 重复检查目标二选一。上传前要防止无效副作用，端点还面对直接调用和钩子修改；保留这两个边界，共享规则并消除无变化的中间复查。测试无效目标不上传、直接调用仍拒绝。 |
| R09 · [message](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/endpoints/message.py#L29)、[card](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/endpoints/card.py#L23)、[robot](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/endpoints/robot.py#L19) | 三份 `_require_text` 可合并到现有 `_base.py`。参数错误保留 `ValueError`，不要与回执 `require_text` 的 `StreamProtocolError` 混用。 |
| R10 · [响应头](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/media.py#L48)、[附件大小](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/message.py#L301) | 实测 `CONTENT-Length` 可用小写键读取。首个响应取长度与文件名即可，保留逐块累计上限。`Attachment.size` 的 `int(val)` 对普通整数多余，但布尔值需单独确定语义。驱动检查也承担类型收窄，不能仅因初始化检查过就直接删除。 |
| R11 · [源码目录](https://github.com/jhupo/adapter-ding/tree/v0.4.1/nonebot/adapters/dingtalk/) | 上轮扫描 21 个 Python 文件含汉字，并非 21 个文件全部内容违规。英文要求适用于代码、注释、Docstring；保留协议文本、中文测试样本和中文设计文档。面向用户的文案与开发者异常分开处理，不据此引入新依赖。 |
| R12 · [pyproject.toml:49](https://github.com/jhupo/adapter-ding/blob/v0.4.1/pyproject.toml#L49)、[CI](../.github/workflows/ruff.yml) | 项目行宽 88，规范 120；上轮按 120 检查有 25 个文件需格式化、11 个无需改动。配置与纯格式化独立处理，避免混入功能改动。 |
| R13 · [Bot](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/bot.py#L373)、[媒体处理](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/media.py)、[端点](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/endpoints/media.py) | 不将文件长度或模块数量当作缺陷。以 R04、N03 为准，只收拢文件读取和元数据推导；Bot 保留公开签名，端点保留鉴权、回退及调用参数处理。无需新增管理器或抽象层。 |

## 4. 修复顺序与验证边界

1. **先保护消息和文件。** 在 [test_message_segments.py](https://github.com/jhupo/adapter-ding/blob/v0.4.1/tests/test_message_segments.py)、[test_endpoints_message.py](https://github.com/jhupo/adapter-ding/blob/v0.4.1/tests/test_endpoints_message.py)、[test_endpoints_media.py](https://github.com/jhupo/adapter-ding/blob/v0.4.1/tests/test_endpoints_media.py) 补 R01、R02、N01、N02 的回归用例，验证最终请求体、请求次数和已有文件内容，而不只是返回类型。
2. **再处理资源与错误。** R03–R07、N03–N05 按各自入口验证。Stream 与回调另看 [test_stream_client.py](https://github.com/jhupo/adapter-ding/blob/v0.4.1/tests/test_stream_client.py)、[test_events.py](https://github.com/jhupo/adapter-ding/blob/v0.4.1/tests/test_events.py)。不要在修复时改变 ACK 时序、公开方法签名或上传 token 回退次数。
3. **最后收拢重复。** R08–R10、R13、N06–N07 仅在触及相关路径时合并。若改消息构造，补直接 `Bot.send`、`Matcher.send`、模板格式说明符、原消息不被追加提及的测试。R11–R12 单独处理。

**验证记录：** 上轮在同一提交运行 pytest，85 项通过；Ruff 按 120 列 lint 通过，格式差异见 R12。本轮只读对照本地框架源码，并做了表中标明的离线调用、模板和响应头验证。未连接钉钉，未做真实驱动网络联调，未修改业务代码或测试。离线复现不是已提交的回归测试。

**本地环境备注：** `pyproject.toml` 为 0.4.1，但本地 `.venv` 的适配器可编辑安装元数据仍标为 0.3.2，源码链接指向本工作区。[握手 UA](https://github.com/jhupo/adapter-ding/blob/v0.4.1/nonebot/adapters/dingtalk/internal/protocol.py#L21) 从安装元数据取版本。联调前应核对安装状态，不应把该环境差异认定为发布包缺陷，也不应在源码中硬编码版本。
