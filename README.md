# prompt-registry

把 Infinite_Canvas 的 7 个内置提示词源打包成一份可自托管的注册表。同一份数据提供两种索引，分别给两个不同的消费方用：

- **Infinite_Canvas**：根节点为数组的提示词文件（`prompts.json` / `prompts-deduped.json`）。
- **DSH Images 插件「玩法库 → 社区源」**：根对象为 `{"format":1,"recipes":[…]}` 的 recipe 索引（`recipes/index.json`）。

## 内容

| 文件 | 说明 |
|---|---|
| `index.json` | 提示词包清单。`schemaVersion: 1`，列出 7 个源的 `id / name / homepage / upstreamUrl / count / path / sha256`，另有 `total=1747`、`uniqueTotal=1416`、`promptsPath`、`dedupedPath` |
| `prompts.json` | 7 源合并全量，1747 条；`id` 已加源前缀，跨源不会撞 id |
| `prompts-deduped.json` | 按 prompt 正文（空白归一化 + SHA256）去重，1416 条；每条带 `mergedFrom`，记录同文出现在哪些源（309 组命中） |
| `sources/*.json` | 7 个原始分源文件，未改动，`index.json` 的 `path` 指向它们 |
| `recipes/index.json` | **DSH Images 插件可加载的 recipe 索引**：`format:1` + `title` + `repo` + `updatedAt` + `recipes[]`（1416 条，2.45 MB，上限 5 MB） |
| `scripts/build-prompt-registry.mjs` | 重新生成提示词包用的脚本（改源或加源后跑一次） |
| `scripts/build-recipe-index.mjs` | 由 `prompts-deduped.json` 生成 `recipes/index.json` |

字段与运行时一致：`title` / `prompt` 必填，封面取 `coverUrl`，没有则回落到 `referenceImageUrls[0]`；`coverUrl` 和参考图都已转成绝对地址。

## 更新（上游出新玩法后）

上游每次重新生成都会改 `dist/manifest.json` 的 `generatedAt` / `registryHash`，所以先比 manifest 就能知道有没有新增，不用盲拉。

```powershell
pwsh -File scripts/update.ps1 -Check    # 只看上游有没有更新
pwsh -File scripts/update.ps1           # 下载 + 重建 + 预取新封面，不推送
pwsh -File scripts/update.ps1 -Push     # 推送 Gitee / GitHub
```

链路：`fetch-upstream.py` 拉 manifest 与 7 个源（校验 count / sha256）→ `build-prompt-registry.mjs` 重建 `index.json`、`prompts*.json`、`sources/` → `build-recipe-index.mjs` 重建 `recipes/index.json`（内容没变就不重写）→ `prefetch-covers.py` 只补新增封面。

推送后 DSH 里打开「玩法库 → 订阅源 → 刷新订阅源」，插件就会重新拉索引；不动它的话，非 GitHub 源的过期时间是 7 天。

## 用法

### DSH Images 插件（玩法库）

在「玩法库 → 社区源 → 添加」里填 recipe 索引地址（必须是 `https://`，且根对象含 `recipes` 数组）：

```text
https://gitee.com/wu-shaochen/prompt-registry/raw/master/recipes/index.json
```

GitHub 镜像（国内可能连不上）：

```text
https://raw.githubusercontent.com/pudge0313/prompt-registry/master/recipes/index.json
```

recipe 字段按插件 `lib/recipes.mjs` 的 `normalizeRecipe` 生成：`id`(≤48, kebab-case) / `title{zh,en}` / `summary` / `category` / `tags`(≤6) / `prompt`(≤8000) / `cover`(https) / `author` / `source{url}` / `tested`；`slots` 与 `inputs` 置空。

#### 封面加载慢 / 一片空白

玩法库每张卡片请求 `/__dsh_images/cover/<ref>`，插件没缓存时才去远端取（单张 20 秒超时）。这 1416 条的封面大多在 GitHub / Twitter 图床，国内直连拉不动，所以卡片长时间空白。

跑一次预取，把封面缩成 640px webp 放进插件自己的缓存目录：

```bash
python scripts/prefetch-covers.py            # 全量补齐，已缓存的自动跳过
python scripts/prefetch-covers.py --limit 30 # 先试跑
```

缓存位置 `~/.dsh/cache/images/recipes/cache/<sourceKey>-covers/`，文件名为 `<id>-<sha1(cover)[:8]>.<ext>`，与插件 `coverStem()` 完全一致，放对之后刷新页面即为本地读图。

取图策略：raw.githubusercontent / youmind / imgedify / googleapis 直连；`cdn.jsdelivr.net` 改写回 raw；`camo.githubusercontent.com` 解开十六进制取原图；twimg、github 附件、linux.do 等走 `images.weserv.nl` 中转。仍失败的条目跳过，界面显示占位。

### Infinite_Canvas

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
