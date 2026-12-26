import { useEffect, useState } from "react";

interface DependencyStatus {
  status: "ok" | "error";
  detail?: string | null;
}

interface HealthResponse {
  status: "ok" | "degraded";
  app_name: string;
  app_env: string;
  llm_provider: string;
  embedding_model: string;
  reranker_model: string;
  services: Record<string, DependencyStatus>;
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    fetch(`${API_BASE_URL}/api/health`)
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as HealthResponse;
      })
      .then((data) => {
        if (active) {
          setHealth(data);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to reach backend");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
      <div className="w-full max-w-xl rounded-xl border border-slate-800 bg-slate-900 p-6 shadow-lg">
        <div className="flex items-center justify-between border-b border-slate-800 pb-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-white">RepoMind</h1>
            <p className="text-sm text-slate-400">
              AI-Powered Codebase Assistant &amp; Study Tool
            </p>
          </div>
          <span
            className={`rounded-full px-3 py-1 text-xs font-medium ${
              health?.status === "ok"
                ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                : "bg-amber-500/15 text-amber-300 border border-amber-500/30"
            }`}
          >
            {loading ? "Checking..." : health ? health.status.toUpperCase() : "OFFLINE"}
          </span>
        </div>

        <div className="mt-5 space-y-3 text-sm">
          {error && (
            <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-red-300">
              Backend unreachable at <code className="font-mono">{API_BASE_URL}</code>: {error}
            </div>
          )}

          {health && (
            <>
              <div className="grid grid-cols-2 gap-3">
                {Object.entries(health.services).map(([name, svc]) => (
                  <div
                    key={name}
                    className="rounded-lg border border-slate-800 bg-slate-950/60 p-3"
                  >
                    <div className="flex items-center justify-between">
                      <span className="capitalize text-slate-300">{name}</span>
                      <span
                        className={`text-xs font-semibold ${
                          svc.status === "ok" ? "text-emerald-400" : "text-red-400"
                        }`}
                      >
                        {svc.status.toUpperCase()}
                      </span>
                    </div>
                    {svc.detail && (
                      <p className="mt-1 truncate text-xs text-slate-500" title={svc.detail}>
                        {svc.detail}
                      </p>
                    )}
                  </div>
                ))}
              </div>

              <dl className="grid grid-cols-2 gap-2 rounded-lg border border-slate-800 bg-slate-950/40 p-3 text-xs">
                <dt className="text-slate-400">LLM Provider</dt>
                <dd className="font-mono text-slate-200">{health.llm_provider}</dd>
                <dt className="text-slate-400">Embedding Model</dt>
                <dd className="font-mono text-slate-200">{health.embedding_model}</dd>
                <dt className="text-slate-400">Reranker Model</dt>
                <dd className="font-mono text-slate-200">{health.reranker_model}</dd>
              </dl>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
