import {
  ArrowLeft,
  BookOpen,
  BrainCircuit,
  MessageSquare,
  RefreshCw,
} from "lucide-react";
import type { ReactNode } from "react";
import type { HealthResponse, Repository } from "../types";
import { StatusBadge } from "./StatusBadge";

interface LayoutProps {
  health: HealthResponse | null;
  selectedRepo: Repository | null;
  mode: "chat" | "study";
  onBackToRepos: () => void;
  onModeChange: (mode: "chat" | "study") => void;
  onReindexSelected?: () => void;
  children: ReactNode;
}

export function Layout({
  health,
  selectedRepo,
  mode,
  onBackToRepos,
  onModeChange,
  onReindexSelected,
  children,
}: LayoutProps) {
  return (
    <div className="flex h-screen flex-col bg-slate-950 text-slate-100">
      <header className="flex h-14 shrink-0 items-center justify-between border-b border-slate-800 bg-slate-900/90 px-4 backdrop-blur-xs">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={onBackToRepos}
            className="flex items-center gap-2 rounded-lg px-2 py-1 text-left hover:bg-slate-800"
          >
            <BrainCircuit className="h-5 w-5 text-indigo-400" />
            <span className="font-semibold tracking-tight text-white">RepoMind</span>
          </button>

          {selectedRepo && (
            <>
              <span className="text-slate-600">/</span>
              <button
                type="button"
                onClick={onBackToRepos}
                title="All Repositories"
                className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Repos
              </button>
              <span className="truncate text-sm font-medium text-slate-200">
                {selectedRepo.name}
              </span>
              <StatusBadge status={selectedRepo.status} />
            </>
          )}
        </div>

        <div className="flex items-center gap-3">
          {selectedRepo && (
            <>
              <div className="flex rounded-lg border border-slate-800 bg-slate-950 p-0.5">
                <button
                  type="button"
                  onClick={() => onModeChange("chat")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition ${
                    mode === "chat"
                      ? "bg-indigo-600 text-white"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  <MessageSquare className="h-3.5 w-3.5" />
                  Chat Mode
                </button>
                <button
                  type="button"
                  onClick={() => onModeChange("study")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition ${
                    mode === "study"
                      ? "bg-emerald-600 text-white"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  <BookOpen className="h-3.5 w-3.5" />
                  Study Mode
                </button>
              </div>

              {onReindexSelected && (
                <button
                  type="button"
                  title="Incremental Re-index"
                  onClick={onReindexSelected}
                  className="rounded-lg border border-slate-800 p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
                >
                  <RefreshCw className="h-4 w-4" />
                </button>
              )}
            </>
          )}

          {health && (
            <div
              title={`Postgres: ${health.services.postgres?.status} | Qdrant: ${health.services.qdrant?.status} | LLM: ${health.llm_provider}`}
              className="hidden items-center gap-1.5 rounded-full border border-slate-800 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-400 sm:flex"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  health.status === "ok" ? "bg-emerald-400" : "bg-amber-400"
                }`}
              />
              <span className="font-mono uppercase">{health.llm_provider}</span>
            </div>
          )}
        </div>
      </header>

      <div className="flex-1 overflow-auto">{children}</div>
    </div>
  );
}
