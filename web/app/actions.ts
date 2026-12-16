"use server";

import { redirect } from "next/navigation";
import { readLink } from "@/lib/backend";

// Opens the story at the top of Added by you. A link Signal already had keeps its date, so in the
// other views it can land far down the feed.
export async function tellMeAbout(_: unknown, formData: FormData) {
  const url = String(formData.get("url")).trim();
  const result = await readLink(url);
  if ("error" in result) return { url, error: result.error };
  redirect(`/?sort=added&story=${result.id}`);
}
