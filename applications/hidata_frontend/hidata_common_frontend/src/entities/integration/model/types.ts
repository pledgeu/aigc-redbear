export type IntegrationComponent = {
  name: string;
  status: "ok" | "unavailable";
  url?: string | null;
  mock_enabled?: boolean | null;
  message?: string | null;
};

export type IntegrationStatus = {
  chain: string;
  status: "ok" | "degraded";
  mock_enabled: boolean;
  components: IntegrationComponent[];
};

export type IntegrationMockResult = {
  trace_id: string;
  status: "completed";
  mode: "mock";
  provider: string;
  model: string;
  output_text: string;
};

export type ApiResponse<T> = {
  code: number;
  message: string;
  success: boolean;
  data?: T;
};
