# DeepSeek 聊天记录导出格式技术规范（`v3` & `classic`）

本文档整理了 DeepSeek 导出包在实际解析中遇到的两代目录与 JSON 结构规范，以及用户跨设备下载/解压后常见的非标变体，供编写备份转换器、知识库导入脚本的开发者参考。

---

## 1. `v3` 分片归档格式（`export_format_version: 3`）

### 1.1 标准 ZIP 目录树

```text
deepseek-export.zip
├── manifest.json
├── chat_session_index.json
└── chat_sessions/
    ├── <session_id>.json
    └── <session_id>_files/
        └── <file_id>_<file_name>
```

### 1.2 `manifest.json`

```json
{
  "export_format_version": 3
}
```

### 1.3 `chat_session_index.json`

会话摘要数组，可用于快速列出标题和消息总数，但**完整分支与正文以 `chat_sessions/<session_id>.json` 为准**：

```json
[
  {
    "id": "demo",
    "title": "灯塔与车站",
    "pinned": false,
    "inserted_at": "2026-11-18T00:00:00Z",
    "updated_at": "2026-11-18T00:00:00Z",
    "message_count": 3
  }
]
```

### 1.4 `chat_sessions/<session_id>.json`

单个会话采用**带父指针的扁平消息数组**表达对话树（重新生成或修改提问会产生同父节点的兄弟分支）：

```json
{
  "id": "demo",
  "title": "灯塔与车站",
  "pinned": false,
  "inserted_at": "2026-11-18T00:00:00Z",
  "updated_at": "2026-11-18T00:00:00Z",
  "current_message_id": 2,
  "messages": [
    {
      "id": 1,
      "parent_id": null,
      "role": "USER",
      "status": "FINISHED",
      "thinking_enabled": false,
      "search_enabled": false,
      "accumulated_token_usage": 0,
      "inserted_at": "2026-11-18T00:00:00Z",
      "fragments": [
        { "type": "REQUEST", "content": "给小说选一个开场。" },
        {
          "type": "FILE",
          "files": [
            {
              "id": "img",
              "file_name": "pixel.png",
              "file_size": 68,
              "export_path": "chat_sessions/demo_files/img_pixel.png"
            }
          ]
        }
      ]
    },
    {
      "id": 2,
      "parent_id": 1,
      "role": "ASSISTANT",
      "status": "FINISHED",
      "thinking_enabled": true,
      "search_enabled": false,
      "accumulated_token_usage": 128,
      "inserted_at": "2026-11-18T00:00:10Z",
      "fragments": [
        { "type": "THINK", "content": "比较两种空间意象的叙事张力。", "elapsed_secs": 4 },
        { "type": "RESPONSE", "content": "先从潮湿的旧车站写起，列车晚点三分钟。" }
      ]
    }
  ]
}
```

关键解析规则：
1. **ID 类型兼容**：`id`、`parent_id`、`current_message_id` 可能是整数或字符串，解析时建议统一归一化为字符串（`null` 除外）。
2. **主线还原算法**：从 `current_message_id` 沿 `parent_id` 向上回溯至根节点（设防环集合 `visited`），再反转路径即可得到用户最后停留的当前激活分支；若 `current_message_id` 缺失，回退到深度/顺序最后的可见叶子节点。
3. **分片类型（`fragments[].type`）**：
   - `REQUEST`：用户提问正文。
   - `THINK`：深度思考（R1）推理过程，可选带 `elapsed_secs`（耗时秒数）。
   - `RESPONSE` / `TEMPLATE_RESPONSE`：模型最终回答正文。
   - `FILE`：携带 `files[]` 数组，内含 `id`、`file_name`、`file_size` 及可选 `export_path`。

---

## 2. `classic` 经典映射树格式（`conversations.json`）

早期导出及部分第三方兼容工具使用与类 OpenAI 导出相近的 `mapping` 节点字典：

```json
[
  {
    "id": "classic-demo",
    "title": "灯塔与车站（经典格式）",
    "create_time": 1763424000,
    "update_time": 1763424060,
    "current_node": "node-3",
    "mapping": {
      "root": {
        "id": "root",
        "parent": null,
        "children": ["node-1"],
        "message": null
      },
      "node-1": {
        "id": "node-1",
        "parent": "root",
        "children": ["node-2", "node-3"],
        "message": {
          "id": "node-1",
          "author": { "role": "user" },
          "create_time": 1763424005,
          "content": { "parts": ["给小说选一个开场。"] }
        }
      },
      "node-3": {
        "id": "node-3",
        "parent": "node-1",
        "children": [],
        "message": {
          "id": "node-3",
          "author": { "role": "assistant" },
          "create_time": 1763424020,
          "reasoning_content": "改用海边灯塔意象，突出孤立感。",
          "content": { "parts": ["雾停在灯塔第三级台阶，守塔人合上了旧怀表。"] }
        }
      }
    }
  }
]
```

关键解析规则：
1. **虚拟根节点跳过**：`mapping` 的根或 `system` 节点常出现 `message: null` 或无可见 `user`/`assistant` 角色，构造可见消息树时需向上穿透到最近的可见祖先节点。
2. **时间戳单位**：`create_time` / `update_time` 常为 Unix 秒级浮点数或整数（`< 1e12`），而 `v3` 的 `inserted_at` 常为 ISO-8601 字符串，解析器应同时兼容秒级时间戳、毫秒级时间戳与 ISO 字符串。
3. **正文提取**：`message.content` 既可能是直接字符串，也可能是 `{ "parts": ["..."] }`。

---

## 3. 真实用户环境中最常见的 4 类非标文件变体

在线上实际排障中（参考[四种导出文件兼容性实测](https://jingxuliao.com/guides/deepseek-zip-import-error/?src=github)），超过一半的导入报错并非数据损坏，而是客户端环境改变了包壳结构：

1. **自动解压后重打包（多层父目录 + `__MACOSX`）**：macOS Safari 开启「下载后打开安全文件」或用户在 iPhone「文件」App 点击 `.zip` 自动解压成文件夹，随后用户对文件夹二次压缩，导致 `manifest.json` 变成 `folder/manifest.json`，并混入 `__MACOSX/._*` 与 `.DS_Store`。解析器应当忽略系统元数据文件，并按相对路径后缀定位每个归档根目录。
2. **缺失 `manifest.json` 或仅剩散装 JSON**：用户进入解压后的目录只全选了 `.json` 文件或 `chat_sessions/` 子目录打包。解析器不应把 `manifest.json` 当作硬前置条件，检测到合法 `messages[]` 或 `mapping` 即可恢复会话。
3. **Windows 国产压缩软件重打包产生 GBK 文件名**：ZIP 条目未设置 UTF-8 标志位（Bit 11），Python `zipfile` 默认按 `cp437` 解码中文路径会乱码，需检测 Bit 11 并在未置位时优先尝试 `utf-8` 回退 `gb18030` 解码文件名。
4. **把邮件跳转 HTML 网页误存为 `.zip`**：部分手机内置浏览器拦截邮箱里的下载链接，把未登录提示页保存成了 `.html` 甚至 `.zip` 后缀。读取前 512 字节检查 `<!doctype html` / `<html` 魔数即可第一时间给出明确提示。
