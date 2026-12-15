// The Vercel product behind each part of Signal, for X-ray's notes, the steps on Setup, and Ask
// Signal's instructions (agent/instructions.ts). Each part: what it does in Signal, why it's good,
// and where to learn more.

export type Part = {
  name: string;
  what: string; // what it does in Signal; Ask Signal's instructions describe Signal from this
  why: string;
  href: string;
  logo?: { src: string; width: number; height: number }; // from public/logos, black on transparent
};

export const parts = {
  cdn: {
    name: "CDN and Firewall",
    what: "Every request to Signal lands on Vercel's global network first, where the Firewall filters out bad traffic before it reaches the app.",
    why: "Fast everywhere and protected by default, with nothing to set up.",
    href: "https://vercel.com/docs/vercel-firewall",
  },
  web: {
    name: "Next.js on Fluid Compute",
    what: "This page renders on the server for every request, reading straight from Postgres. Saving your interests runs a Server Action, a server function called right from the form.",
    why: "You write React; Vercel runs the server parts on Fluid Compute, which scales with traffic, reuses warm instances, and bills for active CPU, not idle time.",
    href: "https://vercel.com/docs/fluid-compute",
    logo: { src: "/logos/nextjs.png", width: 300, height: 64 },
  },
  neon: {
    name: "Neon Postgres, from the Marketplace",
    what: "Articles, scores, and your interests live in Neon. Adding it from the Vercel Marketplace created the database and set DATABASE_URL for every environment.",
    why: "One click instead of a separate signup, one bill, and every preview deployment gets its own copy of the database.",
    href: "https://vercel.com/marketplace/neon",
  },
  api: {
    name: "A private Python service",
    what: "Paste a link into Tell me about this, and a FastAPI service in the same project reads it with the scorer's own Python reader and scores it. A podcast episode it hands to the scorer through a queue, since only the scorer's container can transcribe audio. It also passes interest changes on to the scorer. It has no public URL: only the web app and Ask Signal reach it, through service bindings.",
    why: "Use the right language for each job, in one project and one deploy, with no keys to manage between your own services.",
    href: "https://vercel.com/docs/services/bindings",
  },
  queue: {
    name: "Vercel Queues",
    what: "The Python service puts a rescore message on a queue instead of doing the work while you wait.",
    why: "Your save returns instantly, and queued work is delivered even if a worker restarts.",
    href: "https://vercel.com/docs/queues",
  },
  daemon: {
    name: "A Vercel Daemon",
    what: "An always-on Python container scans the news every 15 minutes, reads each article, filters it with an embedding model built into the image, and handles rescore messages.",
    why: "Long-running workers deploy from the same git push as your app, with no separate infrastructure.",
    href: "https://vercel.com/docs/daemons",
  },
  gateway: {
    name: "AI Gateway",
    what: "Relevant articles are scored by an LLM through AI Gateway. The daemon signs in with its deployment's OIDC token, so there's no API key.",
    why: "One endpoint for hundreds of models, with spend tracking, fallbacks, and no provider keys to rotate.",
    href: "https://vercel.com/docs/ai-gateway",
    logo: { src: "/logos/ai-gateway.png", width: 338, height: 64 },
  },
  agent: {
    name: "An eve agent",
    what: "Ask Signal, in the corner of every page, is an eve agent: instructions, tools that read Vercel's docs and the stories in your feed, and a chat channel, all files in agent/. It deploys as its own service in this project.",
    why: "Conversations are durable and survive restarts, every run is traced in Agent Runs, and it ships with the same git push.",
    href: "https://eve.dev/docs",
    logo: { src: "/logos/eve.png", width: 204, height: 64 },
  },
  services: {
    name: "Vercel Services",
    what: "Signal is four services in one project: the Next.js site, a private Python API, the agent, and the scorer daemon.",
    why: "Each part uses the right language for its job, and they all ship together from one git push.",
    href: "https://vercel.com/docs/services",
  },
  workflow: {
    name: "Vercel Workflow",
    what: "Every conversation with the agent runs as a durable workflow that saves its progress at each step.",
    why: "A conversation survives restarts and redeploys and picks up where it left off, with no queue or state store to build.",
    href: "https://vercel.com/docs/workflow",
  },
  sandbox: {
    name: "Vercel Sandbox",
    what: "Signal's agent only reads docs, so it never opens one. Give an eve agent tools that run code, and on Vercel each conversation gets its own sandbox.",
    why: "Code the model writes runs in an isolated VM, away from your app and your data.",
    href: "https://vercel.com/docs/vercel-sandbox",
  },
  observability: {
    name: "Observability",
    what: "Logs from every service land in one place: page renders, the Python API, the scorer's scans, and every agent conversation in Agent Runs.",
    why: "When something breaks you see it across the whole app, without wiring up a logging vendor.",
    href: "https://vercel.com/docs/observability",
  },
  previews: {
    name: "Git and preview deployments",
    what: "Every pull request to this repo gets its own preview URL, with its own database branch, where the team can comment right on the page.",
    why: "Review the real thing before it ships. Merge it and production updates.",
    href: "https://vercel.com/docs/deployments/preview-deployments",
  },
  budgets: {
    name: "AI Gateway budgets",
    what: "Anyone with a Signal's link can use it, on the Vercel account that deployed it. An AI Gateway budget caps what the project can spend, and Setup's How it works tab shows the credits left. Ask Signal also stops after 30 conversations a day.",
    why: "A hard spending limit for one project, set with one command or in the dashboard, with alerts before you reach it.",
    href: "https://vercel.com/docs/ai-gateway/observability-and-spend/budgets",
  },
  flags: {
    name: "Vercel Flags",
    what: "Follow-ups sit behind a flag: turn it on in the dashboard and the tab appears, with no redeploy.",
    why: "Ship features dark, open them to whoever you choose, and turn them off in seconds, with no redeploy.",
    href: "https://vercel.com/docs/flags",
  },
  protection: {
    name: "Deployment Protection",
    what: "Signal has no sign-in of its own. To keep yours to yourself or your team, Vercel Authentication or Password Protection can stand in front of the whole app, before any page loads.",
    why: "Lock previews or production to your team in one setting, with no code.",
    href: "https://vercel.com/docs/deployment-protection",
  },
} satisfies Record<string, Part>;

// The repo, and a link that copies it into your GitHub and deploys it as a new Vercel project with a
// Neon database. Nothing to fill in. The README's Deploy button is the same link.
export const REPO = "https://github.com/Vercel-Marketing-Demos/vercel-ai-news-reader";
export const DEPLOY = `https://vercel.com/new/clone?${new URLSearchParams({
  "repository-url": REPO,
  "project-name": "signal",
  "repository-name": "signal",
  stores: JSON.stringify([{ type: "integration", integrationSlug: "neon", productSlug: "neon", protocol: "storage" }]),
})}`;

export type PartName = keyof typeof parts;
