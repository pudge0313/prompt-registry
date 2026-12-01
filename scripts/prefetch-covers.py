#!/usr/bin/env python3
"""预下载 DSH Images 玩法库的封面，写进插件自己的封面缓存。

为什么慢：玩法库每张卡片都请求 /__dsh_images/cover/<ref>，插件在没有缓存时
才去远端下载（单张 20 秒超时）。1416 条里大量封面在 GitHub / Twitter 图床，
国内直连基本拉不动，于是卡片一直是空白。

这个脚本把封面一次性下回来、缩成 640px 的 webp，按插件的命名规则放进
  ~/.dsh/cache/images/recipes/cache/<sourceKey>-covers/<id>-<sha1(cover)[:8]>.<ext>
之后打开页面只读本地文件，不再等网络。

取图策略（按 host 自动选择）：
  raw.githubusercontent.com / cms-assets.youmind.com / cdn.imgedify.com …  直连
  cdn.jsdelivr.net        → 改写回 raw.githubusercontent.com 再取
  camo.githubusercontent.com → 解开十六进制拿到原图地址
  pbs.twimg.com / github.com / linux.do / 其它被墙或 403 的 → 走 images.weserv.nl 中转
  仍失败 → 跳过（页面显示占位）

用法：
  python scripts/prefetch-covers.py                 # 全量补齐
  python scripts/prefetch-covers.py --limit 30      # 试跑
  python scripts/prefetch-covers.py --no-proxy      # 不走本机代理
"""
import argparse
import concurrent.futures as futures
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_INDEX = Path(__file__).resolve().parent.parent / "recipes" / "index.json"
DEFAULT_SOURCE = "https://gitee.com/wu-shaochen/prompt-registry/raw/master/recipes/index.json"
DEFAULT_CACHE = Path(os.path.expanduser("~")) / ".dsh" / "cache" / "images" / "recipes" / "cache"
DEFAULT_PROXY = "http://127.0.0.1:7897"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) dsh-images-cover-prefetch/1.0"

# 直连可用的图床；其余一律走 weserv
DIRECT_HOSTS = {
    "raw.githubusercontent.com",
    "cms-assets.youmind.com",
    "cdn.imgedify.com",
    "storage.googleapis.com",
}
WESERV = "https://images.weserv.nl/?url={url}&w={w}&output=webp&q={q}&l=9"


def source_key(url: str) -> str:
    return "s" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]


def cover_stem(recipe_id: str, cover: str) -> str:
    return f"{recipe_id}-{hashlib.sha1(cover.encode('utf-8')).hexdigest()[:8]}"


def sniff(data: bytes):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return None


def shrink(data: bytes, width: int, quality: int):
    """缩到 <=width 像素的 webp；PIL 不可用或失败时返回 None。"""
    try:
        from PIL import Image
    except Exception:
        return None
    try:
        img = Image.open(io.BytesIO(data))
        if getattr(img, "is_animated", False):
            img.seek(0)
        img = img.convert("RGB")
        if img.width > width:
            img = img.resize((width, max(1, round(img.height * width / img.width))), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "WEBP", quality=quality, method=4)
        return buf.getvalue()
    except Exception:
        return None


def decode_camo(url: str):
    """camo.githubusercontent.com/<digest>/<hex> → 原始地址。"""
    tail = url.rsplit("/", 1)[-1]
    if len(tail) % 2 == 0 and re.fullmatch(r"[0-9a-f]+", tail):
        try:
            out = bytes.fromhex(tail).decode("utf-8")
            if out.startswith("http"):
                return out
        except Exception:
            return None
    return None


def jsdelivr_to_raw(url: str):
    m = re.match(r"https://cdn\.jsdelivr\.net/gh/([^/]+)/([^/]+)@([^/]+)/(.*)", url)
    if not m:
        return None
    owner, repo, ref, path = m.groups()
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"


def candidates(url: str, width: int, quality: int):
    """按优先级给出取图地址。"""
    out = []
    host = urllib.parse.urlparse(url).netloc.lower()
    if host == "camo.githubusercontent.com":
        orig = decode_camo(url)
        if orig:
            out.append(("weserv", WESERV.format(url=urllib.parse.quote(orig, safe=""), w=width, q=quality)))
        out.append(("direct", url))
    elif host == "cdn.jsdelivr.net":
        raw = jsdelivr_to_raw(url)
        if raw:
            out.append(("direct", raw))
        out.append(("weserv", WESERV.format(url=urllib.parse.quote(url, safe=""), w=width, q=quality)))
    elif host in DIRECT_HOSTS:
        out.append(("direct", url))
        out.append(("weserv", WESERV.format(url=urllib.parse.quote(url, safe=""), w=width, q=quality)))
    else:
        out.append(("weserv", WESERV.format(url=urllib.parse.quote(url, safe=""), w=width, q=quality)))
        out.append(("direct", url))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", default=str(DEFAULT_INDEX))
    ap.add_argument("--source", default=DEFAULT_SOURCE, help="索引的线上地址，用于算 sourceKey")
    ap.add_argument("--cache-dir", default=str(DEFAULT_CACHE))
    ap.add_argument("--proxy", default=os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or DEFAULT_PROXY)
    ap.add_argument("--no-proxy", action="store_true")
    ap.add_argument("--concurrency", type=int, default=10)
    ap.add_argument("--width", type=int, default=640, help="缩略图宽度上限，0 表示保留原图")
    ap.add_argument("--quality", type=int, default=72)
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--offset", type=int, default=0)
    args = ap.parse_args()

    index = json.loads(Path(args.index).read_text(encoding="utf-8"))
    recipes = index.get("recipes") or []
    stem_dir = Path(args.cache_dir) / f"{source_key(args.source)}-covers"
    stem_dir.mkdir(parents=True, exist_ok=True)

    handlers = []
    if not args.no_proxy and args.proxy:
        handlers.append(urllib.request.ProxyHandler({"http": args.proxy, "https": args.proxy}))
    opener = urllib.request.build_opener(*handlers).open

    todo = [r for r in recipes if isinstance(r.get("cover"), str) and r["cover"].startswith("https://")]
    if args.offset:
        todo = todo[args.offset:]
    if args.limit:
        todo = todo[: args.limit]
    print(f"[prefetch] source key {source_key(args.source)}")
    print(f"[prefetch] cache {stem_dir}")
    print(f"[prefetch] covers {len(todo)} / recipes {len(recipes)}")

    stats = {"hit": 0, "ok": 0, "fail": 0, "bytes": 0, "skipped": 0}
    failures = []
    done = 0

    def fetch(url: str):
        last = None
        for attempt in range(args.retries + 1):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/*,*/*;q=0.8"})
                with opener(req, timeout=args.timeout) as resp:
                    return resp.read()
            except Exception as err:  # noqa: BLE001
                last = err
                if attempt < args.retries:
                    time.sleep(1.0)
        raise last

    def job(recipe):
        rid = str(recipe.get("id") or "")
        cover = recipe["cover"]
        if not rid:
            return ("skipped", rid, 0, "")
        stem = cover_stem(rid, cover)
        for ext in ("png", "jpg", "webp", "gif"):
            if (stem_dir / f"{stem}.{ext}").exists():
                return ("hit", rid, 0, "")
        errors = []
        for _kind, url in candidates(cover, args.width, args.quality):
            try:
                data = fetch(url)
            except Exception as err:  # noqa: BLE001
                errors.append(str(err)[:60])
                continue
            if sniff(data) is None:
                errors.append("not an image")
                continue
            # weserv 已经转好 webp+尺寸；直连的再自己压一遍
            if args.width and not url.startswith("https://images.weserv.nl"):
                small = shrink(data, args.width, args.quality)
                if small:
                    data = small
            target = stem_dir / f"{stem}.{sniff(data)}"
            tmp = Path(tempfile.mkdtemp()) / "cover"
            tmp.write_bytes(data)
            os.replace(tmp, target)
            return ("ok", rid, len(data), "")
        return ("fail", rid, 0, "; ".join(errors)[:120])

    with futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        for fut in futures.as_completed([pool.submit(job, r) for r in todo]):
            status, rid, size, err = fut.result()
            done += 1
            stats[status] = stats.get(status, 0) + 1
            stats["bytes"] += size
            if err:
                failures.append((rid, err))
            if done % 100 == 0 or done == len(todo):
                print(f"[prefetch] {done}/{len(todo)} ok={stats['ok']} hit={stats['hit']} fail={stats['fail']} {stats['bytes'] / 1024 / 1024:.1f}MB")

    print(f"[prefetch] done: ok={stats['ok']} hit={stats['hit']} fail={stats['fail']} skipped={stats['skipped']} total={stats['bytes'] / 1024 / 1024:.1f}MB")
    for rid, err in failures[:20]:
        print(f"  ✗ {rid}: {err}")
    if stats["fail"] and not stats["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
