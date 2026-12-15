import { withEve } from "eve/vercel";

// One project, four parts: the Next.js app, a private Python API, the scorer daemon, and the
// guide agent in agent/. withEve adds the agent as its own service and routes /eve/v1/* to it.
// The API and the scorer share backend/, so both use the same reader and one requirements.txt.
const api = { type: "service", service: "api", format: "url", env: "API_INTERNAL_URL" } as const;

const config = await withEve({
  services: {
    web: {
      framework: "nextjs", // stated explicitly, since the project now holds an eve agent too
      root: "web/",
      bindings: [api],
    },
    api: {
      root: "backend/",
      entrypoint: "api:app",
    },
  },
  routes: [{ src: "^(.*)$", destination: { type: "service", service: "web" } }],
  daemons: {
    scorer: {
      root: "backend/",
      entrypoint: "Dockerfile",
      instances: { iad1: 1 },
    },
  },
});

// withEve has no bindings option, so give Ask Signal's service (whatever withEve names it) its
// private line to the API here.
export default {
  ...config,
  services: Object.fromEntries(
    Object.entries(config.services).map(([name, service]) => [
      name,
      service.framework === "eve" ? { ...service, bindings: [api] } : service,
    ]),
  ),
};
