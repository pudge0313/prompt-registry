# prompt-registry

把 Infinite_Canvas 的 7 个内置提示词源打包成一份可自托管的注册表，用于在「提示词来源 → 添加」里填写 `仓库地址` 或 `…/index.json`。

## 内容

| 文件 | 说明 |
|---|---|
| `index.json` | 清单。`schemaVersion: 1`，列出 7 个源的 `id / name / homepage / upstreamUrl / count / path / sha256`，另有 `total=1747`、`uniqueTotal=1416`、`promptsPath`、`dedupedPath` |
| `prompts.json` | 7 源合并全量，1747 条；`id` 已加源前缀，跨源不会撞 id |
| `prompts-deduped.json` | 按 prompt 正文（空白归一化 + SHA256）去重，1416 条；每条带 `mergedFrom`，记录同文出现在哪些源（309 组命中） |
| `sources/*.json` | 7 个原始分源文件，未改动，`index.json` 的 `path` 指向它们 |
| `scripts/build-prompt-registry.mjs` | 重新生成整包用的脚本（改源或加源后跑一次） |

字段与运行时一致：`title` / `prompt` 必填，封面取 `coverUrl`，没有则回落到 `referenceImageUrls[0]`；`coverUrl` 和参考图都已转成绝对地址。

## 用法

1. 把整个目录推到自己的仓库（比如 `pudge0313/prompt-registry`），保持 `index.json` 在仓库根目录。
2. 在 Infinite_Canvas 的「提示词来源」里添加：
   - JSON 地址：`https://raw.githubusercontent.com/<owner>/<repo>/main/index.json`
   - 或直接填仓库地址（若你的版本支持自动解析 index.json）
3. 想要单文件、不要重复卡片时，直接把 `prompts-deduped.json` 的地址当源填进去即可（它本身就是一个合法的提示词数组）。

## 注意

- 3 条条目没有封面图（来自 `davidwu-gpt-image2-prompts`），列表里会显示占位。
- `prompts.json` / `prompts-deduped.json` 都遵循“根节点必须是数组”，`index.json` 是清单对象，两者别填错位置。
- 重新生成：

```bash
node scripts/build-prompt-registry.mjs <dist/sources 目录> <输出目录>
```

脚本从同级目录的 `manifest.json` 读取 `name` / `homepage` / `upstreamUrl`，读不到就用 id 兜底。
