"use client";

import { useActionState } from "react";
import { tellMeAbout } from "./actions";

// "Tell me about this": your sources won't catch everything, so paste any link and Signal reads it,
// scores it against your interests, and adds it to your feed.
export function AddLink() {
  const [state, action, pending] = useActionState(tellMeAbout, null);
  return (
    <form action={action} className="mb-8">
      <div className="flex gap-2">
        <input
          name="url"
          type="url"
          required
          defaultValue={state?.url}
          placeholder="Paste a link for Signal to read"
          className="min-w-0 flex-1 rounded-md border border-line bg-transparent px-3 py-2 text-sm outline-none focus:border-accent"
        />
        <button
          type="submit"
          disabled={pending}
          className="shrink-0 rounded-md bg-accent px-4 py-2 text-sm font-medium text-background hover:opacity-90 disabled:opacity-60"
        >
          {pending ? "Reading…" : "Tell me about this"}
        </button>
      </div>
      {state?.error && (
        <p role="alert" className="mt-2 text-sm text-muted">
          {state.error}
        </p>
      )}
    </form>
  );
}
