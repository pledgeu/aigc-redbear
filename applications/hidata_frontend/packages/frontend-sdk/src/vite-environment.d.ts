import type { FrontendEnvironment } from "./environment.js";
export function environmentPlugin(
  config: FrontendEnvironment,
  responses?: Record<string, unknown>,
): {
  name: string;
  configureServer(server: {
    middlewares: {
      use(
        handler: (
          request: { url?: string; method?: string },
          response: {
            statusCode: number;
            setHeader(name: string, value: string): void;
            end(body?: string): void;
          },
          next: () => void,
        ) => void,
      ): unknown;
    };
  }): void;
};
