import assert from "node:assert/strict";
import test from "node:test";
import { customerMessages } from "../tooling/customerPrivacyLocales.ts";

test("customer translation bundles exclude internal pricing and routing instructions", () => {
  const input={"积分余额":"Credit balance", "成本 × {0}":"Cost × {0}",
    "旧定价说明":"画布视频默认：其余按成本 × 1.5", "供应商连接":"Private provider",nested:{"任务完成":"Complete","路由":"上游地址"}};
  const original=structuredClone(input);
  assert.deepEqual(customerMessages(input),{"积分余额":"Credit balance",nested:{"任务完成":"Complete"}});
  assert.deepEqual(input,original);
});
