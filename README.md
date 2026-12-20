# DeepSeek Export Kit (`deepseek-export-kit`)

零依赖的 **DeepSeek 聊天记录导出包（`.zip` / `conversations.json`）本地体检、格式解析与 Markdown/TXT 批量导出工具**，附带 DeepSeek 两代导出格式（`v3` 与 `classic`）字段规范及 5 份脱敏测试样本。

- **纯 Python 3 标准库**：无需 `pip install`，支持 macOS / Windows / Linux 离线运行，零网络请求。
- **覆盖常见异常包**：原生支持标准 `v3` 导出包、系统自动解压后重打包的多层目录 ZIP、缺失 `manifest.json` 的残缺包、单会话 `.json` 以及旧版 `conversations.json`（`mapping` 树结构）。
- **保留分支与思考链**：自动还原 `current_message_id` / `current_node` 当前激活分支，可选导出全部分支与 DeepSeek-R1 思考过程（`THINK` / `reasoning_content`）。

> 不想跑命令行？
> - 只在本地翻阅、搜原话、查字数或导出 Markdown：直接打开免登录、零上传的 **[鲸续聊本地阅读器](https://jingxuliao.com/viewer/?src=github)**。
> - 旧窗口提示「不再支持超过 7 天不活跃的长对话进行续聊」「当前对话长度已达上限」，或想顺着别人的公开分享链接接着问：可在 **[鲸续聊官网（jingxuliao.com）](https://jingxuliao.com/?src=github)** 或 **[分享链接在线预览器](https://jingxuliao.com/tools/share-continue/?src=github)** 先免登录预览，再无缝续聊。

---

## 快速开始

环境要求：Python `>= 3.9`（仅使用标准库）。

### 1. 体检导出包或 JSON（`inspect`）

检查文件真身（识别把邮件下载网页误存为 `.zip`、RAR/7z 误改后缀、自动解压重打包等问题），统计会话数、轮数、总字数、思考字数、分支数与附件数：

```bash
python3 deepseek_export_kit.py inspect fixtures/01-original-v3.zip
```

也可以一次检查多个包或散装 JSON，并输出机器可读 JSON：

```bash
python3 deepseek_export_kit.py inspect fixtures/* --json
```

### 2. 批量导出为 Markdown 或 TXT（`export`）

默认按每条会话的当前激活分支导出为 `.md`（含思考过程折叠块与时间信息）：

```bash
python3 deepseek_export_kit.py export fixtures/01-original-v3.zip --out ./exported-md
```

常用参数：

| 参数 | 说明 |
| --- | --- |
| `--out <dir>` | 输出目录（必填，自动创建，文件名做安全清洗） |
| `--format md\|txt` | 输出格式，默认 `md` |
| `--all-branches` | 导出同一会话内的所有改写/重新生成分支（默认仅导出当前激活主线） |
| `--no-thinking` | 导出时省略 DeepSeek-R1 思考过程（默认保留） |

---

## DeepSeek 导出聊天记录有哪几种格式？

DeepSeek 官方导出与历史备份在市面上主要存在两代 JSON 结构，这也是很多脚本和旧版工具导入报错的根源（完整字段定义见 [`docs/format-spec.md`](docs/format-spec.md)）：

| 维度 | `v3` 分片归档格式（当前主流） | `classic` 映射树格式（旧版 `conversations.json`） |
| --- | --- | --- |
| 顶层入口 | `manifest.json`（`export_format_version: 3`）+ `chat_session_index.json` | 单个 `conversations.json` 数组 |
| 会话存储位置 | `chat_sessions/<session_id>.json` 独立文件 | 全部内联在 `conversations.json` 顶层数组中 |
| 消息组织结构 | `messages[]` 数组，通过 `id` 与 `parent_id` 串成树，`current_message_id` 指向当前叶子节点 | `mapping` 字典（`{ "<node_id>": { parent, children, message } }`），`current_node` 指向当前叶子节点 |
| 正文与思考字段 | `fragments[]` 分片：`REQUEST`（提问）、`THINK`（思考链与 `elapsed_secs`）、`RESPONSE`（回答）、`FILE`（附件） | `message.content`（字符串或 `parts[]`）+ `message.reasoning_content` |
| 图片与附件目录 | `chat_sessions/<session_id>_files/<file_id>_<file_name>` | 仅保留附件元数据或同包相对路径 |

---

## 仓库内置的 5 份脱敏测试样本（`fixtures/`）

所有样本均基于虚构短篇《灯塔与车站》构造，不含任何真实用户数据，可直接用于验证你的解析脚本或导入器兼容性：

| 样本文件 | 模拟的真实场景 | 标准严格校验器 | `deepseek-export-kit` / 鲸续聊万能导入 |
| --- | --- | --- | --- |
| `fixtures/01-original-v3.zip` | DeepSeek 邮件下载未解压的原始 `v3` ZIP（含分支、思考块与 1×1 PNG 附件） | 通过 | 通过 |
| `fixtures/02-repacked-parent-folder.zip` | macOS Safari / iPhone「文件」自动解压后，用户右键文件夹重新压缩（多套一层父目录与 `__MACOSX`） | 常见报错：找不到根 `manifest.json` | 自动剥离外层目录并恢复图片 |
| `fixtures/03-missing-manifest.zip` | 解压后只选中 `chat_sessions/` 重新打包，丢失 `manifest.json` | 常见报错：非标准导出包 | 按会话 JSON 结构自动识别 |
| `fixtures/04-single-session-v3.json` | 用户解压后直接点选单条 `chat_sessions/demo.json` | 常见报错：只接受 `.zip` | 直接解析单会话与分支 |
| `fixtures/05-classic-conversations.json` | 早期导出的 `conversations.json`（`mapping` 节点树 + `reasoning_content`） | 常见报错：缺少 `messages[]` | 自动将 `mapping` 树还原为主线与分支 |

运行全部回归测试：

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```

---

## DeepSeek 旧对话常见问题排查速查表

| 遇到的现象 / 报错 | 真实原因 | 推荐处理方式 |
| --- | --- | --- |
| **「不再支持超过 7 天不活跃的长对话进行续聊」** | 原网页窗口对久未活跃的长会话停止原地追问，但历史内容仍在 | 单条对话：复制公开分享链接到 [分享链接预览器](https://jingxuliao.com/tools/share-continue/?src=github) 直接接着聊；多条对话：在 DeepSeek 导出数据后整包迁移（详见[7 天不活跃续聊指南](https://jingxuliao.com/guides/deepseek-chat-read-only/?src=github)） |
| **「当前对话长度已达上限，请开启新对话」** | 单窗口累计上下文触顶，继续原地追加被拒 | 用分享链接或导出包迁出上下文后，在支持长对话滑动窗口/摘要衔接的环境继续（详见[长度上限续聊指南](https://jingxuliao.com/guides/deepseek-limit-continue/?src=github)） |
| **别人的 DeepSeek 分享链接只有文字、没有「继续对话」按钮** | 官方分享页目前主要面向只读展示 | 把分享链接贴进 [鲸续聊首页](https://jingxuliao.com/?src=github) 先免登录核对最后一轮内容，再决定是否接着往下问 |
| **导入 `.zip` 提示「非有效压缩包」或 `HTML_NOT_ARCHIVE`** | 在手机邮箱/微信内点下载时，存下来的是登录跳转网页而非真正的 ZIP，或系统自动解压后选错了文件 | 先跑 `python3 deepseek_export_kit.py inspect <文件>` 看诊断码；手机找回原包见[iPhone/安卓找回导出 ZIP 指南](https://jingxuliao.com/guides/deepseek-zip-mobile/?src=github) |
| **双击 `conversations.json` 全是挤在一行的代码** | JSON 是机器交换格式，含转义换行与树状节点 ID | 离线批量转可读文档用本仓库 `export` 命令；在浏览器里按气泡翻阅和搜索原话用[本地阅读器](https://jingxuliao.com/viewer/?src=github)（详见[`conversations.json` 打开指南](https://jingxuliao.com/guides/open-conversations-json/?src=github)） |

---

## 4 种后续阅读与续聊方案客观对比

如果你的目标不只是把记录转成静态 Markdown，还要**接着原来的上下文继续对话**，不同技术路线的边界如下：

| 方案 | 适合干什么 | 是否需要自备 API Key | 能否直接吃分享链接 / 导出 ZIP | 局限与成本注意 |
| --- | --- | --- | --- | --- |
| **本仓库 `deepseek-export-kit`** | 开发者离线体检、批量把备份归档进 Obsidian / Notion / 本地库 | 不需要 | 支持本地 `.zip` 与 `.json`（不支持分享链接） | 纯静态导出工具，不提供在线对话能力 |
| **[鲸续聊本地阅读器](https://jingxuliao.com/viewer/?src=github)** | 免登录在浏览器里翻阅旧记录、全文搜关键词、看年度字数统计、导 TXT/MD | 不需要 | 支持本地 `.zip` 与 `.json`（纯浏览器内存解析，零上传） | 只读阅读与导出；需转入工作区登录后才能继续提问 |
| **[鲸续聊（jingxuliao.com）](https://jingxuliao.com/?src=github)** | 单条分享链接直接续聊、多份新旧导出包去重合并、跨手机电脑增量同步 | 不需要 | 原生支持公开分享链接、原始/重打包 ZIP、`conversations.json` 与多选 JSON | 预览分享链接与本地阅读免费；持续云端对话按量扣积分或用月卡（新号送体验积分） |
| **通用 API 客户端（Chatbox / Cherry Studio 等）** | 已有各家 API Key、习惯在桌面端多模型切换的高阶玩家 | **需要**自己注册并充值 API Key | 不支持直读 DeepSeek 分享链接或原始导出 ZIP，需先手动转成文本再粘贴 | 超长历史每轮全量重发时，若间隔超时未命中 KV 缓存，输入 Token 费用会随轮数线性累加（可用[长对话费用计算器](https://jingxuliao.com/tools/deepseek-cost-calculator/?src=github)测算） |

更多实测细节可参考公开横评：[4 种 DeepSeek 续聊方案对比](https://jingxuliao.com/vs/deepseek-continue-tools/?src=github) · [续聊 vs 鲸续聊功能与计费对比](https://jingxuliao.com/vs/xuliao/?src=github) · [数据存储边界与隐私核查](https://jingxuliao.com/vs/privacy-and-storage/?src=github)。

---

## 许可证与声明

- 代码与脱敏测试样本采用 [MIT License](LICENSE) 开源。
- 本项目与「鲸续聊」均为独立工具，与 DeepSeek（深度求索）官方无隶属或背书关系。请在遵守相关平台服务条款与个人数据隐私边界的前提下管理自己的导出记录。
