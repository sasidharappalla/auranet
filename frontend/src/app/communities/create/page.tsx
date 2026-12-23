"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Users } from "lucide-react";
import { createCommunity, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

export default function CreateCommunityPage() {
  const router = useRouter();
  const { user, loading } = useAuth();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      const community = await createCommunity(name, description.trim());
      router.push(`/community/${community.name}`);
    } catch (err) {
      setError(errorMessage(err));
      setSaving(false);
    }
  }

  if (loading) return <div className="flex justify-center py-20"><div className="loader" /></div>;

  if (!user) {
    return (
      <p className="text-center text-aura-muted py-20">
        <Link href="/auth" className="text-aura-purple hover:underline">Sign in</Link> to create a community
      </p>
    );
  }

  return (
    <>
      <h1 className="flex items-center gap-2 text-2xl font-bold">
        <Users className="w-6 h-6" /> Create a community
      </h1>
      <p className="text-sm text-aura-muted mt-1 mb-6">
        You&apos;ll be its owner and first moderator.
      </p>

      <form onSubmit={handleSubmit} className="bg-aura-card border border-aura-border rounded-xl p-5 space-y-4">
        <label className="block text-sm font-medium">
          Name
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
            minLength={2}
            maxLength={50}
            pattern="[A-Za-z0-9_]+"
            title="Letters, numbers and underscores only"
            className="w-full mt-1.5 bg-aura-bg border border-aura-border rounded-lg px-4 py-3 text-sm font-normal
              focus:border-aura-purple outline-none transition"
          />
          <span className="block mt-1.5 text-xs font-normal text-aura-muted">
            Letters, numbers and underscores only
          </span>
        </label>

        <label className="block text-sm font-medium">
          Description
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={3}
            className="w-full mt-1.5 bg-aura-bg border border-aura-border rounded-lg px-4 py-3 text-sm font-normal
              focus:border-aura-purple outline-none resize-y transition"
          />
        </label>

        {error && (
          <p role="alert" className="text-sm text-aura-accent">
            {error}
          </p>
        )}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className="px-6 py-2 bg-aura-purple rounded-full text-sm font-semibold hover:brightness-110 transition disabled:opacity-50"
          >
            {saving ? "Creating..." : "Create community"}
          </button>
        </div>
      </form>
    </>
  );
}
