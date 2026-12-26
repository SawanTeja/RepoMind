import {
  BookOpen,
  Code2,
  ExternalLink,
  FolderGit2,
  MessageSquare,
  Plus,
  RefreshCw,
  Trash2,
} from "lucide-react";
import type { Repository } from "../types";
import { StatusBadge } from "./StatusBadge";

interface RepoListProps {
  repos: Repository[];
  loading: boolean;
  onOpenConnect: () => void;
  onSelectRepo: (repo: Repository, mode: "chat" | "study") => void;
  onReindex: (repoId: string, force?: boolean) => Promise<void>;
  onDelete: (repoId: string) => Promise<void>;
}

export function RepoList({
  repos,
  loading,
  onOpenConnect,
  onSelectRepo,
  onReindex,
  onDelete,
}: RepoListProps) {
  return (
    <div className="mx-auto max-w-6xl px-6 py-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">Repositories</h1>
          <p className="mt-1 text-sm text-slate-400">
            Connect public GitHub repositories to ask grounded codebase questions or study their
            architecture and implementation.
          </p>
        </div>
        <button
          type="button"
          onClick={onOpenConnect}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white shadow-sm hover:bg-indigo-500"
        >
          <Plus className="h-4 w-4" />
          Connect Repository
        </button>
      </div>

      {loading ? (
        <div className="mt-10 grid gap-4 md:grid-cols-2">
          {[1, 2].map((i) => (
            <div
              key={i}
              className="h-44 animate-pulse rounded-xl border border-slate-800 bg-slate-900/60"
            />
          ))}
        </div>
      ) : repos.length === 0 ? (
        <div className="mt-10 rounded-xl border border-dashed border-slate-800 bg-slate-900/40 p-12 text-center">
          <FolderGit2 className="mx-auto h-10 w-10 text-slate-500" />
          <h2 className="mt-3 text-base font-medium text-slate-200">No repositories connected</h2>
          <p className="mt-1 text-sm text-slate-400">
            Paste a public GitHub URL to clone, AST-parse with Tree-sitter, and index your project.
          </p>
          <button
            type="button"
            onClick={onOpenConnect}
            className="mt-5 inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
          >
            <Plus className="h-4 w-4" />
            Connect your first repo
          </button>
        </div>
      ) : (
        <div className="mt-6 grid gap-4 md:grid-cols-2">
          {repos.map((repo) => {
            const isActive = ["pending", "cloning", "indexing"].includes(repo.status);
            const isReady = repo.status === "ready";
            const topLangs = Object.entries(repo.languages || {}).slice(0, 4);

            return (
              <div
                key={repo.id}
                className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-900/80 p-5 transition hover:border-slate-700"
              >
                <div>
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <FolderGit2 className="h-4 w-4 shrink-0 text-indigo-400" />
                        <h3 className="truncate text-base font-semibold text-white">{repo.name}</h3>
                      </div>
                      <a
                        href={repo.url}
                        target="_blank"
                        rel="noreferrer"
                        className="mt-0.5 inline-flex items-center gap-1 text-xs text-slate-400 hover:text-indigo-300"
                      >
                        <span className="truncate">{repo.url}</span>
                        <ExternalLink className="h-3 w-3 shrink-0" />
                      </a>
                    </div>
                    <StatusBadge status={repo.status} />
                  </div>

                  {repo.status_message && (
                    <p
                      className={`mt-3 text-xs ${
                        repo.status === "failed" ? "text-red-300" : "text-slate-400"
                      }`}
                    >
                      {repo.status_message}
                    </p>
                  )}

                  <div className="mt-4 flex flex-wrap items-center gap-4 text-xs text-slate-300">
                    <span>
                      <strong className="font-semibold text-white">{repo.file_count}</strong> files
                    </span>
                    <span>
                      <strong className="font-semibold text-white">{repo.chunk_count}</strong>{" "}
                      chunks
                    </span>
                    {repo.last_commit_sha && (
                      <span className="font-mono text-slate-400">
                        {repo.last_commit_sha.slice(0, 8)}
                      </span>
                    )}
                  </div>

                  {topLangs.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-1.5">
                      {topLangs.map(([lang, count]) => (
                        <span
                          key={lang}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-800 bg-slate-950/70 px-2 py-0.5 text-[11px] text-slate-300"
                        >
                          <Code2 className="h-3 w-3 text-slate-500" />
                          {lang} ({count})
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-4">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={!isReady}
                      onClick={() => onSelectRepo(repo, "chat")}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <MessageSquare className="h-3.5 w-3.5" />
                      Chat Mode
                    </button>
                    <button
                      type="button"
                      disabled={!isReady}
                      onClick={() => onSelectRepo(repo, "study")}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <BookOpen className="h-3.5 w-3.5 text-emerald-400" />
                      Study Mode
                    </button>
                  </div>

                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      disabled={isActive}
                      title="Incremental re-index"
                      onClick={() => onReindex(repo.id, false)}
                      className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white disabled:opacity-40"
                    >
                      <RefreshCw className={`h-4 w-4 ${isActive ? "animate-spin" : ""}`} />
                    </button>
                    <button
                      type="button"
                      disabled={isActive}
                      title="Delete repository"
                      onClick={() => {
                        if (window.confirm(`Delete '${repo.name}' and all its indexed data?`)) {
                          void onDelete(repo.id);
                        }
                      }}
                      className="rounded-lg p-1.5 text-slate-400 hover:bg-red-500/10 hover:text-red-400 disabled:opacity-40"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
