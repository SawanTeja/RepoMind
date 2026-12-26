import {
  FileCode2,
  Layers,
  Loader2,
  MessageCircleQuestion,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import type {
  ArchitectureContent,
  Citation,
  Repository,
  StudyArtifact,
  StudyContextPayload,
} from "../../types";

interface ArchitectureTabProps {
  repo: Repository;
  onSelectCitation: (citation: Citation) => void;
  onAskFollowUp: (ctx: StudyContextPayload) => void;
}

export function ArchitectureTab({
  repo,
  onSelectCitation,
  onAskFollowUp,
}: ArchitectureTabProps) {
  const [artifact, setArtifact] = useState<StudyArtifact<ArchitectureContent> | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadArchitecture = useCallback(
    async (refresh = false) => {
      setLoading(true);
      setError(null);
      try {
        const res = await api.getArchitecture(repo.id, refresh);
        setArtifact(res);
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Failed to generate architecture overview");
      } finally {
        setLoading(false);
      }
    },
    [repo.id]
  );

  useEffect(() => {
    setArtifact(null);
    setError(null);
  }, [repo.id]);

  if (!artifact && !loading) {
    return (
      <div className="mx-auto max-w-2xl rounded-xl border border-slate-800 bg-slate-900/60 p-8 text-center">
        <Layers className="mx-auto h-9 w-9 text-emerald-400" />
        <h2 className="mt-3 text-lg font-semibold text-white">Repository Architecture Walkthrough</h2>
        <p className="mt-1.5 text-sm text-slate-400">
          Generate a grounded overview of {repo.name}&apos;s modules, tech stack, directory layout,
          data flow, entrypoints, and key implementation highlights. Results are cached per commit.
        </p>
        {error && (
          <div className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-300">
            {error}
          </div>
        )}
        <button
          type="button"
          onClick={() => void loadArchitecture(false)}
          className="mt-5 inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-emerald-500"
        >
          <Sparkles className="h-4 w-4" />
          Generate Architecture Overview
        </button>
      </div>
    );
  }

  if (loading && !artifact) {
    return (
      <div className="flex items-center justify-center py-20 text-sm text-slate-400">
        <Loader2 className="mr-2 h-5 w-5 animate-spin text-emerald-400" />
        Analyzing repository structure, manifests, and symbols...
      </div>
    );
  }

  if (!artifact) return null;
  const data = artifact.content;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-white">{artifact.title}</h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Commit <code className="font-mono">{artifact.commit_sha.slice(0, 8)}</code>
            {artifact.cached ? " · Served from cache" : " · Freshly generated"}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() =>
              onAskFollowUp({
                artifact_type: "architecture",
                title: artifact.title,
                excerpt: data.summary,
              })
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-300 hover:bg-indigo-500/25"
          >
            <MessageCircleQuestion className="h-3.5 w-3.5" />
            Ask Follow-Up
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadArchitecture(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Regenerate
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-300">
          {error}
        </div>
      )}

      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-emerald-400">Summary</h3>
        <p className="mt-2 text-sm leading-relaxed text-slate-200">{data.summary}</p>

        {data.tech_stack?.length > 0 && (
          <div className="mt-4 flex flex-wrap gap-1.5">
            {data.tech_stack.map((tech) => (
              <span
                key={tech}
                className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200"
              >
                {tech}
              </span>
            ))}
          </div>
        )}
      </section>

      {data.components?.length > 0 && (
        <section>
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Core Components
          </h3>
          <div className="grid gap-3 md:grid-cols-2">
            {data.components.map((comp) => (
              <div
                key={comp.name}
                className="rounded-xl border border-slate-800 bg-slate-900/60 p-4"
              >
                <h4 className="font-semibold text-white">{comp.name}</h4>
                <p className="mt-1 text-xs leading-relaxed text-slate-300">{comp.purpose}</p>
                {comp.key_files?.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {comp.key_files.map((fp) => (
                      <span
                        key={fp}
                        className="rounded bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-indigo-300"
                      >
                        {fp}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Data &amp; Execution Flow
          </h3>
          <p className="mt-2 text-sm leading-relaxed text-slate-300">{data.data_flow}</p>

          {data.key_entrypoints?.length > 0 && (
            <div className="mt-4">
              <div className="text-xs font-medium text-slate-400">Key Entrypoints</div>
              <ul className="mt-1.5 space-y-1 font-mono text-xs text-indigo-300">
                {data.key_entrypoints.map((ep) => (
                  <li key={ep}>• {ep}</li>
                ))}
              </ul>
            </div>
          )}
        </section>

        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Directory Guide
          </h3>
          <ul className="mt-2 space-y-1.5 text-xs text-slate-300">
            {(data.directory_guide || []).map((entry) => (
              <li key={entry} className="leading-relaxed">
                • {entry}
              </li>
            ))}
          </ul>
        </section>
      </div>

      {data.implementation_highlights?.length > 0 && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Important Implementation Details
          </h3>
          <ul className="mt-2 space-y-2 text-sm text-slate-200">
            {data.implementation_highlights.map((item) => (
              <li key={item} className="leading-relaxed">
                • {item}
              </li>
            ))}
          </ul>
        </section>
      )}

      {data.citations?.length > 0 && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
          <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Grounded Sources
          </div>
          <div className="flex flex-wrap gap-2">
            {data.citations.map((cite, idx) => (
              <button
                key={`${cite.chunk_id}-${idx}`}
                type="button"
                onClick={() => onSelectCitation(cite)}
                className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 font-mono text-xs text-indigo-300 hover:border-indigo-500"
              >
                <FileCode2 className="h-3.5 w-3.5" />
                {cite.file_path}:{cite.start_line}-{cite.end_line}
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
