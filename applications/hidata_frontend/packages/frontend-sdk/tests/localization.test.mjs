import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";
import { createDomLocalizer } from "../src/i18n/dom-localizer.ts";
import { createTranslator } from "../src/i18n/translator.ts";

const table = {
  保存: "Save",
  图片: "Image",
  视频: "Video",
  已上传: "Uploaded",
  生成失败: "Generation failed",
  请稍后重试: "Please try again later",
  "共 {0} 个项目": "{0} projects in total",
  "{0} 张": "{0} images",
  "{0}失败": "{0} failed",
  "删除项目：{0}": "Delete project: {0}",
  "第 {0} 页 · 共 {1} 人": "Page {0} · {1} people",
  "，{0} 张失败，可重试": ", {0} failed and can be retried",
  已完成: "Completed",
  搜索项目: "Search projects",
};
const english = createTranslator(table, "en-US");

test("translates exact phrases and keeps surrounding whitespace", () => {
  assert.equal(english.translate("保存"), "Save");
  assert.equal(english.translate("\n  保存 "), "\n  Save ");
});

test("fills pattern slots with runtime values", () => {
  assert.equal(english.translate("共 12 个项目"), "12 projects in total");
  assert.equal(english.translate("共12个项目"), "12 projects in total");
  assert.equal(english.translate("第 2 页 · 共 31 人"), "Page 2 · 31 people");
});

test("keeps a name a person typed inside a translated pattern", () => {
  assert.equal(
    english.translate("删除项目：夏日海报"),
    "Delete project: 夏日海报",
  );
});

test("translates slot values that are themselves interface text", () => {
  assert.equal(english.translate("图片失败"), "Image failed");
});

test("does not apply a short pattern to unrelated text", () => {
  assert.equal(english.translate("我的作品失败"), null);
});

test("translates text composed only of known phrases", () => {
  assert.equal(english.translate("图片 · 已上传"), "Image · Uploaded");
  assert.equal(english.translate("图片/视频"), "Image/Video");
  assert.equal(english.translate("3 张"), "3 images");
});

test("translates clauses of an assembled sentence", () => {
  assert.equal(
    english.translate("生成失败，请稍后重试"),
    "Generation failed, Please try again later",
  );
  assert.equal(
    english.translate("已完成，2 张失败，可重试"),
    "Completed, 2 failed and can be retried",
  );
});

test("reformats Chinese dates and large numbers", () => {
  const withDates = createTranslator({ "更新于 {0}": "Updated {0}" }, "en-US");
  assert.equal(
    withDates.translate("更新于 2026年11月20日"),
    "Updated Nov 20, 2026",
  );
  assert.equal(withDates.translate("11月20日"), "Nov 20");
  assert.equal(withDates.translate("10万"), "100K");
  assert.equal(withDates.translate("1.5亿"), "150M");
});

test("a short pattern does not swallow untranslated interface text", () => {
  const select = createTranslator(
    { "选择 {0}": "Select {0}", 图片: "Image" },
    "en-US",
  );
  assert.equal(select.translate("选择图片"), "Select Image");
  assert.equal(select.translate("选择登录方式"), null);
});

test("leaves text with unknown Chinese untouched", () => {
  assert.equal(english.translate("夏日海报"), null);
  assert.equal(english.translate("图片里的夏日海报"), null);
  assert.equal(english.translate("Seedance 2.0"), null);
});

test("Japanese keeps full-width punctuation between pieces", () => {
  const japanese = createTranslator(
    {
      生成失败: "生成に失敗しました",
      请稍后重试: "しばらくしてから再試行してください",
    },
    "ja-JP",
  );
  assert.equal(
    japanese.translate("生成失败，请稍后重试"),
    "生成に失敗しました，しばらくしてから再試行してください",
  );
});

function createPage(html) {
  const require = createRequire(
    new URL("../../../hidata_common_frontend/package.json", import.meta.url),
  );
  const { JSDOM } = require("jsdom");
  return new JSDOM(
    `<!doctype html><title>搜索项目</title><body>${html}</body>`,
  );
}
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test("localizes rendered text and attributes, and restores Chinese", async () => {
  const { window } = createPage(
    `<button title="保存">保存</button><input placeholder="搜索项目"><p id="count">共 3 个项目</p>`,
  );
  const { document } = window;
  const localizer = createDomLocalizer(document);
  localizer.start();
  localizer.setTranslator(english);
  const button = document.querySelector("button");
  assert.equal(button.textContent, "Save");
  assert.equal(button.title, "Save");
  assert.equal(document.querySelector("input").placeholder, "Search projects");
  assert.equal(document.title, "Search projects");

  // The application re-renders with a new value.
  document.querySelector("#count").firstChild.data = "共 4 个项目";
  await settle();
  assert.equal(
    document.querySelector("#count").textContent,
    "4 projects in total",
  );

  const added = document.createElement("span");
  added.textContent = "已完成";
  document.body.append(added);
  await settle();
  assert.equal(added.textContent, "Completed");

  localizer.setTranslator(null);
  assert.equal(button.textContent, "保存");
  assert.equal(button.title, "保存");
  assert.equal(document.querySelector("#count").textContent, "共 4 个项目");
  assert.equal(added.textContent, "已完成");
  assert.equal(document.title, "搜索项目");
});

test("never rewrites text a person is editing", () => {
  const { window } = createPage(
    `<textarea>保存</textarea><div contenteditable="true">保存<span>图片</span></div><div contenteditable="plaintext-only" data-placeholder="搜索项目">保存</div><p data-i18n-skip>保存</p><div id="locked" contenteditable="false">保存</div>`,
  );
  const { document } = window;
  const localizer = createDomLocalizer(document);
  localizer.start();
  localizer.setTranslator(english);
  assert.equal(document.querySelector("textarea").textContent, "保存");
  assert.equal(
    document.querySelector("[contenteditable=true]").textContent,
    "保存图片",
  );
  const prompt = document.querySelector("[contenteditable=plaintext-only]");
  assert.equal(prompt.textContent, "保存");
  assert.equal(prompt.dataset.placeholder, "Search projects");
  assert.equal(document.querySelector("p").textContent, "保存");
  assert.equal(document.querySelector("#locked").textContent, "保存");
});

test("an option without a value keeps submitting its original text", () => {
  const { window } = createPage(
    `<select><option>图片</option><option value="video">视频</option></select>`,
  );
  const { document } = window;
  const localizer = createDomLocalizer(document);
  localizer.start();
  localizer.setTranslator(english);
  const [image, video] = document.querySelectorAll("option");
  assert.equal(image.textContent, "Image");
  assert.equal(image.value, "图片");
  assert.equal(document.querySelector("select").value, "图片");
  assert.equal(video.textContent, "Video");
  assert.equal(video.value, "video");
});

test("a copy of translated markup can still return to Chinese", async () => {
  const { window } = createPage(
    `<section><button title="保存">保存</button></section>`,
  );
  const { document } = window;
  const localizer = createDomLocalizer(document);
  localizer.start();
  localizer.setTranslator(english);
  const copy = document.querySelector("section").cloneNode(true);
  assert.equal(copy.textContent, "Save");
  localizer.setTranslator(null);
  document.body.append(copy);
  await settle();
  assert.equal(copy.textContent, "保存");
  assert.equal(copy.querySelector("button").title, "保存");
});

test("switching only changes presentation, preserving submitted identifiers and user content", () => {
  const { window } = createPage(
    `<form><input name="task_id" value="任务-123"><input name="model" value="seedance-v2"><textarea name="prompt">图片</textarea><select name="mode"><option>图片</option><option value="video">视频</option></select><div data-i18n-skip>保存</div></form>`,
  );
  const { document } = window;
  const form = document.querySelector("form");
  const payload = () => [...new window.FormData(form).entries()];
  const before = payload();
  const localizer = createDomLocalizer(document);
  localizer.start();
  for (const translator of [
    english,
    createTranslator({ 图片: "画像", 视频: "動画" }, "ja-JP"),
    null,
  ]) {
    localizer.setTranslator(translator);
    assert.deepEqual(payload(), before);
    assert.equal(document.querySelector("textarea").value, "图片");
    assert.equal(
      document.querySelector("[data-i18n-skip]").textContent,
      "保存",
    );
  }
  window.close();
});

test("Chinese discount notation keeps the same price meaning", () => {
  const english = createTranslator({}, "en-US");
  assert.equal(english.translate("8 折"), "20% off");
  assert.equal(english.translate("3.4折"), "66% off");
  assert.equal(english.translate("8.5 折"), "15% off");
  assert.equal(createTranslator({}, "ja-JP").translate("8 折"), "20%オフ");
  assert.equal(createTranslator({}, "ko-KR").translate("8 折"), "20% 할인");
  assert.equal(english.translate("18折"), null);
});
