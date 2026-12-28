import assert from "node:assert/strict";
import test from "node:test";
import { planDiscount } from "../src/entities/payment/membership-presentation.ts";
const monthly = {
  code: "basic-month",
  name: "基础",
  monthly_points: 1000,
  price_amount: "100",
  currency: "CNY",
  max_concurrent_tasks: 2,
  features: { membership_tier: "basic", duration_months: 1, seats: 1 },
};
const yearly = {
  ...monthly,
  code: "basic-year",
  price_amount: "900",
  features: { ...monthly.features, duration_months: 12 },
};
test("discount requires comparable monthly entitlement and valid lower price", () => {
  assert.deepEqual(planDiscount(yearly, [monthly, yearly]), {
    original: 1200,
    saving: 300,
    label: "7.5 折",
  });
  for (const changed of [
    { monthly_points: 2000 },
    { currency: "USD" },
    { max_concurrent_tasks: 8 },
    { price_amount: "-5" },
    { price_amount: "NaN" },
  ])
    assert.equal(planDiscount({ ...yearly, ...changed }, [monthly]), null);
  assert.equal(
    planDiscount({ ...yearly, features: { ...yearly.features, seats: 3 } }, [
      monthly,
    ]),
    null,
  );
  assert.equal(
    planDiscount({ ...yearly, price_amount: "1200" }, [monthly]),
    null,
  );
});
