import { useCallback, useEffect, useState } from "react";
import { api } from "./api/client";
import { Layout } from "./components/Layout";
import { RepoConnectModal } from "./components/RepoConnectModal";
import { RepoList } from "./components/RepoList";
import { ChatView } from "./components/chat/ChatView";
import { StudyView } from "./components/study/StudyView";
import type { HealthResponse, Repository } from "./types";

const ACTIVE_STATUSES = new Set(["pending", "cloning", "indexing"]);

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [repos, setRepos] = useState<Repository[]>([]);
  const [loadingRepos, setLoadingRepos] = useState(true);
  const [selectedRepoId, setSelectedRepoId] = useState<string | null>(null);
  const [mode, setMode] = useState<"chat" | "study">("chat");
  const [connectOpen, setConnectOpen] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const fetchRepos = useCallback(async () => {
    try {
      const list = await api.listRepos();
      setRepos(list);
      setBannerError(null);
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : "Failed to load repositories");
    } finally {
      setLoadingRepos(false);
    }
  }, []);

  useEffect(() => {
    api
      .getHealth()
      .then(setHealth)
      .catch(() => setHealth(null));
    void fetchRepos();
  }, [fetchRepos]);

  // Poll indexing progress automatically while any repository is pending/cloning/indexing.
  const hasActiveJobs = repos.some((r) => ACTIVE_STATUSES.has(r.status));
  useEffect(() => {
    if (!hasActiveJobs) return;
    const timer = window.setInterval(() => {
      void fetchRepos();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [hasActiveJobs, fetchRepos]);

  const selectedRepo = repos.find((r) => r.id === selectedRepoId) ?? null;

  async function handleConnect(url: string) {
    const created = await api.connectRepo(url);
    setRepos((prev) => [created, ...prev]);
  }

  async function handleReindex(repoId: string, force = false) {
    try {
      await api.reindexRepo(repoId, force);
      await fetchRepos();
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : "Failed to start re-indexing");
    }
  }

  async function handleDelete(repoId: string) {
    try {
      await api.deleteRepo(repoId);
      setRepos((prev) => prev.filter((r) => r.id !== repoId));
      if (selectedRepoId === repoId) {
        setSelectedRepoId(null);
      }
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : "Failed to delete repository");
    }
  }

  return (
    <Layout
      health={health}
      selectedRepo={selectedRepo}
      mode={mode}
      onBackToRepos={() => setSelectedRepoId(null)}
      onModeChange={setMode}
      onReindexSelected={selectedRepo ? () => void handleReindex(selectedRepo.id) : undefined}
    >
      {bannerError && (
        <div className="border-b border-red-500/30 bg-red-500/10 px-6 py-2 text-xs text-red-300">
          {bannerError}
        </div>
      )}

      {!selectedRepo ? (
        <RepoList
          repos={repos}
          loading={loadingRepos}
          onOpenConnect={() => setConnectOpen(true)}
          onSelectRepo={(repo, targetMode) => {
            setSelectedRepoId(repo.id);
            setMode(targetMode);
          }}
          onReindex={handleReindex}
          onDelete={handleDelete}
        />
      ) : mode === "chat" ? (
        <ChatView repo={selectedRepo} />
      ) : (
        <StudyView repo={selectedRepo} />
      )}

      <RepoConnectModal
        open={connectOpen}
        onClose={() => setConnectOpen(false)}
        onConnect={handleConnect}
      />
    </Layout>
  );
}
