import assert from "node:assert/strict";
import { test } from "node:test";
import { workspaceOrigin, workspaceUrl } from "../src/workspace-navigation.ts";

test("production creator apps preserve their host, route, query and fragment", () => {
  for (const origin of ["https://example.com", "https://www.example.com", "http://127.0.0.1:5900"]) {
    const site = new URL(origin);
    for (const path of ["/", "/canvas", "/canvas/new", "/canvas/19?node=12#selected", "/projects"]) {
      assert.equal(workspaceUrl(path, {}, site), origin + path);
    }
  }
});

test("the standalone admin and creator login use opposite trusted origins", () => {
  const admin = new URL("https://admin.example.com");
  assert.equal(workspaceUrl("/login", { VITE_MAIN_APP_ORIGIN: "https://example.com" }, admin), "https://example.com/login");
  const preview = new URL("https://preview.example");
  assert.equal(workspaceOrigin("admin", {}, preview), preview.origin);
  assert.equal(workspaceOrigin("admin", { VITE_ADMIN_APP_URL: "https://admin.example/" }, preview), "https://admin.example");
  assert.equal(workspaceOrigin("common", { VITE_MAIN_APP_ORIGIN: "https://main.example/" }, admin), "https://main.example");
});

test("development ports stay local and respect both preview port families", () => {
  const env = { DEV: true };
  for (const offset of [0, 100]) {
    const site = new URL(`http://localhost:${5173 + offset}`);
    assert.equal(workspaceUrl("/canvas?new=1", env, site), `http://localhost:${5174 + offset}/canvas?new=1`);
  }
  const site = new URL("https://preview.example");
  assert.equal(workspaceUrl("/canvas", env, site), site.origin + "/canvas");
  for (const path of ["https://other.example/", "//other.example", "/\\other.example", "/\n/other.example"]) {
    assert.throws(() => workspaceUrl(path, env, site));
  }
});
