# 一键同步上游提示词源 -> 重建注册表 / recipe 索引 -> 预取新封面 -> 推送
#
#   pwsh -File scripts/update.ps1 -Check       # 只看上游有没有新玩法
#   pwsh -File scripts/update.ps1              # 同步 + 重建 + 取封面，不推送
#   pwsh -File scripts/update.ps1 -Push        # 同步 + 推送 Gitee / GitHub
#
# 参数：
#   -Check        只比较上游 manifest，不下载、不重建
#   -Push         完成后提交并推送（Gitee 用环境变量 GITEE_TOKEN，GitHub 走 SSH）
#   -SkipCovers   跳过封面预取（只想要数据时）
#   -NoProxy      直连上游（默认走 http://127.0.0.1:7897）

param(
    [switch]$Check,
    [switch]$Push,
    [switch]$SkipCovers,
    [switch]$NoProxy
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$proxyArg = if ($NoProxy) { '--no-proxy' } else { @() }

function Step($text) { Write-Host "`n=== $text ===" -ForegroundColor Cyan }

Step '1/4 检查上游 manifest'
& python scripts/fetch-upstream.py --check @proxyArg
if ($LASTEXITCODE -ne 0) { throw '上游 manifest 拉取失败，检查网络/代理' }
if ($Check) { return }

Step '2/4 下载上游源文件'
& python scripts/fetch-upstream.py @proxyArg
if ($LASTEXITCODE -ne 0) { throw '源文件下载失败，已中止（未改动本地数据）' }

$rawManifest = Get-Content -LiteralPath 'upstream/manifest.json' -Raw
# 不要用 ConvertFrom-Json：PowerShell 会把 ISO 时间转成 DateTime，再传回 node 就变成美式格式
$generatedAt = [regex]::Match($rawManifest, '"generatedAt"\s*:\s*"([^"]+)"').Groups[1].Value
$upstreamTotal = [regex]::Match($rawManifest, '"total"\s*:\s*(\d+)').Groups[1].Value

Step '3/4 重建注册表与 recipe 索引'
# 清掉旧的 sources，避免上游删源后本地残留
Get-ChildItem -LiteralPath 'sources' -Filter '*.json' -File -ErrorAction SilentlyContinue | Remove-Item -Force
& node scripts/build-prompt-registry.mjs (Join-Path $root 'upstream/sources') $root $generatedAt
if ($LASTEXITCODE -ne 0) { throw 'build-prompt-registry 失败' }
& node scripts/build-recipe-index.mjs
if ($LASTEXITCODE -ne 0) { throw 'build-recipe-index 失败' }

if (-not $SkipCovers) {
    Step '4/4 预取新增封面（已缓存的自动跳过）'
    & python scripts/prefetch-covers.py @proxyArg
    if ($LASTEXITCODE -ne 0) { Write-Warning '封面预取有失败项，不影响数据；可稍后重跑 scripts/prefetch-covers.py' }
}

$recipes = (Get-Content -LiteralPath 'recipes/index.json' -Raw | ConvertFrom-Json).recipes.Count
Write-Host "`n完成：上游 $upstreamTotal 条 / 去重后 $((Get-Content -LiteralPath 'prompts-deduped.json' -Raw | ConvertFrom-Json).Count) 条 / 玩法 $recipes 条" -ForegroundColor Green

if (-not $Push) {
    Write-Host '未推送。确认 diff 后用 -Push 再跑一次，或手动 git push。'
    return
}

Step '提交并推送'
git add -A
git diff --cached --quiet
if ($LASTEXITCODE -eq 0) {
    Write-Host '没有内容变化，跳过提交。'
    return
}
git -c user.name='吴绍辰' -c user.email='342898786@qq.com' commit -m "chore: 同步上游提示词源（$generatedAt，玩法 $recipes 条）"
if ($LASTEXITCODE -ne 0) { throw 'git commit 失败' }

if ($env:GITEE_TOKEN) {
    git push "https://oauth2:$env:GITEE_TOKEN@gitee.com/wu-shaochen/prompt-registry.git" master
} else {
    Write-Warning '未设置 GITEE_TOKEN，尝试用已保存的凭据推送 origin'
    git push origin master
}
git push github master

Write-Host "`n推送完成。DSH 里打开「玩法库 - 订阅源 - 刷新订阅源」即可看到新玩法（否则最长等 7 天自动过期）。" -ForegroundColor Green
