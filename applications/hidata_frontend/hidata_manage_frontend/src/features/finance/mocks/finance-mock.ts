import type {
  MembershipTag,
  ModulePricingRow,
  MembershipDefinition,
} from "../api/admin-finance";
const modules = {
  canvas: "画布",
};
const definitions: MembershipDefinition[] = (
  [
    ["basic", "基础会员", "monthly", 29, 3045],
    ["basic", "基础会员", "quarterly", 79, 8690],
    ["basic", "基础会员", "yearly", 339, 38985],
    ["advanced", "高级会员", "monthly", 129, 13600],
    ["advanced", "高级会员", "quarterly", 379, 41690],
    ["advanced", "高级会员", "yearly", 1539, 176985],
    ["team", "团队版", "monthly", 199, 20895],
    ["team", "团队版", "quarterly", 597, 65670],
    ["team", "团队版", "yearly", 2149, 247135],
  ] as const
).map(([tier, name, period, amount, total]) => {
  const months = { monthly: 1, quarterly: 3, yearly: 12 }[period];
  return {
    code: `${tier}-${period}`,
    name: `${name} · ${{ monthly: "月付", quarterly: "季付", yearly: "年付" }[period]}`,
    price_amount: String(amount),
    monthly_points: Math.ceil(total / months),
    features: {
      total_points: total,
      duration_months: months,
      membership_tier: tier,
      seats: 1,
    },
  };
});
const plans = new Map(
  definitions.map((p) => [
    p.code,
    {
      code: p.code,
      name: p.name,
      price: Number(p.price_amount),
      points: p.monthly_points,
      currency: "CNY",
      features: p.features as Record<string, unknown>,
      description: "本地会员演示套餐",
      max_concurrent_tasks: 10,
      max_tasks_per_day: null as number | null,
      enabled: true,
    },
  ]),
);
const users = [
  {
    id: 1,
    account: "demo@example.test",
    username: "本地演示用户",
    role: "user",
    points_balance: 10000,
    disabled: false,
  },
];
const providers = [
  {
    id: 1,
    code: "huoshanfangzhou",
    name: "火山引擎",
    provider_type: "api",
    enabled: true,
  },
  { id: 2, code: "rayix", name: "RayiX", provider_type: "api", enabled: true },
];
const routeFamilies: Record<
  string,
  { name: string; models: Record<string, string> }
> = {
  "seedance2.0": {
    name: "Seedance2.0",
    models: {
      huoshanfangzhou: "doubao-seedance-2-0",
      rayix: "rayix-seedance-2-0",
    },
  },
  image2: {
    name: "Image2",
    models: {
      wavespeed: "gpt-image-2-text-to-image",
      azure_openai: "azure-gpt-image-2-text-to-image",
    },
  },
  "image2.5": {
    name: "Image2.5",
    models: {
      wavespeed: "gpt-image-2-5-text-to-image",
      azure_openai: "azure-gpt-image-2-5-text-to-image",
    },
  },
  "grok-image": { name: "Grok Image", models: { apiyi: "grok-image", wavespeed: "ws-grok-image" } },
  "grok-image-quality": { name: "Grok Image Quality", models: { apiyi: "grok-image-quality", wavespeed: "ws-grok-image-quality" } },
  "grok-image-2-0": { name: "Grok Image 2.0", models: { apiyi: "grok-image-2-0", wavespeed: "ws-grok-image-2-0" } },
  "grok-video": { name: "Grok Video", models: { apiyi: "grok-video", wavespeed: "ws-grok-video" } },
  "grok-video-1-5": { name: "Grok Video 1.5", models: { apiyi: "grok-video-1-5", wavespeed: "ws-grok-video-1-5" } },
  "grok-video-1-5-lite": { name: "Grok Video 1.5 Lite", models: { apiyi: "grok-video-1-5-lite" } },
  "minimax-h3": {
    name: "MiniMax H3",
    models: {
      minimax: "minimax-h3",
      osprey: "osprey-minimax-h3",
      rayix: "rayix-minimax-h3",
      tencent_tokenhub: "tencent-minimax-h3",
    },
  },
};
const providerPolicies = new Map<
  string,
  { primary_provider_code: string; enabled_provider_codes: string[] }
>();
function routeReport(family = "seedance2.0") {
  const spec = routeFamilies[family]!;
  const policy = providerPolicies.get(family) || {
    primary_provider_code: Object.keys(spec.models)[0]!,
    enabled_provider_codes: Object.keys(spec.models),
  };
  return {
    family_code: family,
    display_name: spec.name,
    ...policy,
    routes: Object.entries(spec.models).map(([provider, model]) => ({
      provider_code: provider,
      provider_name: provider,
      model_code: model,
      enabled: policy.enabled_provider_codes.includes(provider),
      priority: provider === policy.primary_provider_code ? 1 : 2,
      provider_available: true,
      model_available: true,
      available: true,
    })),
  };
}
const tags = new Map<string, MembershipTag>();
const tariffs = new Map<string, ModulePricingRow>();
const settlements = new Map<
  string,
  { order_no: string; amount: string; plan_code: string }
>();
const defaultTag = (): MembershipTag => ({
  tier: "none",
  sales_channel: "direct",
  channel_code: "",
  channel_name: "",
  seats: 1,
  expires_at: null,
});
function row(module: string, type: "image" | "video"): ModulePricingRow {
  const code = `demo-${type}`,
    saved = tariffs.get(`${module}/${code}`);
  if (saved) return structuredClone(saved);
  const rule =
    type === "image"
      ? { strategy: "image", price_matrix: { default: { default: "0.3" } } }
      : {
          strategy: "video_duration",
          price_per_second: { "720p": "0.5" },
          resolution_parameter: "resolution",
        };
  return {
    model_code: code,
    name: type === "image" ? "商品图演示模型" : "视频演示模型",
    media_type: type,
    module,
    revision: 0,
    sale: null,
    source: "global",
    cost_config: {
      currency: "CNY",
      version: 1,
      enabled: true,
      quote_rule: rule,
      settlement_rule: rule,
    },
    has_cost_override: false,
    cost_basis: "list",
    cost_source: "本地演示，非供应商报价",
    currency: "CNY",
    error: null,
    sample: {
      params: { duration: 5, max_images: 1 },
      cost_cny: type === "image" ? "0.3" : "2.5",
      sale_cny: type === "image" ? "0.6" : "5",
      points: type === "image" ? 60 : 500,
    },
  };
}
const models = new Map(
  ["doubao-seedance-2-0", "rayix-seedance-2-0"].map((code, i) => [
    code,
    {
      id: i + 1,
      code,
      name: "Seedance2.0",
      provider_code: providers[i]!.code,
      model_type: "video",
      input_types: ["text", "image", "video"],
      output_types: ["video"],
      enabled: true,
      is_hidden: false,
      allowed_user_ids: [] as number[],
      hidden_user_ids: [] as number[],
      default_params: { duration: 5 },
      pricing_config: row("canvas", "video").cost_config,
    },
  ]),
);

export async function mockFinanceFetch(
  url: string,
  init?: RequestInit,
): Promise<Response> {
  const target = new URL(url, window.location.origin),
    method = init?.method || "GET";
  const path = target.pathname,
    body = init?.body ? JSON.parse(String(init.body)) : {};
  let data: unknown = {},
    status = 200,
    message = "本地演示操作完成，未写入真实服务";
  if (
    path.startsWith("/api/admin/membership/companies") ||
    path.includes("/membership/commission")
  ) {
    const { referralMock } = await import("../../referral/mocks/referral-mock");
    return referralMock(url, init);
  }
  if (path === "/api/admin/auth/me")
    data = { id: 1, username: "演示管理员", account: "demo", role: "admin" };
  else if (path === "/api/admin/dashboard/summary")
    data = {
      total_users: 12,
      total_orders: 9,
      paid_orders: 8,
      refunded_orders: 1,
      order_amount: 203,
      total_points_issued: 30450,
      today_orders: 2,
      week_orders: 5,
      success_tasks: 12,
      task_total: 15,
      today_revenue: 58,
      active_users: 8,
      today_tasks: 4,
      success_rate: 80,
      daily_trend: [
        { label: "10-13", revenue: 29, tasks: 4, users: 3 },
        { label: "10-14", revenue: 58, tasks: 8, users: 5 },
      ],
      type_distribution: { image: 8, video: 4, audio: 0, text: 3 },
      alerts: {
        failed_tasks: 1,
        stale_tasks: 0,
        disabled_providers: 0,
        total: 1,
      },
    };
  else if (path === "/api/admin/logs/health")
    data = {
      status: "ok",
      reasons: [],
      generation: {
        pending_count: 1,
        oldest_pending_age_seconds: 8,
        processing_count: 1,
        stale_processing_count: 0,
        outbox_ready_count: 0,
        oldest_outbox_age_seconds: null,
        dead_letter_count: 0,
        workers: [],
        workers_by_lane: { interactive: [], video: [] },
        pending_by_lane: {
          interactive: { count: 0, oldest_age_seconds: null },
          video: { count: 1, oldest_age_seconds: 8 },
        },
        queue_wait_24h: {
          interactive: {
            sample_count: 4,
            p50_seconds: 2,
            p95_seconds: 3,
            max_seconds: 3,
          },
          video: {
            sample_count: 4,
            p50_seconds: 5,
            p95_seconds: 8,
            max_seconds: 8,
          },
        },
        stream_depths: {},
      },
      payments: {
        successful_without_credit_count: 0,
        oldest_uncredited_age_seconds: null,
        recovery_workers: [],
      },
    };
  else if (path === "/api/admin/logs/tasks")
    data = {
      items: [
        {
          id: 1,
          task_id: "DEMO-TASK-1",
          user_id: 1,
          account: users[0]!.account,
          username: users[0]!.username,
          task_type: "video",
          model_code: "doubao-seedance-2-0",
          model_name: "Seedance2.0",
          provider_code: "huoshanfangzhou",
          status: "success",
          cost_point: 120,
          submitted_at: new Date().toISOString(),
          total_duration_seconds: 8,
        },
      ],
      total: 1,
    };
  else if (path === "/api/admin/logs/users")
    data = {
      items: users.map((u) => ({ ...u, user_id: u.id, task_count: 1 })),
      total: users.length,
    };
  else if (path === "/api/admin/system/configs")
    data = [
      {
        key: "demo.public_name",
        value: "本地演示",
        description: "本地演示配置",
      },
    ];
  else if (path === "/api/admin/system/operations")
    data = {
      items: [
        {
          id: 1,
          account: "admin",
          action: "本地演示操作",
          detail: "未写入真实服务",
          created_at: new Date().toISOString(),
        },
      ],
      total: 1,
    };
  else if (path === "/api/admin/billing/points")
    data = {
      items: [
        {
          id: 1,
          account: users[0]!.account,
          change: 3045,
          balance: 10000,
          reason: "演示会员权益",
          created_at: new Date().toISOString(),
        },
      ],
      total: 1,
    };
  else if (path === "/api/admin/billing/orders")
    data = {
      items: [
        {
          order_no: "DEMO-ORDER-1",
          account: users[0]!.account,
          amount: 29,
          status: "paid",
          created_at: new Date().toISOString(),
          paid_at: new Date().toISOString(),
          points: 3045,
          subject: "基础会员 · 月付",
          order_type: "plan_purchase",
          currency: "CNY",
          credited_points: 3045,
          settlement_status: "credited",
          payments: [],
          transactions: [],
        },
      ],
      total: 1,
      summary: { orders: 1, payments: 1, paid_amount: 29, pending_credit: 0 },
    };
  else if (path === "/api/admin/users" && method === "GET")
    data = {
      items: users.filter((u) =>
        `${u.account}${u.username}`.includes(
          target.searchParams.get("keyword") || "",
        ),
      ),
      total: users.length,
    };
  else if (path === "/api/admin/aiproviders" && method === "GET")
    data = { items: providers, total: providers.length };
  else if (path === "/api/admin/aimodels" && method === "GET")
    data = {
      items: [...models.values()].filter((m) =>
        `${m.code}${m.name}`.includes(target.searchParams.get("keyword") || ""),
      ),
      total: models.size,
    };
  else if (path.startsWith("/api/admin/aimodels/") && method === "PATCH") {
    const code = decodeURIComponent(path.split("/")[4]!),
      model = models.get(code);
    if (!model) {
      status = 404;
      message = "模型不存在";
    } else {
      if (path.endsWith("/toggle")) model.enabled = !model.enabled;
      else Object.assign(model, body);
      data = model;
    }
  } else if (path.startsWith("/api/admin/model-provider-routes/")) {
    const family = decodeURIComponent(path.split("/").pop()!);
    if (!routeFamilies[family]) {
      status = 404;
      message = "模型家族不存在";
    } else {
      if (method === "PUT") providerPolicies.set(family, body);
      data = routeReport(family);
    }
  } else if (path === "/api/admin/billing/plans" && method === "GET") {
    const filtered = [...plans.values()].filter((p) =>
      `${p.code}${p.name}`.includes(target.searchParams.get("keyword") || ""),
    );
    const offset = Number(target.searchParams.get("offset") || 0),
      limit = Number(target.searchParams.get("limit") || 20);
    data = {
      items: filtered.slice(offset, offset + limit),
      total: filtered.length,
    };
  } else if (path.startsWith("/api/admin/billing/plans") && method !== "GET") {
    const code =
      path === "/api/admin/billing/plans"
        ? body.code
        : decodeURIComponent(path.split("/")[5]!);
    const previous = plans.get(code);
    if (method === "POST" && previous) {
      status = 409;
      message = "套餐编码已存在";
    } else if (method !== "POST" && !previous) {
      status = 404;
      message = "套餐不存在";
    } else if (method === "DELETE") {
      plans.delete(code);
      data = {};
    } else if (method === "PATCH") {
      previous!.enabled = !previous!.enabled;
      data = previous;
    } else {
      const item = {
        code,
        name: body.name,
        description: body.description || "",
        price: body.price_amount,
        points: body.monthly_points,
        currency: body.currency,
        features: body.features || {},
        max_concurrent_tasks: body.max_concurrent_tasks,
        max_tasks_per_day: body.max_tasks_per_day,
        enabled: previous?.enabled ?? true,
      };
      plans.set(code, item);
      data = item;
    }
  } else if (path === "/api/admin/pricing")
    data = {
      modules,
      items: [
        row(target.searchParams.get("module") || "canvas", "image"),
        row(target.searchParams.get("module") || "canvas", "video"),
      ].filter((x) =>
        `${x.name}${x.model_code}`.includes(
          target.searchParams.get("keyword") || "",
        ),
      ),
    };
  else if (path.startsWith("/api/admin/pricing/") && method === "PUT") {
    const [module, code] = path.split("/").slice(-2).map(decodeURIComponent),
      original = row(module!, code!.includes("image") ? "image" : "video");
    if (original.revision !== body.revision) {
      status = 409;
      message = "价格已被修改，请刷新";
    } else {
      const amount =
        body.sale.mode === "fixed"
          ? Number(body.sale.unit_price_cny)
          : Number(original.sample!.cost_cny) * Number(body.sale.multiplier);
      data = {
        ...original,
        revision: body.revision + 1,
        sale: body.sale,
        cost_config: body.cost_config || original.cost_config,
        has_cost_override: !!body.cost_config,
        source: module,
        sample: {
          ...original.sample,
          sale_cny: String(amount),
          points: Math.ceil(amount * 100),
        },
      };
      tariffs.set(`${module}/${code}`, data as ModulePricingRow);
    }
  } else if (path === "/api/admin/membership/definitions")
    data = { plans: definitions };
  else if (path === "/api/admin/membership/plans/initialize")
    data = {
      created: body.update_existing ? [] : definitions.map((p) => p.code),
      updated: body.update_existing ? definitions.map((p) => p.code) : [],
    };
  else if (/\/users\/\d+\/membership$/.test(path)) {
    const id = path.split("/").at(-2)!;
    if (method === "PUT") tags.set(id, body);
    data = tags.get(id) || defaultTag();
  } else if (path === "/api/admin/membership/channel-summary")
    data = {
      month: target.searchParams.get("month"),
      items: [
        {
          channel_code: "demo-agency",
          channel_name: "演示渠道",
          recharge_amount: "203.00",
          orders: settlements.size + 1,
          grant_points: 3045,
          consumed_points: 120,
        },
      ],
    };
  else if (path === "/api/admin/membership/finance-settlement") {
    const key = `${body.user_id}/${body.reference}`,
      previous = settlements.get(key);
    if (previous && previous.plan_code !== body.plan_code) {
      status = 409;
      message = "财务流水号已用于其他套餐";
    } else {
      data = previous || {
        order_no: `DEMO${Date.now()}`,
        amount: "20.30",
        plan_code: body.plan_code,
      };
      settlements.set(
        key,
        data as { order_no: string; amount: string; plan_code: string },
      );
    }
  } else if (path === "/api/admin/aiproviders/usage") {
    const totals = {
      task_count: 6,
      success_count: 4,
      failed_count: 1,
      pending_count: 1,
      consumed_points: 240,
      total_cost_cny: "1.20",
      settled_cost_cny: "0.90",
      estimated_cost_cny: "0.30",
      missing_cost_tasks: 1,
    };
    data = {
      items: [
        { ...totals, provider_code: "demo", provider_name: "本地演示服务商" },
      ],
      totals,
      start_date: target.searchParams.get("start_date") || "",
      end_date: target.searchParams.get("end_date") || "",
    };
  } else {
    status = 501;
    message = "演示接口未实现，不转发真实后端";
  }
  return new Response(
    JSON.stringify({ success: status < 400, data, message }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}
