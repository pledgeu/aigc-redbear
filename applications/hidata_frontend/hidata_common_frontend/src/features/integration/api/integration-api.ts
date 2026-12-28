import type {
  ApiResponse,
  IntegrationMockResult,
  IntegrationStatus,
} from "@/entities/integration/model/types";
import { authFetch } from "@/shared/api/auth";

async function readApiResponse<T>(response: Response): Promise<T> {
  const payload = (await response.json()) as ApiResponse<T>;
  if (
    !response.ok ||
    !payload.success ||
    payload.code !== 200 ||
    !payload.data
  ) {
    throw new Error(payload.message || "联调接口请求失败");
  }
  return payload.data;
}

export async function fetchIntegrationStatus(): Promise<IntegrationStatus> {
  return readApiResponse<IntegrationStatus>(
    await authFetch("/api/integration/status"),
  );
}

export async function runIntegrationMock(
  prompt: string,
): Promise<IntegrationMockResult> {
  return readApiResponse<IntegrationMockResult>(
    await authFetch("/api/integration/mock/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt }),
    }),
  );
}
