# KKApps 应用清单 v1

最小包需要 `app.yaml` 和静态 HTML 入口。应用包目录名必须等于清单 ID。

```text
local.focus-timer/
├── app.yaml
├── icon.png       # 可选
├── README.md      # 可选
└── web/
    ├── index.html
    └── assets/    # 可选
```

```yaml
manifest_version: 1
id: local.focus-timer
name: 专注计时器
version: 1.0.0
description: 在浏览器里运行的专注计时器。
category: productivity
icon: icon.png
runtime: web-static
web:
  root: web
  entry: index.html
```

- 可选字段为 `description`、`category`、`icon`。分类缺省为「其他」。图标支持 PNG 或 WebP，路径相对于包目录。名称、版本和其他文本字段使用字符串。
- `id` 使用两段或以上的小写字母与数字段，以点分隔，段内可用连字符，例如 `local.focus-timer`。ID 最长 128 字符，应用升级沿用原 ID。版本使用 SemVer。
- `web.root` 相对于包目录，`web.entry` 相对于 `web.root`，入口扩展名为 `.html`。所有路径使用正斜杠，禁止绝对路径、空段、点段、隐藏路径、符号链接和特殊文件。
- 清单为 UTF-8 YAML，最大 32 KiB。未知或重复字段、YAML 别名均会被拒绝。名称最多 100 字符，描述最多 500 字符，分类最多 50 字符。
- 只公开 `web.root` 内的发布文件和单独声明的图标。将编译后的 JS、CSS、字体和数据与应用一起打包。资源使用相对路径，单页应用用 hash 路由。前端构建工具需要配置相对基路径，例如 Vite 的 `base: './'`。
- 浏览器容器启用脚本，使用隔离源。应用可以加载包内资源，包括 ES modules、本地数据与 WebAssembly。kkbot 提供兼容 `localStorage` 的存储，每个应用 ID 有 5 MiB 配额，数据随应用升级保留。广场和同一应用的侧栏预览共享数据，写入异步持久化，其他已打开的标签页在重新加载后读取最新数据。存储不支持原生 `storage` 跨标签页事件。外部资源加载、弹窗、顶层跳转、直连宿主 API、IndexedDB 和其他依赖同源的浏览器存储不属于 v1 能力。用户可通过文件选择控件选择要处理的文件。采用 JS 处理表单交互，表单不能直接提交网络请求。
- 不把密钥、用户个人信息、开发环境配置或无关源码放入发布目录。预览和测试使用合成数据。
