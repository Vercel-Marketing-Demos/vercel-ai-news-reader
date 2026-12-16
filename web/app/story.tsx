import type { CSSProperties } from "react";
import { refresh } from "next/cache";
import { EXCERPT_CHARS, addFollowUp, removeAddedStory, type FeedItem, type Paragraph } from "@/lib/db";
import { followUpsFlag } from "@/flags";
import { hue } from "@/lib/hue";
import { timeAgo } from "@/lib/time";
import { AskAbout } from "./guide";

// Each story opens like a drawer: the rest of why it matters and its key takeaways, the photo and
// the publisher's summary, then the opening of the article and each paragraph Signal flagged, with
// its note in the margin. The rest of the article stays at the source, one click away.
const FOLLOW_UPS = ["Tell my team about this", "Read the full story later", "Bring this up in our next meeting"];

// Score tiers, shown by the ring's color: must read, worth a look, and the rest.
const MUST_READ = 80;
const WORTH_A_LOOK = 60;

// How much room a story gets. The feed leads with its top story and a big photo, then two cards side
// by side (rows on phones), then rows. Open cards span the full width, so the article has room.
export type StorySize = "lead" | "card" | "row";

async function followUp(formData: FormData) {
  "use server";
  if (!(await followUpsFlag())) throw new Error("Follow-ups are turned off");
  await addFollowUp(String(formData.get("article")), String(formData.get("preset") ?? formData.get("task") ?? ""));
  refresh();
}

async function remove(formData: FormData) {
  "use server";
  await removeAddedStory(String(formData.get("article")));
  refresh();
}

// `followUps`: show the follow-up action. The page passes it when the flag is on. `open`: start open,
// as a story you just added does.
export function Story({
  item,
  followUps = false,
  size = "row",
  open = false,
}: { item: FeedItem; followUps?: boolean; size?: StorySize; open?: boolean }) {
  const hasMore = Boolean(item.detail) || item.takeaways.length > 0;
  const clamp = { lead: "", card: "line-clamp-3", row: "line-clamp-2" }[size];
  return (
    <li className={size === "card" ? "sm:has-[details[open]]:col-span-2" : "sm:col-span-2"}>
      <details name="story" open={open} className="drawer group h-full rounded-xl border border-line">
        <summary
          className={`block cursor-pointer list-none p-5 hover:bg-surface/50 [&::-webkit-details-marker]:hidden ${
            hasMore ? "group-open:pb-0" : ""
          }`}
        >
          {item.image && size !== "row" && (
            <Photo
              src={item.image}
              className={`mb-4 w-full rounded-lg group-open:hidden ${size === "lead" ? "h-48 sm:h-72" : "hidden h-40 sm:block"}`}
            />
          )}
          <div className="flex gap-4">
            <Badge item={item} />
            <div className="min-w-0 flex-1">
              {size === "lead" && (item.score ?? 0) >= MUST_READ && <p className="text-xs font-medium text-accent">Must read</p>}
              <h2 className={`font-serif leading-snug font-medium ${size === "lead" ? "text-2xl sm:text-3xl" : "text-lg"}`}>
                {item.title}
              </h2>
              <Meta item={item} />
              {item.why && (
                <p
                  data-xray="why"
                  className={`-ml-15 mt-3 rounded-md bg-accent/8 px-3 py-2 text-sm sm:ml-0 ${hasMore ? "group-open:rounded-b-none" : ""}`}
                >
                  {/* Clamped inside the padding, so a cut-off line never peeks into it. */}
                  <span className={`group-open:line-clamp-none ${clamp}`}>
                    <span className="font-medium text-accent">Why it matters to you: </span>
                    {item.why}
                  </span>
                </p>
              )}
            </div>
            {item.image && (
              <Photo
                src={item.image}
                className={`h-14 w-14 shrink-0 rounded-md group-open:hidden sm:h-20 sm:w-32 ${
                  size === "lead" ? "hidden" : size === "card" ? "sm:hidden" : ""
                }`}
              />
            )}
          </div>
        </summary>

        <div className="grid gap-x-8 gap-y-5 px-5 pb-6 sm:pl-20 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          {/* The rest of "why it matters" continues the box on the card, so it reads as one block. On phones
              the box on the card reaches under the score badge (-ml-15: the badge's width plus the gap), so
              both halves share the same edges. */}
          {hasMore && (
            <div className="space-y-3 rounded-b-md bg-accent/8 px-3 pt-1 pb-3 text-sm lg:col-span-2">
              {item.detail && <p>{item.detail}</p>}
              {item.takeaways.length > 0 && (
                <ul className="list-disc space-y-1 pl-4">
                  {item.takeaways.map((takeaway) => (
                    <li key={takeaway}>{takeaway}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {item.headlineOnly && (
            <p className="text-sm text-muted lg:col-span-2">
              {item.coverage
                ? `Signal can't read this page, so this comes from ${item.coverage.source}'s coverage of the same news.`
                : "Signal can't read this page, so it only has the headline and summary."}
            </p>
          )}
          {/* The article itself, framed apart from Signal's take above it: a panel that slides out from
              under the card, with a soft shadow along its top edge. Subtitle and byline, then the photo,
              as a news page lays them out; then the paragraphs, with Signal's notes in the margin. */}
          <article className="grid gap-x-8 gap-y-5 rounded-lg border border-line p-5 shadow-[inset_0_12px_12px_-12px_color-mix(in_srgb,var(--foreground)_20%,transparent)] lg:col-span-2 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            {(item.description || item.author) && (
              <div className="space-y-1 lg:col-span-2">
                {item.description && <p className="text-lg leading-snug">{item.description}</p>}
                {item.author && <p className="text-sm text-muted">By {item.author}</p>}
              </div>
            )}
            {item.image && <Photo src={item.image} className="aspect-[2/1] w-full rounded-lg lg:col-span-2" />}
            {(item.reading.length > 0 ? item.reading : opening(item.excerpt)).map((paragraph, index) => (
              <Passage key={index} paragraph={paragraph} />
            ))}
          </article>

          <div className="flex flex-wrap items-center gap-3 pt-2 lg:col-span-2">
            <AskAbout
              story={{ id: item.id, title: item.title }}
              className="rounded-md bg-accent px-4 py-2 text-sm font-medium text-background hover:opacity-90"
            />
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer"
              className="rounded-md border border-line px-4 py-2 text-sm font-medium hover:border-accent"
            >
              Read the full story at {item.source} ↗
            </a>
            {item.coverage && (
              <a href={item.coverage.url} target="_blank" rel="noreferrer" className="text-sm font-medium text-accent hover:underline">
                {item.coverage.source}&apos;s coverage ↗
              </a>
            )}
            {item.addedByYou && (
              <form action={remove} className="ml-auto">
                <input type="hidden" name="article" value={item.id} />
                <button className="text-sm text-muted hover:text-foreground">Remove</button>
              </form>
            )}
          </div>

          {followUps && (
            <form action={followUp} className="flex flex-wrap items-center gap-2 border-t border-line pt-4 text-sm lg:col-span-2">
              <input type="hidden" name="article" value={item.id} />
              <span className="text-muted">Follow up:</span>
              <input
                name="task"
                maxLength={200}
                placeholder="Write your own"
                className="min-w-40 flex-1 rounded-md border border-line bg-transparent px-3 py-1.5 outline-none focus:border-accent"
              />
              {/* Before the presets, so pressing Enter in the field adds what you typed. */}
              <button className="rounded-md border border-line px-3 py-1.5 font-medium hover:border-accent">Add</button>
              <span className="text-muted">or</span>
              {FOLLOW_UPS.map((preset) => (
                <button key={preset} name="preset" value={preset} className="rounded-full border border-line px-3 py-1.5 hover:border-accent">
                  {preset}
                </button>
              ))}
            </form>
          )}
        </div>
      </details>
    </li>
  );
}

// The excerpt as whole paragraphs: drop the last one if the excerpt cut it off.
function opening(excerpt: string): Paragraph[] {
  const paragraphs = excerpt.split("\n").filter((text) => text.trim());
  if (excerpt.length >= EXCERPT_CHARS && paragraphs.length > 1) paragraphs.pop();
  return paragraphs.map((text) => ({ text, gap: false }));
}

// One paragraph of the article, with its key passage marked and Signal's note beside it (below it
// on narrow screens), joined by a short line across the column gap.
function Passage({ paragraph: { text, gap, mark, note } }: { paragraph: Paragraph }) {
  return (
    <>
      <div className="lg:col-start-1">
        {gap && <p className="mb-5 text-center tracking-[0.5em] text-muted">···</p>}
        <p className="leading-relaxed">
          {mark ? (
            <>
              {text.slice(0, mark[0])}
              <mark className="rounded bg-accent/15 px-0.5 text-foreground">{text.slice(mark[0], mark[1])}</mark>
              {text.slice(mark[1])}
            </>
          ) : (
            text
          )}
        </p>
      </div>
      {note && (
        <p className="relative -mt-2 border-l-2 border-accent pl-3 text-sm lg:mt-0 lg:self-center lg:border-0 lg:pl-0 lg:before:absolute lg:before:top-2.5 lg:before:right-full lg:before:mr-2 lg:before:h-px lg:before:w-6 lg:before:bg-accent">
          <span className="font-medium text-accent">Signal: </span>
          {note}
        </p>
      )}
    </>
  );
}

// Photos load straight from the publisher, lazily. next/image would have to allow every host,
// which would turn the image optimizer into an open proxy.
function Photo({ src, className }: { src: string; className: string }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={src} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer" className={`bg-surface object-cover ${className}`} />
  );
}

// Where it's from and when, and the interests it matched, each in its own color.
function Meta({ item }: { item: FeedItem }) {
  const via = item.coverage ? `via ${item.coverage.source}` : item.headlineOnly ? "Headline only" : null;
  const added = item.addedByYou ? "Added by you" : null;
  const audio = item.fromAudio ? "From the audio" : item.listening ? "Listening to the episode…" : null;
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
      <span className="flex items-center gap-1.5">
        <span
          aria-hidden
          className="tint flex h-4 w-4 items-center justify-center rounded text-[10px] font-semibold"
          style={{ "--hue": hue(item.source) } as CSSProperties}
        >
          {item.source[0]}
        </span>
        {[item.source, timeAgo(item.published_at), via, added, audio].filter(Boolean).join(" · ")}
      </span>
      {item.topics.map((topic) => (
        <span key={topic} className="tint rounded-full px-2 py-0.5" style={{ "--hue": hue(topic) } as CSSProperties}>
          {topic}
        </span>
      ))}
    </div>
  );
}

// A score as a ring that fills to it, colored by tier; or why there isn't one: the quick check said
// it's not a match, or it hasn't been checked yet.
function Badge({ item }: { item: FeedItem }) {
  if (item.status !== "scored" || item.score === null) {
    return (
      <span
        data-xray="score"
        title={item.status === "pending" ? "Not scored yet" : undefined}
        className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full border-3 border-line text-center text-[10px] leading-tight text-muted"
      >
        {item.status === "pending" ? "…" : "No match"}
      </span>
    );
  }
  const score = item.score;
  const tier = score >= MUST_READ ? "text-accent" : score >= WORTH_A_LOOK ? "text-accent/45" : "text-muted/60";
  return (
    <span
      data-xray="score"
      className={`relative flex h-11 w-11 shrink-0 items-center justify-center text-sm font-semibold ${score < WORTH_A_LOOK ? "text-muted" : ""}`}
    >
      <svg viewBox="0 0 44 44" aria-hidden className={`absolute inset-0 -rotate-90 ${tier}`}>
        <circle cx="22" cy="22" r="20" fill="none" strokeWidth="3" className="stroke-line" />
        <circle
          cx="22"
          cy="22"
          r="20"
          fill="none"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinecap="round"
          pathLength={100}
          strokeDasharray={`${score} 100`}
        />
      </svg>
      {score}
    </span>
  );
}
