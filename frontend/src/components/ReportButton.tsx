"use client";

import { useRef, useState } from "react";
import { Flag } from "lucide-react";
import { createReport, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

export const REPORT_REASONS: Record<string, string> = {
  spam: "Spam",
  harassment: "Harassment",
  hate: "Hate speech",
  misinformation: "Misinformation",
  nsfw: "Adult content",
  copyright: "Copyright",
  other: "Something else",
};

interface Props {
  target: { post_id: string } | { comment_id: string };
  author: string;
  className?: string;
}

export default function ReportButton({ target, author, className = "" }: Props) {
  const { user } = useAuth();
  const dialog = useRef<HTMLDialogElement | null>(null);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("spam");
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const [reported, setReported] = useState(false);
  const [error, setError] = useState("");

  if (!user || user.username === author) return null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSending(true);
    setError("");
    try {
      await createReport({ ...target, reason, description: note.trim() });
      setReported(true);
      dialog.current?.close();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSending(false);
    }
  }

  return (
    <>
      <button
        onClick={() => setOpen(true)}
        disabled={reported}
        className={`flex items-center text-xs font-medium text-aura-muted hover:bg-aura-bg hover:text-aura-text disabled:hover:bg-transparent disabled:hover:text-aura-muted transition ${className}`}
      >
        <Flag className="w-3.5 h-3.5" /> {reported ? "Reported" : "Report"}
      </button>

      {open && (
        <dialog
          ref={(element) => {
            dialog.current = element;
            if (element && !element.open) element.showModal();
          }}
          onClose={() => setOpen(false)}
          className="w-[calc(100%-2rem)] max-w-sm bg-aura-card border border-aura-border rounded-xl text-aura-text backdrop:bg-black/70"
        >
          <form onSubmit={handleSubmit} className="p-5">
            <h2 className="text-base font-bold mb-1">
              Report this {"post_id" in target ? "post" : "comment"}
            </h2>
            <p className="text-xs text-aura-muted mb-4">
              The moderators of this community will review it.
            </p>

            <div className="space-y-2 mb-4">
              {Object.entries(REPORT_REASONS).map(([value, label]) => (
                <label key={value} className="flex items-center gap-2.5 text-sm cursor-pointer">
                  <input
                    type="radio"
                    name="reason"
                    value={value}
                    checked={reason === value}
                    onChange={() => setReason(value)}
                    className="accent-aura-purple"
                  />
                  {label}
                </label>
              ))}
            </div>

            <textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Anything the moderators should know? (optional)"
              aria-label="Note for the moderators"
              rows={2}
              maxLength={500}
              className="w-full bg-aura-bg border border-aura-border rounded-lg px-3 py-2 text-sm
                placeholder:text-aura-muted focus:border-aura-purple outline-none resize-none"
            />

            {error && (
              <p role="alert" className="mt-3 text-sm text-aura-accent">
                {error}
              </p>
            )}

            <div className="flex justify-end gap-2 mt-4">
              <button
                type="button"
                onClick={() => dialog.current?.close()}
                className="px-4 py-2 text-sm text-aura-muted hover:text-aura-text transition"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={sending}
                className="px-5 py-2 bg-aura-purple rounded-full text-sm font-semibold hover:brightness-110 transition disabled:opacity-50"
              >
                {sending ? "Sending..." : "Send report"}
              </button>
            </div>
          </form>
        </dialog>
      )}
    </>
  );
}
