import { neon } from "@neondatabase/serverless";
import { defineTool } from "eve/tools";
import { z } from "zod";

export default defineTool({
  description: "List the past week's most relevant stories in the reader's feed, with their ids, scores, and why each matters.",
  inputSchema: z.object({}),
  async execute() {
    const sql = neon(process.env.DATABASE_URL!);
    // Dates come back as text: eve hands tool results to the model as plain JSON and rejects Date objects.
    const stories = await sql`
      select a.id, a.title, a.source, a.published_at::text as published_at, s.score, s.why
      from articles a
      join scores s on s.article_id = a.id
      where s.score is not null
        and a.published_at > now() - interval '7 days'
        and (a.source in (select name from feeds where enabled) or a.added_at is not null)
      order by s.score desc
      limit 20
    `;
    return { stories };
  },
});
