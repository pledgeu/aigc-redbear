import type {
  ApiResponse,
  IntegrationRoundtrip,
  IntegrationStatus,
} from "@/entities/integration/model/types";
import { authFetch } from "@/shared/api/auth";
import { integrationDemoEnabled } from "@/shared/config/runtime";

const mockStatus: IntegrationStatus = {
  chain: "hidata_canvas_frontend -> hidata_canvas_backend -> hidata_aiend",
  status: "ok",
  components: [
    { name: "hidata_canvas_backend", port: 8002, status: "ok" },
    {
      name: "hidata_common_backend",
      mode: "task_id authority",
      status: "ok",
    },
    { name: "hidata_aiend", mode: "mock-text-v1", status: "ok" },
    {
      name: "aliyun_fc_oss_transfer",
      mode: "function-stream-to-oss",
      status: "ok",
    },
  ],
  storage_flows: [
    "browser -> signed OSS PUT (application server bytes: 0)",
    "provider URL -> Aliyun FC -> OSS (application server bytes: 0)",
    "browser <- 307 redirect <- backend authorization <- OSS",
  ],
};

const mockRoundtrip = (): IntegrationRoundtrip => ({
  trace_id: `canvas-${crypto.randomUUID().replaceAll("-", "")}`,
  status: "completed",
  aiend: {
    execution_owner: "hidata_aiend",
    model: "mock-text-v1",
    task_id: `canvas-ai-${crypto.randomUUID().replaceAll("-", "")}`,
  },
  upload_session: { transfer: "browser-direct-to-oss" },
  upload_confirmation: { status: "completed" },
  provider_transfer: { transfer: "function-stream-to-oss" },
  application_server_file_bytes: 0,
});

async function responseData<T>(response: Response): Promise<T> {
  const payload = (await response.json()) as ApiResponse<T>;
  if (!response.ok || !payload.success || !payload.data) {
    throw new Error(payload.message || "Canvas 联调请求失败");
  }
  return payload.data;
}

export async function getIntegrationStatus() {
  if (integrationDemoEnabled) return mockStatus;
  return responseData<IntegrationStatus>(
    await authFetch("/api/canvas/integration/status"),
  );
}

export async function runIntegrationRoundtrip(prompt: string) {
  if (integrationDemoEnabled) return mockRoundtrip();
  return responseData<IntegrationRoundtrip>(
    await authFetch("/api/canvas/integration/mock/roundtrip", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt,
        filename: "canvas-reference.png",
        content_type: "image/png",
        content_length: 1024,
      }),
    }),
  );
}
