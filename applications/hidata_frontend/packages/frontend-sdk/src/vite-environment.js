/** Validate before Vite starts; local Mock never proxies API calls to real services. */
export function environmentPlugin(config, responses = {}) {
  return {
    name: "hidata-environment",
    configureServer(server) {
      if (!config.mockEnabled) return;
      server.middlewares.use((request, response, next) => {
        if (!/^\/api(?:\/|\?|$)/.test(request.url || "")) return next();
        const path = request.url.split("?")[0].replace(/\/$/, "");
        if (request.method === "GET" && Object.hasOwn(responses, path)) {
          response.statusCode = 200;
          response.setHeader("Content-Type", "application/json; charset=utf-8");
          response.setHeader("Cache-Control", "no-store");
          response.end(
            JSON.stringify({
              success: true,
              code: 200,
              message: "Local Mock",
              data: responses[path],
            }),
          );
          return;
        }
        response.statusCode = request.method === "OPTIONS" ? 204 : 501;
        response.setHeader("Content-Type", "application/json; charset=utf-8");
        response.setHeader("Cache-Control", "no-store");
        response.end(
          request.method === "OPTIONS"
            ? undefined
            : JSON.stringify({
                success: false,
                code: 501,
                message:
                  "本地 Mock 模式：此接口的演示数据尚未接入，不会转发至真实后端。",
                data: null,
              }),
        );
      });
    },
  };
}
