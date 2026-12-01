/**
 * 把 prompts-deduped.json（7 个订阅源合并去重后的提示词）转成 DSH Images 插件
 * 「玩法库 / 社区源」能识别的 recipe index：
 *   { format: 1, title:{zh,en}, repo, updatedAt, recipes:[ ... ] }
 *
 * 用法：node scripts/build-recipe-index.mjs
 * 输出：recipes/index.json（相对仓库根）
 *
 * 生成规则（对齐 @kadaliao/dsh-images/lib/recipes.mjs 的 normalizeRecipe 限制）：
 *   id       <=48，^[a-z0-9][a-z0-9-]{0,47}$，源前缀 + 原 id 的稳定哈希，保证唯一
 *   title    <=60，纯字符串按语言归档
 *   summary  <=240
 *   prompt   <=8000，必填
 *   tags     小写、每个 <=24、最多 6 个
 *   cover    仅 https，<=600
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const SRC = path.join(ROOT, 'prompts-deduped.json');
const OUT = path.join(ROOT, 'recipes', 'index.json');

const LIMITS = { id: 48, title: 60, summary: 240, prompt: 8000, tag: 24, tags: 6, url: 600, author: 80 };
const ID_RE = /^[a-z0-9][a-z0-9-]{0,47}$/;
const CJK_RE = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/;

const str = (v, max) => (typeof v === 'string' ? v.replace(/\r\n?/g, '\n').trim().slice(0, max) : '');
const hash = (s) => crypto.createHash('sha256').update(s).digest('hex').slice(0, 8);
const slugify = (s) =>
    String(s ?? '')
        .toLowerCase()
        .normalize('NFKD')
        .replace(/[\u0300-\u036f]/g, '')
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-+|-+$/g, '')
        .slice(0, 40)
        .replace(/-+$/, '');

const CATEGORIES = ['photo', 'handdrawn', 'editorial', 'infographic', '3d', 'sticker', 'illustration', 'product', 'comic'];
const PHOTO_TAGS = ['摄影', 'photo', 'photograph', 'photoreal', '写实', 'realistic', 'portrait', '人像'];
const HAND_TAGS = ['手绘', 'handdraw', 'sketch', '水彩', 'watercolor', '油画', 'ink'];
const INFO_TAGS = ['信息图', 'infographic', '图表', 'chart', '海报', 'poster', '排版'];
const COMIC_TAGS = ['漫画', 'comic', 'manga', 'anime', '动漫'];
const THREE_D_TAGS = ['3d', '渲染', 'render', 'c4d', 'blender'];
const STICKER_TAGS = ['贴纸', 'sticker', 'emoji', '表情'];
const EDITORIAL_TAGS = ['杂志', 'editorial', '封面', 'cover', '时尚', 'fashion'];
const PRODUCT_TAGS = ['产品', 'product', '商品', '电商'];

function pickCategory(tags) {
    const hit = (list) => tags.some((t) => list.some((k) => t.includes(k)));
    if (hit(STICKER_TAGS)) return 'sticker';
    if (hit(COMIC_TAGS)) return 'comic';
    if (hit(INFO_TAGS)) return 'infographic';
    if (hit(THREE_D_TAGS)) return '3d';
    if (hit(HAND_TAGS)) return 'handdrawn';
    if (hit(PRODUCT_TAGS)) return 'product';
    if (hit(EDITORIAL_TAGS)) return 'editorial';
    if (hit(PHOTO_TAGS)) return 'photo';
    return 'illustration';
}

function cleanTags(raw) {
    const out = [];
    for (const t of Array.isArray(raw) ? raw : []) {
        const s = str(t, LIMITS.tag).toLowerCase();
        if (s === '' || out.includes(s)) continue;
        out.push(s);
        if (out.length >= LIMITS.tags) break;
    }
    return out;
}

function httpsUrl(v) {
    const s = str(v, LIMITS.url);
    if (s === '' || !/^https:\/\//i.test(s)) return '';
    try {
        return new URL(s).href.slice(0, LIMITS.url);
    } catch {
        return '';
    }
}

function makeId(item) {
    const stem = slugify(item.sourceId || item.sourceName || 'prompt').slice(0, 30) || 'prompt';
    const suffix = hash(String(item.id ?? `${item.title}\u0000${item.prompt}`));
    let id = `${stem}-${suffix}`;
    if (id.length > LIMITS.id) id = `${stem.slice(0, LIMITS.id - 9)}-${suffix}`;
    id = id.replace(/^-+|-+$/g, '');
    return ID_RE.test(id) ? id : `p-${suffix}`;
}

function localized(text) {
    const s = str(text, LIMITS.title);
    if (s === '') return undefined;
    return CJK_RE.test(s) ? { zh: s } : { en: s };
}

function makeRecipe(item) {
    const prompt = str(item.prompt, LIMITS.prompt);
    if (prompt === '') return null;

    const titleText = str(item.title, LIMITS.title) || str(prompt, 40);
    const title = localized(titleText);
    if (!title) return null;

    const tags = cleanTags(item.tags);

    const recipe = {
        id: makeId(item),
        title,
        category: pickCategory([...tags, str(item.title, LIMITS.title).toLowerCase()]),
        tags,
        inputs: [],
        slots: [],
        prompt,
        params: {},
    };

    const summaryText = str(item.description, LIMITS.summary);
    if (summaryText !== '') {
        const summary = localized(summaryText);
        if (summary) recipe.summary = summary;
    }

    const author = str(item.author, LIMITS.author);
    if (author !== '') recipe.author = author;

    const cover = httpsUrl(item.coverUrl || item.preview);
    if (cover !== '') recipe.cover = cover;

    const sourceUrl = httpsUrl(item.sourceUrl);
    if (sourceUrl !== '') recipe.source = { url: sourceUrl };

    const model = str(item.imageModel, 60);
    if (model !== '') recipe.tested = [model];

    return recipe;
}

function main() {
    const raw = JSON.parse(fs.readFileSync(SRC, 'utf8'));
    if (!Array.isArray(raw)) throw new Error('prompts-deduped.json 根节点不是数组');

    const recipes = [];
    const seen = new Set();
    let dropped = 0;

    for (const item of raw) {
        const recipe = makeRecipe(item || {});
        if (!recipe || seen.has(recipe.id)) {
            dropped += 1;
            continue;
        }
        seen.add(recipe.id);
        recipes.push(recipe);
    }

    const index = {
        format: 1,
        title: {
            zh: 'Infinite Canvas 提示词精选（7 源去重）',
            en: 'Infinite Canvas prompts, seven sources deduped',
        },
        repo: 'pudge0313/prompt-registry',
        updatedAt: Date.now(),
        recipes,
    };

    // 内容没变就不重写：避免每次同步都产生只改 updatedAt 的空提交
    const previous = fs.existsSync(OUT) ? JSON.parse(fs.readFileSync(OUT, 'utf8')) : null;
    if (previous && JSON.stringify(previous.recipes) === JSON.stringify(recipes)) {
        console.log(`recipes    ${recipes.length} 条，与现有 ${path.relative(ROOT, OUT)} 一致，跳过写入`);
        return;
    }

    fs.mkdirSync(path.dirname(OUT), { recursive: true });
    const text = JSON.stringify(index, null, 2);
    fs.writeFileSync(OUT, `${text}\n`, 'utf8');

    const categories = {};
    for (const r of recipes) categories[r.category] = (categories[r.category] || 0) + 1;

    console.log(`input      ${raw.length}`);
    console.log(`recipes    ${recipes.length} (dropped ${dropped})`);
    console.log(`size       ${(Buffer.byteLength(text) / 1024 / 1024).toFixed(2)} MB  (limit 5 MB)`);
    console.log(`categories ${JSON.stringify(categories)}`);
    console.log(`covers     ${recipes.filter((r) => r.cover).length} / ${recipes.length}`);
    console.log(`out        ${OUT}`);
}

main();
