export type IntegrationStatus = {
  chain: string;
  status: "ok" | "degraded";
  components: Array<Record<string, unknown>>;
  storage_flows: string[];
};

export type IntegrationRoundtrip = {
  trace_id: string;
  status: "completed";
  aiend: Record<string, unknown>;
  upload_session: Record<string, unknown>;
  upload_confirmation: Record<string, unknown>;
  provider_transfer: Record<string, unknown>;
  application_server_file_bytes: 0;
};

export type ApiResponse<T> = {
  code: number;
  message: string;
  success: boolean;
  data?: T;
};
