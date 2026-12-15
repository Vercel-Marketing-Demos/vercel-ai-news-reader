"use server";

import { redirect } from "next/navigation";
import { readLink } from "@/lib/backend";

// Opens the story at the top of Latest, where a link you just added lands.
export async function tellMeAbout(_: unknown, formData: FormData) {
  const url = String(formData.get("url")).trim();
  const result = await readLink(url);
  if ("error" in result) return { url, error: result.error };
  redirect(`/?sort=latest&story=${result.id}`);
}
