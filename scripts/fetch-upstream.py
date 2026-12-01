#!/usr/bin/env python3
"""拉取上游 7 个提示词源（yukkcat/image-prompts 的 dist/），供后续重新打包。

上游每次重新生成都会改 dist/manifest.json 的 generatedAt / registryHash，
所以先比 manifest 就知道有没有出新玩法，不必盲拉。

用法：
  python scripts/fetch-upstream.py --check     # 只看有没有更新
  python scripts/fetch-upstream.py             # 有更新就下载到 upstream/
  python scripts/fetch-upstream.py --force     # 强制重下
"""
import argparse
import hashlib
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE = "https://raw.githubusercontent.com/yukkcat/image-prompts/main/dist"
DEFAULT_OUT = ROOT / "upstream"
DEFAULT_PROXY = "http://127.0.0.1:7897"
UA = "Mozilla/5.0 dsh-images-registry-sync/1.0"


def opener_for(proxy, no_proxy):
    handlers = []
    if not no_proxy and proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener(*handlers).open


def get(op, url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with op(req, timeout=timeout) as resp:
        return resp.read()


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--proxy", default=os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or DEFAULT_PROXY)
    ap.add_argument("--no-proxy", action="store_true")
    ap.add_argument("--check", action="store_true", help="只比较 manifest，不下载")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    op = opener_for(args.proxy, args.no_proxy)
    out = Path(args.out)
    saved = read_json(out / "manifest.json") or {}
    local_index = read_json(ROOT / "index.json") or {}

    manifest = json.loads(get(op, f"{args.base}/manifest.json").decode("utf-8"))
    upstream_sources = manifest.get("sources") or []
    print(f"[upstream] generatedAt {manifest.get('generatedAt')}  total {manifest.get('total')}  sources {len(upstream_sources)}")

    changed = args.force or manifest.get("generatedAt") != saved.get("generatedAt") or manifest.get("registryHash") != saved.get("registryHash")
    if args.check:
        print(f"[upstream] {'有更新' if changed else '无更新'}")
        if changed:
            old_total = (saved.get("total") or 0)
            print(f"[upstream] 上游总数 {old_total} → {manifest.get('total')}（{manifest.get('total', 0) - old_total:+d}）")
            for s in upstream_sources:
                print(f"  {s['id']:34} {s.get('count')}")
        return 0

    (out / "sources").mkdir(parents=True, exist_ok=True)
    if not changed and not args.force:
        print("[upstream] 与本地上次同步的一致，跳过下载（--force 可强制）")
        return 0

    total = 0
    errors = []
    for s in upstream_sources:
        sid = s["id"]
        path = s.get("path") or f"sources/{sid}.json"
        url = f"{args.base}/{urllib.parse.quote(path)}"
        try:
            raw = get(op, url)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, list):
                raise ValueError("根节点不是数组")
            expect = s.get("count")
            if isinstance(expect, int) and expect != len(data):
                raise ValueError(f"count 不一致：manifest {expect} / 实际 {len(data)}")
            if s.get("sha256"):
                got = hashlib.sha256(raw).hexdigest()
                if got != s["sha256"]:
                    raise ValueError(f"sha256 不一致：{got[:12]}… != {s['sha256'][:12]}…")
            target = out / "sources" / f"{sid}.json"
            target.write_bytes(raw)
            total += len(data)
            print(f"  ✓ {sid:34} {len(data):5d} 条  {(len(raw) / 1024):7.1f} KB")
        except Exception as err:  # noqa: BLE001
            errors.append((sid, str(err)[:100]))
            print(f"  ✗ {sid:34} {str(err)[:100]}")

    if errors:
        print(f"[upstream] {len(errors)} 个源失败，未写入 manifest；修好网络后重跑")
        return 1

    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    old = {s["id"]: s.get("count") for s in (local_index.get("sources") or [])}
    new = {s["id"]: s.get("count") for s in upstream_sources}
    for sid, cnt in new.items():
        prev = old.get(sid)
        if prev is None:
            print(f"[upstream] 新源 {sid}: {cnt} 条")
        elif prev != cnt:
            print(f"[upstream] {sid}: {prev} → {cnt} ({cnt - prev:+d})")
    for sid in old:
        if sid not in new:
            print(f"[upstream] 上游已移除源 {sid}（本地 sources/{sid}.json 会在下次打包后消失）")
    print(f"[upstream] 已写入 {out}，合计 {total} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
