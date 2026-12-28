import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { extractMaterialCatalog } from "../scripts/i18n/catalog.mjs";
import { createTranslator } from "../src/i18n/translator.ts";

const locales = ["en-US", "id-ID", "ja-JP", "ko-KR", "th-TH"];
const catalogs = ["pre", "team"].map((group) =>
  JSON.parse(
    readFileSync(
      new URL(
        `../../../hidata_common_frontend/public/materials/${group}/catalog.json`,
        import.meta.url,
      ),
      "utf8",
    ),
  ),
);

test("catalog extraction covers numbered titles and descriptions without exposing IDs, authors or prompts", () => {
  const entries = extractMaterialCatalog(
    {
      items: [
        {
          title: "日常穿搭 · 商品与细节 01",
          category: "服装鞋包",
          tags: ["参考素材"],
          description:
            "日常穿搭 · 商品与细节。可预览完整图片，或下载原图继续创作。",
          author: "用户名称",
          prompt: "用户输入的生成提示词",
          id: "原始素材编号",
          image: "/素材地址",
        },
      ],
    },
    "catalog.json",
  );
  assert.ok(entries.has("日常穿搭 · 商品与细节"));
  assert.ok(entries.has("日常穿搭 · 商品与细节 {0}"));
  assert.ok(entries.has("{0}。可预览完整图片，或下载原图继续创作。"));
  for (const text of [
    "用户名称",
    "用户输入的生成提示词",
    "原始素材编号",
    "/素材地址",
  ])
    assert.equal(entries.has(text), false, text);
});

for (const locale of locales) {
  const table = JSON.parse(
    readFileSync(
      new URL(`../src/i18n/locales/${locale}.json`, import.meta.url),
      "utf8",
    ),
  );
  const translator = createTranslator(table, locale);
  test(`${locale}: every shipped catalog title, category and description is localized; sequence numbers are preserved`, () => {
    for (const catalog of catalogs)
      for (const item of catalog.items) {
        for (const source of [
          item.title,
          item.category,
          item.description,
        ].filter(Boolean)) {
          const result = translator.translate(source);
          assert.ok(
            result || (locale === "ja-JP" && table[source] === source),
            `${locale}: ${source}`,
          );
          if (locale !== "ja-JP")
            assert.doesNotMatch(result, /[㐀-鿿]/, source);
        }
        const sequence = /\s+(\d+)$/.exec(item.title)?.[1];
        if (sequence)
          assert.ok(
            translator.translate(item.title).endsWith(` ${sequence}`),
            item.title,
          );
        const favorite = translator.translate(`收藏：${item.title}`);
        assert.ok(favorite, item.title);
        if (locale !== "ja-JP")
          assert.doesNotMatch(favorite, /[㐀-鿿]/, item.title);
      }
  });
  test(`${locale}: billing units and advanced plan labels have translations`, () => {
    for (const source of [
      "进阶会员",
      "/ 年",
      "分 12 个月发放，首月 3,900 积分",
      "10GB 云存储空间（会员有效期内）",
    ]) {
      const text = translator.translate(source) ?? source;
      if (locale !== "ja-JP") assert.doesNotMatch(text, /[㐀-鿿]/, source);
      assert.doesNotMatch(text, /\{\d+\}/, source);
    }
  });
}

test("membership wording distinguishes monthly installments from delayed issuance", () => {
  const table = JSON.parse(
    readFileSync(
      new URL("../src/i18n/locales/ja-JP.json", import.meta.url),
      "utf8",
    ),
  );
  assert.equal(
    createTranslator(table, "ja-JP").translate(
      "分 12 个月发放，首月 3,900 积分",
    ),
    "毎月分割で12か月間付与（初月3,900クレジット）",
  );
});
