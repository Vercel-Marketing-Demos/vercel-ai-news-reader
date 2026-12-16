import { defineTool } from "eve/tools";
import { z } from "zod";

// Reads any link the visitor gives, through Signal's private Python API (bound to this service in
// vercel.ts). The API uses the scorer's reader, which refuses private addresses, so the guide can
// read the open web without reaching anything inside it. It's capped per day, like pasting a link
// into the feed.
export default defineTool({
  description:
    "Read a link the visitor gives you: Signal reads the page, scores it against the reader's interests, and adds it to their feed. Returns the story's id, score, and why it matters. For a podcast episode it returns listening: true and no score yet: Signal transcribes the episode first, and the score appears in the feed in a minute or so.",
  inputSchema: z.object({ url: z.string().url().max(2000).describe("The full link, starting with https://.") }),
  async execute({ url }) {
    const res = await fetch(new URL("read", process.env.API_INTERNAL_URL), {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ url }),
      redirect: "error",
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Signal couldn't read that link.");
    return body;
  },
});
