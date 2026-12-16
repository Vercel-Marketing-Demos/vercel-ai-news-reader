<p align="center">
  <img src="docs/logo.svg" width="56" height="56" alt="" />
</p>

<h1 align="center">Signal</h1>

<p align="center">
  <strong>The tech and AI news that matters to you, and why.</strong><br />
  Signal reads the sources you pick, scores every story against your interests,<br />
  and tells you in plain words why each one is worth your time.
</p>

<p align="center">
  <a href="https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2FVercel-Marketing-Demos%2Fvercel-ai-news-reader&amp;project-name=signal&amp;repository-name=signal&amp;stores=%5B%7B%22type%22%3A%22integration%22%2C%22integrationSlug%22%3A%22neon%22%2C%22productSlug%22%3A%22neon%22%2C%22protocol%22%3A%22storage%22%7D%5D"><img src="https://vercel.com/button" alt="Deploy with Vercel" /></a>
</p>

<p align="center">
  <sub>Nothing to fill in: bring a Vercel account, and the repo and database are created for you.</sub>
</p>

<br />

<!-- TODO: screenshot
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/feed-dark.png" />
  <img src="docs/feed-light.png" alt="Signal's feed: stories ranked by how much they matter to you, each with a score and a line on why" />
</picture>
-->

## What it does

**🗞️ Reads the sources you pick.** Hacker News, The Verge, AI lab blogs, Vercel, Hugging Face and more, every 15 minutes. Turn any of them on or off.

**🎯 Scores every story against your interests.** Tell Signal what you care about in your own words. A small embedding model drops what's clearly off-topic, and an LLM reads the full article for the rest: a score out of 100, why it matters to you, and the takeaways.

**🔍 Shows you the parts worth reading.** Open a story and you get the opening, then the passages Signal flagged, each with a note in the margin. The rest stays at the source, one click away.

<!-- TODO: screenshot
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/story-dark.png" />
  <img src="docs/story-light.png" alt="An open story: why it matters, key takeaways, and the article with Signal's notes beside the flagged passages" />
</picture>
-->

**💬 Lets you ask about any story.** Ask Signal waits in the corner of every page. It can read your feed, open any story, and look things up in Vercel's docs.

<!-- TODO: screenshot
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/ask-dark.png" />
  <img src="docs/ask-light.png" alt="Ask Signal answering a question about a story" />
</picture>
-->

## How it's built

One Vercel project, deployed from one `git push`: a Next.js app, a private Python API, an always-on Python worker, an AI agent and a Postgres database. Press **X-ray** in the app to see each part labeled on the real page.

```mermaid
flowchart LR
  you([You]) --> edge[CDN and Firewall]
  edge --> web[Next.js app]
  edge --> agent[Ask Signal<br/>eve agent]
  web -- service binding --> api[Python API]
  agent -- service binding --> api
  api -- rescore --> queue[[Vercel Queues]]
  queue --> scorer[Scorer daemon<br/>Python]
  sources[(News sites<br/>and feeds)] --> scorer
  scorer --> db[(Neon Postgres)]
  web --> db
  agent --> db
  scorer --> gateway{{AI Gateway}}
  agent --> gateway
  api --> db
  api --> gateway
```

| Part | What it does | Built with |
| --- | --- | --- |
| **Web app** | Renders the feed on the server, and checks for new scores every few seconds | [Next.js on Fluid Compute](https://vercel.com/docs/fluid-compute) |
| **Scorer** | Scans sources, reads each article, filters it with embeddings, and scores it | [Vercel Daemons](https://vercel.com/docs/daemons) |
| **Tell me about this** | Paste any link, PDFs included, and the private Python API reads it with the scorer's reader, scores it, and adds it to your feed. A podcast episode goes to the scorer through a queue to be transcribed first. Ask Signal can do it too | [Services](https://vercel.com/docs/services/bindings) |
| **Rescores** | When you change your interests, the web app asks the private API, which queues a rescore | [Services](https://vercel.com/docs/services/bindings) and [Vercel Queues](https://vercel.com/docs/queues) |
| **Ask Signal** | An agent whose instructions, tools and chat channel are files in `agent/` | [eve](https://eve.dev/docs) |
| **Models** | Claude Haiku scores stories, Claude Sonnet answers questions, both through one endpoint with no API keys | [AI Gateway](https://vercel.com/docs/ai-gateway) |
| **Database** | Stories, scores and your interests | [Neon, from the Marketplace](https://vercel.com/marketplace/neon) |
| **Features** | Turn parts of the app on or off without redeploying | [Vercel Flags](https://vercel.com/docs/flags) |

<!-- TODO: screenshot
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/xray-dark.png" />
  <img src="docs/xray-light.png" alt="X-ray mode: the feed zoomed out, with each part of the page connected to the Vercel product behind it" />
</picture>
-->

## After you deploy

1. **Press Visit, and tell Signal what you care about.** A new Signal opens on a welcome that asks, in a sentence or two, and offers a few topics to pick. It has already been collecting the news, so your first scored stories arrive within a minute or two.
2. **Pick your sources** in Setup's Sources tab, if you like. The main ones are already on.
3. **Build on it.** X-ray's "Make it your own" tab has three feature ideas, each with a prompt for your coding agent.

### Sharing, and what it costs you

There's no sign-in: anyone with your Signal's link can read it, change Setup and chat with Ask Signal, and **what they do is charged to your Vercel account**. To share Signal, show people the QR code in X-ray's Share tab, so they deploy their own.

Setup's How it works tab shows the AI credits you have left. To cap what your Signal can spend, set an [AI Gateway budget](https://vercel.com/docs/ai-gateway/observability-and-spend/budgets) for the project:

```bash
vercel ai-gateway budgets set project signal --amount 10 --refresh-period monthly
```

To keep it to yourself or your team, turn on [Vercel Authentication](https://vercel.com/docs/deployment-protection) for the project.

<details>
<summary><strong>What it costs</strong></summary>
<br />

Signal runs on your Vercel account, and its AI calls are billed to your AI Gateway credits.

- **Scoring** runs around the clock. Only stories that pass the embedding filter go to the LLM, and it's Haiku, the smallest model.
- **Ask Signal** uses Sonnet. Each conversation stops at $0.50, and no more than 30 start each day. Anyone with the link chats on your credits.

</details>

<details>
<summary><strong>How scoring works</strong></summary>
<br />

1. Every 15 minutes the scorer scans each source you turned on and saves new stories.
2. It reads each story's page and pulls out the article text.
3. A local embedding model ([bge-small](https://huggingface.co/BAAI/bge-small-en-v1.5)) compares the story to your interests and drops clear misses. These show as **No match**.
4. The rest go to Claude Haiku with the full article: a score, a one-line why, a short detail, two to four takeaways, and up to three passages worth reading.
5. Some sites don't let Signal read their pages. For those, Signal looks for another source covering the same news and works from that, and says so.

</details>

<details>
<summary><strong>What Signal shows from each article</strong></summary>
<br />

Signal reads the whole article to score it, but only shows the opening, the passages it flagged, and short quotes, always with a link to the source. Ask Signal can't quote the full text either.

</details>

<details>
<summary><strong>Run it locally</strong></summary>
<br />

You need Node.js 24, pnpm and Python 3.12, a Postgres connection string in `DATABASE_URL`, and the project linked with `vercel link` so AI Gateway can authenticate.

```bash
pnpm install && pnpm --dir web install
pnpm --dir web db:migrate   # create the tables
pnpm --dir web dev          # the web app, on localhost:3000
pnpm agent                  # Ask Signal
```

The scorer is written to run as a Vercel Daemon, which hands it a fresh AI Gateway token in a file. To run it locally, put the `VERCEL_OIDC_TOKEN` from `vercel env pull` in a file, then:

```bash
pip install -r backend/requirements.txt fastembed
VERCEL_OIDC_TOKEN_FILE=path/to/token python backend/worker.py
```

Tests:

```bash
python backend/check_scoring.py
python backend/check_api.py
pnpm --dir web test
```

</details>

<br />

<p align="center">
  <sub>Built on <a href="https://vercel.com">Vercel</a>. See <a href="SECURITY.md">SECURITY.md</a> for how spending and page reading are kept safe.</sub>
</p>
