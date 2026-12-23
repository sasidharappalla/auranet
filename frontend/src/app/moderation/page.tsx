"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import { Ban, Check, History, Inbox, Lock, Shield, Trash2, Undo2 } from "lucide-react";
import { createModAction, dismissReport, errorMessage, getModLog, getReviewQueue } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { REPORT_REASONS } from "@/components/ReportButton";

dayjs.extend(relativeTime);

interface ReportedItem {
  report_id: string;
  report_count: number;
  reasons: string[];
  notes: string[];
  first_reported_at: string;
  post_id: string | null;
  comment_id: string | null;
  community_name: string | null;
  post_title: string | null;
  content: string | null;
  is_locked: boolean;
  author_id: string;
  author_username: string;
}

interface ModAction {
  id: string;
  action_type: string;
  target_post: string | null;
  target_user: string | null;
  reason: string;
  created_at: string;
  moderator_username: string;
  target_username: string | null;
  community_name: string | null;
  post_title: string | null;
}

type Run = (action: () => Promise<unknown>) => void;

const ACTION_TEXT: Record<string, string> = {
  remove_post: "removed a post by",
  lock_post: "locked a thread by",
  unlock_post: "unlocked a thread by",
  pin_post: "pinned a post by",
  remove_comment: "removed a comment by",
  lock_comment: "locked a comment by",
  ban_user: "banned",
  unban_user: "unbanned",
  keep_post: "kept a post by",
  keep_comment: "kept a comment by",
  keep_user: "dismissed a report about",
};

// These change nothing, so a lock or ban made before them is still in force.
const NO_EFFECT = ["pin_post", "keep_post", "keep_user"];

const UNDO: Record<string, string> = { lock_post: "unlock_post", ban_user: "unban_user" };

/** Locks and bans still in force: only the latest action on each post or account counts. */
function findUndoable(log: ModAction[]) {
  const seen = new Set<string>();
  const undoable = new Set<string>();
  for (const entry of log) {
    const target = entry.target_post ?? entry.target_user;
    if (!target || NO_EFFECT.includes(entry.action_type) || seen.has(target)) continue;
    seen.add(target);
    if (entry.action_type in UNDO) undoable.add(entry.id);
  }
  return undoable;
}

const BUTTON =
  "flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border border-aura-border text-aura-text transition disabled:opacity-50";

function QueueItem({ item, isStaff, busy, run }: { item: ReportedItem; isStaff: boolean; busy: boolean; run: Run }) {
  const kind = item.comment_id ? "comment" : item.post_id ? "post" : "user";
  const counts: Record<string, number> = {};
  for (const reason of item.reasons) {
    const label = REPORT_REASONS[reason] ?? reason;
    counts[label] = (counts[label] ?? 0) + 1;
  }
  const reason = Object.keys(counts).join(", ");

  function remove() {
    if (!window.confirm(`Remove this ${kind}? This can't be undone.`)) return;
    run(() =>
      createModAction(
        item.comment_id
          ? { action_type: "remove_comment", target_comment: item.comment_id, reason }
          : { action_type: "remove_post", target_post: item.post_id!, reason }
      )
    );
  }

  function ban() {
    if (!window.confirm(`Ban u/${item.author_username} from all of AuraNet?`)) return;
    run(() => createModAction({ action_type: "ban_user", target_user: item.author_id, reason }));
  }

  return (
    <li className="bg-aura-card border border-aura-border rounded-xl p-4">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-aura-muted">
        <span className="font-semibold text-aura-text capitalize">{kind}</span>
        <span>{kind !== "user" && "by "}u/{item.author_username}</span>
        {item.community_name && (
          <span>
            in{" "}
            <Link href={`/community/${item.community_name}`} className="hover:text-aura-purple-light transition">
              a/{item.community_name}
            </Link>
          </span>
        )}
        <span>first reported {dayjs(item.first_reported_at).fromNow()}</span>
        <span className="ml-auto font-semibold text-aura-accent">
          {item.report_count} {item.report_count === 1 ? "report" : "reports"}
        </span>
      </div>

      {item.post_id && (
        <Link
          href={`/post/${item.post_id}`}
          className="block mt-2 text-base font-semibold leading-snug break-words hover:text-aura-purple-light transition"
        >
          {kind === "comment" && <span className="font-normal text-aura-muted">On </span>}
          {item.post_title}
        </Link>
      )}
      {item.content && (
        <p className="mt-1 text-sm text-aura-text/80 whitespace-pre-line break-words line-clamp-6">{item.content}</p>
      )}

      <div className="flex flex-wrap gap-1.5 mt-3">
        {Object.entries(counts).map(([label, count]) => (
          <span key={label} className="px-2 py-0.5 rounded-full bg-aura-accent/15 text-[11px] font-medium text-aura-accent">
            {label}{count > 1 && ` × ${count}`}
          </span>
        ))}
      </div>
      {item.notes.map((note, i) => (
        <p key={i} className="mt-2 text-xs text-aura-text/70 break-words">
          Reporter&apos;s note: &ldquo;{note}&rdquo;
        </p>
      ))}

      <div className="flex flex-wrap items-center gap-2 mt-4">
        {kind !== "user" && (
          <button onClick={remove} disabled={busy} className={`${BUTTON} hover:border-aura-accent hover:text-aura-accent`}>
            <Trash2 className="w-3.5 h-3.5" /> Remove {kind}
          </button>
        )}
        {item.post_id &&
          (item.is_locked ? (
            <span className="flex items-center gap-1.5 px-1 text-xs text-aura-gold">
              <Lock className="w-3.5 h-3.5" /> Thread locked
            </span>
          ) : (
            <button
              onClick={() => run(() => createModAction({ action_type: "lock_post", target_post: item.post_id!, reason }))}
              disabled={busy}
              className={`${BUTTON} hover:border-aura-gold hover:text-aura-gold`}
            >
              <Lock className="w-3.5 h-3.5" /> Lock thread
            </button>
          ))}
        {isStaff && (
          <button onClick={ban} disabled={busy} className={`${BUTTON} hover:border-aura-accent hover:text-aura-accent`}>
            <Ban className="w-3.5 h-3.5" /> Ban user
          </button>
        )}
        <button
          onClick={() => run(() => dismissReport(item.report_id, reason))}
          disabled={busy}
          className={`${BUTTON} ml-auto hover:border-emerald-500 hover:text-emerald-400`}
        >
          <Check className="w-3.5 h-3.5" /> {kind === "user" ? "Dismiss" : `Keep ${kind}`}
        </button>
      </div>
    </li>
  );
}

function LogEntry({ entry, canUndo, busy, run }: { entry: ModAction; canUndo: boolean; busy: boolean; run: Run }) {
  const target = entry.target_post ? { target_post: entry.target_post } : { target_user: entry.target_user! };
  return (
    <li className="flex items-start gap-3 px-4 py-3">
      <div className="flex-1 min-w-0">
        <p className="text-sm break-words">
          <span className="font-semibold">u/{entry.moderator_username}</span>{" "}
          {ACTION_TEXT[entry.action_type] ?? entry.action_type}{" "}
          <span className="font-semibold">u/{entry.target_username ?? "[deleted]"}</span>
          {entry.post_title && (
            <span className="text-aura-muted">
              {entry.action_type.endsWith("_comment") ? " on " : ": "}
              {entry.post_title}
            </span>
          )}
        </p>
        <p className="mt-0.5 text-xs text-aura-muted">
          {[entry.community_name && `a/${entry.community_name}`, entry.reason, dayjs(entry.created_at).fromNow()]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </div>
      {canUndo && (
        <button
          onClick={() => run(() => createModAction({ action_type: UNDO[entry.action_type], ...target }))}
          disabled={busy}
          className={`${BUTTON} shrink-0 hover:border-aura-purple-light hover:text-aura-purple-light`}
        >
          <Undo2 className="w-3.5 h-3.5" /> {entry.action_type === "ban_user" ? "Unban" : "Unlock"}
        </button>
      )}
    </li>
  );
}

function Message({ icon, children }: { icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 py-16 text-center text-sm text-aura-muted">
      {icon}
      {children}
    </div>
  );
}

export default function ModerationPage() {
  const { user, loading: signingIn } = useAuth();
  const [tab, setTab] = useState<"queue" | "log">("queue");
  const [queue, setQueue] = useState<ReportedItem[]>([]);
  const [log, setLog] = useState<ModAction[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "failed" | "not-moderator">("loading");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [items, entries] = await Promise.all([getReviewQueue(), getModLog()]);
      setQueue(items);
      setLog(entries);
      setState("ready");
    } catch (err: any) {
      setError(errorMessage(err));
      setState(err.response?.status === 403 ? "not-moderator" : "failed");
    }
  }, []);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  // Every button goes through here, so the queue and the log always match the server.
  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    await action().catch((err) => setError(errorMessage(err)));
    await load();
    setBusy(false);
  }

  const undoable = findUndoable(log);

  return (
    <>
      <h1 className="flex items-center gap-2 text-2xl font-bold">
        <Shield className="w-6 h-6" /> Moderation
      </h1>

      {!signingIn && !user ? (
        <Message icon={<Shield className="w-10 h-10" />}>
          <p>
            <Link href="/auth" className="text-aura-purple-light hover:underline">Sign in</Link> to moderate your communities
          </p>
        </Message>
      ) : state === "loading" ? (
        <div className="flex justify-center py-16"><div className="loader" /></div>
      ) : state === "not-moderator" ? (
        <Message icon={<Shield className="w-10 h-10" />}>
          <p>You don&apos;t moderate any communities yet. Create one, and its reports will show up here.</p>
          <Link href="/communities/create" className="px-5 py-2 bg-aura-purple rounded-full font-semibold text-white hover:brightness-110 transition">
            Create a community
          </Link>
        </Message>
      ) : state === "failed" ? (
        <Message icon={<Shield className="w-10 h-10" />}>
          <p role="alert">{error}</p>
          <button onClick={() => { setState("loading"); setError(""); load(); }} className={BUTTON}>Try again</button>
        </Message>
      ) : (
        <>
          <div className="flex gap-1 mt-4 mb-4">
            {([["queue", `Queue (${queue.length})`, Inbox], ["log", "Log", History]] as const).map(([key, label, Icon]) => (
              <button
                key={key}
                onClick={() => setTab(key)}
                aria-pressed={tab === key}
                className={`flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-medium transition ${
                  tab === key ? "bg-aura-purple/20 text-aura-purple-light" : "text-aura-muted hover:bg-aura-card"
                }`}
              >
                <Icon className="w-4 h-4" /> {label}
              </button>
            ))}
          </div>

          {error && (
            <p role="alert" className="mb-4 p-3 rounded-lg bg-aura-accent/10 text-sm text-aura-accent">
              {error}
            </p>
          )}

          {tab === "queue" ? (
            queue.length === 0 ? (
              <Message icon={<Check className="w-10 h-10 text-emerald-500" />}>
                <p>Nothing to review.</p>
              </Message>
            ) : (
              <ul className="space-y-3">
                {queue.map((item) => (
                  <QueueItem
                    key={item.report_id}
                    item={item}
                    isStaff={user?.role === "admin" || user?.role === "moderator"}
                    busy={busy}
                    run={run}
                  />
                ))}
              </ul>
            )
          ) : log.length === 0 ? (
            <Message icon={<History className="w-10 h-10" />}>
              <p>No moderation actions yet.</p>
            </Message>
          ) : (
            <ul className="bg-aura-card border border-aura-border rounded-xl divide-y divide-aura-border">
              {log.map((entry) => (
                <LogEntry key={entry.id} entry={entry} canUndo={undoable.has(entry.id)} busy={busy} run={run} />
              ))}
            </ul>
          )}
        </>
      )}
    </>
  );
}
