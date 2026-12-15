import "server-only";

// API_INTERNAL_URL is the base URL of the private Python service, injected by the
// service binding in vercel.json. Paths are relative to it, so there's no leading slash.
export async function requestRescore() {
  const res = await fetch(new URL("rescore", process.env.API_INTERNAL_URL), {
    method: "POST",
    redirect: "error", // a private service call never redirects; if one does, the URL is wrong
  });
  if (!res.ok) throw new Error(`Rescore failed with ${res.status}`);
}

// "Tell me about this": the API reads the link with the scorer's reader, scores it against your
// interests, and adds it to your feed. Its errors are written for you to read.
export async function readLink(url: string): Promise<{ id: string } | { error: string }> {
  const res = await fetch(new URL("read", process.env.API_INTERNAL_URL), {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ url }),
    redirect: "error",
  });
  const body = await res.json().catch(() => ({}));
  if (res.ok) return { id: body.id };
  return { error: typeof body.detail === "string" ? body.detail : "Signal couldn't read that link. Try again." };
}
