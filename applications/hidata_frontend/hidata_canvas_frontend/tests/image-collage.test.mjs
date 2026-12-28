import test from "node:test";
import assert from "node:assert/strict";
import {
  getCollageGeometry,
  getCollagePlacement,
  createImageCollage,
} from "../src/features/canvas/lib/image-collage.ts";
test("all supported image counts/layouts/gaps respect browser pixel budget", () => {
  for (let n = 2; n <= 16; n++)
    for (const layout of ["grid", "horizontal", "vertical"])
      for (const gap of [-10, 0, 12, 64, 100, NaN]) {
        const g = getCollageGeometry(n, layout, gap);
        assert.ok(g.width <= 4096 && g.height <= 4096);
        assert.ok(g.width * g.height <= 8388608);
        assert.ok(Number.isInteger(g.width) && Number.isInteger(g.height));
        assert.ok(g.cell >= 1);
        assert.ok(g.columns * g.rows >= n);
        assert.ok(g.spacing >= 0 && g.spacing <= 64);
      }
});
test("layouts preserve ordering slots and round fractional spacing", () => {
  assert.equal(getCollageGeometry(3, "grid", 12).columns, 2);
  assert.equal(getCollageGeometry(3, "grid", 12).rows, 2);
  assert.equal(getCollageGeometry(5, "horizontal", 12).rows, 1);
  assert.equal(getCollageGeometry(5, "vertical", 12).columns, 1);
  assert.equal(getCollageGeometry(2, "grid", 1.5).spacing, 2);
});
test("reject unsupported counts and layouts before allocating image memory", () => {
  for (const count of [0, 1, 17, 2.5, Infinity])
    assert.throws(() => getCollageGeometry(count, "grid", 0));
  assert.throws(() => getCollageGeometry(2, "bad", 0));
});
test("contain centers the complete image; cover centers the cropped image", () => {
  assert.deepEqual(getCollagePlacement(200, 100, 100, "contain"), {
    width: 100,
    height: 50,
    x: 0,
    y: 25,
  });
  assert.deepEqual(getCollagePlacement(200, 100, 100, "cover"), {
    width: 200,
    height: 100,
    x: -50,
    y: 0,
  });
  assert.deepEqual(getCollagePlacement(100, 200, 100, "contain"), {
    width: 50,
    height: 100,
    x: 25,
    y: 0,
  });
});
test("reject invalid image dimensions and fitting mode", () => {
  for (const values of [
    [0, 1, 1],
    [-1, 1, 1],
    [1, NaN, 1],
    [1, 1, Infinity],
  ])
    assert.throws(() => getCollagePlacement(...values, "contain"));
  assert.throws(() => getCollagePlacement(1, 1, 1, "bad"));
});
const options = {
  layout: "grid",
  gap: 12,
  background: "#ffffff",
  fit: "contain",
};
const images = [
  { id: "a", name: "A", url: "/a" },
  { id: "b", name: "B", url: "/b" },
];
const read = async () => {
  throw new Error("must not read images");
};
test("aborted work never reads or allocates a canvas", async () => {
  const c = new AbortController();
  c.abort();
  await assert.rejects(createImageCollage(images, options, read, c.signal), {
    name: "AbortError",
  });
});
test("duplicate/missing sources and invalid colors fail before browser work", async () => {
  await assert.rejects(
    createImageCollage(
      [images[0], images[0]],
      options,
      read,
      new AbortController().signal,
    ),
    /重复/,
  );
  await assert.rejects(
    createImageCollage(
      [{ ...images[0], url: "" }, images[1]],
      options,
      read,
      new AbortController().signal,
    ),
    /无效/,
  );
  await assert.rejects(
    createImageCollage(
      images,
      { ...options, background: "bad" },
      read,
      new AbortController().signal,
    ),
    /颜色无效/,
  );
  await assert.rejects(
    createImageCollage(
      images,
      { ...options, fit: "bad" },
      read,
      new AbortController().signal,
    ),
    /适配/,
  );
});
