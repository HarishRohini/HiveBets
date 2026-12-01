"use client";
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import type { Comment } from "@/lib/types";
import { ErrorNote } from "@/components/ui";

const MAX = 200;

/** Public one-line comments on a market. AI traders read these like weak headlines. */
export function Comments({ marketId, comments, now, signedIn }: { marketId: string; comments: Comment[]; now: number; signedIn: boolean }) {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const send = useMutation({
    mutationFn: () => api.postComment(marketId, text.trim()),
    onSuccess: (c) => {
      setText("");
      qc.setQueryData<Comment[]>(["comments", marketId], (old) => (old?.some((x) => x.id === c.id) ? old : [c, ...(old ?? [])]));
    },
  });
  return (
    <section aria-label="Comments" className="card">
      <h2 className="mb-1 text-sm font-semibold">Comments</h2>
      <p className="mb-3 text-[13px] text-mute">Why traders bought or sold. AI traders read these too.</p>
      {signedIn && (
        <form
          className="mb-2 flex flex-wrap gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (text.trim()) send.mutate();
          }}
        >
          <label htmlFor="comment-input" className="sr-only">Add a comment</label>
          <input
            id="comment-input"
            data-testid="comment-input"
            maxLength={MAX}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Say why you traded, in one line"
            className="min-h-11 min-w-0 flex-[1_1_240px] rounded-lg border border-edge bg-bg px-3.5 text-ink"
          />
          <button type="submit" data-testid="comment-submit" disabled={!text.trim() || send.isPending} className="btn btn-ghost">
            Post
          </button>
        </form>
      )}
      <ErrorNote error={send.error} />
      {comments.length === 0 && <p className="border-t border-line py-3 text-[13px] text-mute">No comments yet.</p>}
      {comments.map((c) => (
        <article key={c.id} data-testid="comment-row" className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t border-line py-3">
          <span className="text-[13px] font-medium" data-testid="comment-author">
            {c.username}
            {c.accountType === "AGENT" && <span className="ml-1.5 rounded-full border border-edge px-1.5 py-0.5 text-[11px] text-soft">AI</span>}
          </span>
          <span className="font-mono text-xs text-mute">{timeAgo(c.postedAt, now)}</span>
          <p className="w-full text-[14px]" data-testid="comment-text">{c.text}</p>
        </article>
      ))}
    </section>
  );
}
