#!/usr/bin/env node
/**
 * 把下载好的 dist/sources/*.json 重新打包成一份可自托管的提示词注册表。
 *
 *   prompt-registry/
 *     index.json             清单（schemaVersion 1，含各源 count / path / sha256）
 *     prompts.json           7 源合并全量（id 已按源加前缀，避免跨源撞 id）
 *     prompts-deduped.json   按 prompt 正文去重后的版本，mergedFrom 记录同文来源
 *     sources/*.json        原始分源文件
 *
 * 用法：node build-prompt-registry.mjs <sourcesDir> <outDir> <generatedAt ISO>
 */
import { createHash } from "node:crypto";
import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";

const RAW_BASE = "https://raw.githubusercontent.com/yukkcat/image-prompts/main/dist/sources/";

function text(value) {
    return typeof value === "string" || typeof value === "number" ? String(value) : "";
}

function list(value) {
    return Array.isArray(value) ? value.map(text).map((item) => item.trim()).filter(Boolean) : [];
}

function absolute(base, value) {
    const raw = text(value).trim();
    if (!raw) return "";
    try {
        return new URL(raw, base).toString();
    } catch {
        return raw;
    }
}

function normalize(record, source, base) {
    const title = text(record.title).trim();
    const prompt = text(record.prompt).trim();
    if (!title || !prompt) return undefined;
    const references = list(record.referenceImageUrls).map((url) => absolute(base, url));
    const coverUrl = absolute(base, record.coverUrl) || references[0] || "";
    const originId = text(record.id).trim() || "";
    return {
        id: originId ? `${source.id}-${originId}` : `${source.id}-item`,
        sourceId: source.id,
        sourceName: source.name,
        title,
        prompt,
        description: text(record.description),
        coverUrl,
        referenceImageUrls: references,
        tags: list(record.tags),
        preview: text(record.preview),
        createdAt: text(record.createdAt),
        updatedAt: text(record.updatedAt),
        author: text(record.author) || undefined,
        sourceUrl: absolute(base, record.sourceUrl) || undefined,
        imageMode: text(record.imageMode) || undefined,
        imageModel: text(record.imageModel) || undefined,
        imageSize: text(record.imageSize) || undefined,
        imageCount: Number.isFinite(Number(record.imageCount)) && Number(record.imageCount) > 0 ? Number(record.imageCount) : undefined,
    };
}

async function main() {
    const [sourcesDir, outDir, generatedAt] = process.argv.slice(2);
    if (!sourcesDir || !outDir) {
        console.error("usage: node build-prompt-registry.mjs <sourcesDir> <outDir> [generatedAt]");
        process.exit(2);
    }
    const manifestPath = path.join(sourcesDir, "..", "manifest.json");
    let upstream = new Map();
    const manifestRaw = await readFile(manifestPath, "utf8").catch(() => "");
    if (manifestRaw) {
        const manifest = JSON.parse(manifestRaw);
        upstream = new Map((manifest.sources ?? []).map((item) => [item.id, item]));
    }

    const files = (await readdir(sourcesDir)).filter((name) => name.endsWith(".json")).sort();
    const sources = [];
    const merged = [];
    for (const file of files) {
        const id = file.replace(/\.json$/u, "");
        const base = RAW_BASE + file;
        const bytes = await readFile(path.join(sourcesDir, file));
        const data = JSON.parse(bytes.toString("utf8"));
        if (!Array.isArray(data)) throw new Error(`${file} root is not an array`);
        const meta = upstream.get(id) ?? {};
        const items = [];
        for (const record of data) {
            const normalized = normalize(record ?? {}, { id, name: meta.name ?? id }, base);
            if (normalized) items.push(normalized);
        }
        merged.push(...items);
        sources.push({
            id,
            name: meta.name ?? id,
            homepage: meta.homepage ?? "",
            upstreamUrl: meta.upstreamUrl ?? "",
            count: items.length,
            path: `sources/${file}`,
            sha256: createHash("sha256").update(bytes).digest("hex"),
        });
        await writeFile(path.join(outDir, "sources", file), bytes);
    }

    const seen = new Map();
    const deduped = [];
    for (const item of merged) {
        const key = createHash("sha256").update(item.prompt.replace(/\s+/gu, " ").trim()).digest("hex");
        const existing = seen.get(key);
        if (existing) {
            if (!existing.mergedFrom.includes(item.sourceName)) existing.mergedFrom.push(item.sourceName);
            continue;
        }
        const copy = { ...item, mergedFrom: [item.sourceName] };
        seen.set(key, copy);
        deduped.push(copy);
    }

    const index = {
        schemaVersion: 1,
        generatedAt: generatedAt ?? new Date().toISOString(),
        total: merged.length,
        uniqueTotal: deduped.length,
        promptsPath: "prompts.json",
        dedupedPath: "prompts-deduped.json",
        sources,
    };

    await writeFile(path.join(outDir, "index.json"), JSON.stringify(index, null, 2) + "\n");
    await writeFile(path.join(outDir, "prompts.json"), JSON.stringify(merged) + "\n");
    await writeFile(path.join(outDir, "prompts-deduped.json"), JSON.stringify(deduped) + "\n");
    console.log(`sources=${sources.length} total=${merged.length} unique=${deduped.length}`);
}

main();
