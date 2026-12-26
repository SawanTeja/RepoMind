import {
  FileCode2,
  Layers,
  Loader2,
  MessageCircleQuestion,
  RotateCw,
  Sparkles,
  Trash2,
} from "lucide-react";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import type { Citation, Flashcard, Repository, StudyContextPayload } from "../../types";

interface FlashcardsTabProps {
  repo: Repository;
  onSelectCitation: (citation: Citation) => void;
  onAskFollowUp: (ctx: StudyContextPayload) => void;
}

export function FlashcardsTab({
  repo,
  onSelectCitation,
  onAskFollowUp,
}: FlashcardsTabProps) {
  const [cards, setCards] = useState<Flashcard[]>([]);
  const [filter, setFilter] = useState<"all" | "new" | "learning" | "mastered">("all");
  const [flippedIds, setFlippedIds] = useState<Record<string, boolean>>({});
  const [topic, setTopic] = useState("");
  const [count, setCount] = useState(6);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadCards = useCallback(async () => {
    const list = await api.listFlashcards(repo.id);
    setCards(list);
  }, [repo.id]);

  useEffect(() => {
    setFlippedIds({});
    void loadCards();
  }, [repo.id, loadCards]);

  async function handleGenerate(e: FormEvent) {
    e.preventDefault();
    setGenerating(true);
    setError(null);
    try {
      const created = await api.generateFlashcards(repo.id, {
        topic: topic.trim() || undefined,
        count,
      });
      setCards((prev) => [...created, ...prev]);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to generate flashcards");
    } finally {
      setGenerating(false);
    }
  }

  async function handleStatusChange(cardId: string, status: "new" | "learning" | "mastered") {
    try {
      const updated = await api.updateFlashcardStatus(cardId, status);
      setCards((prev) => prev.map((c) => (c.id === cardId ? updated : c)));
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update flashcard");
    }
  }

  async function handleDelete(cardId: string) {
    try {
      await api.deleteFlashcard(cardId);
      setCards((prev) => prev.filter((c) => c.id !== cardId));
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete flashcard");
    }
  }

  const visibleCards = filter === "all" ? cards : cards.filter((c) => c.status === filter);
  const masteredCount = cards.filter((c) => c.status === "mastered").length;

  return (
    <div className="space-y-6">
      <form
        onSubmit={handleGenerate}
        className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4"
      >
        <div className="min-w-52 flex-1">
          <label className="block text-xs font-medium text-slate-400">
            Topic or File Focus (optional)
          </label>
          <input
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="e.g., retrieval pipeline, state graph, API middleware..."
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-400">Cards</label>
          <select
            value={count}
            onChange={(e) => setCount(Number(e.target.value))}
            className="mt-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
          >
            {[4, 6, 10, 12].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </div>
        <button
          type="submit"
          disabled={generating}
          className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
        >
          {generating ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Sparkles className="h-4 w-4" />
          )}
          Generate Flashcards
        </button>
      </form>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-300">
          {error}
        </div>
      )}

      {cards.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex gap-1.5">
            {(["all", "new", "learning", "mastered"] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setFilter(tab)}
                className={`rounded-lg px-3 py-1 text-xs capitalize transition ${
                  filter === tab
                    ? "bg-slate-800 font-medium text-white"
                    : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
                }`}
              >
                {tab}
              </button>
            ))}
          </div>
          <span className="text-xs text-slate-400">
            Mastered: <strong className="text-emerald-300">{masteredCount}</strong> / {cards.length}
          </span>
        </div>
      )}

      {visibleCards.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center">
          <Layers className="mx-auto h-9 w-9 text-slate-500" />
          <p className="mt-2 text-sm text-slate-300">
            {cards.length === 0
              ? `Generate flashcards to revise key concepts and code in ${repo.name}.`
              : `No flashcards with status "${filter}".`}
          </p>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {visibleCards.map((card) => {
            const flipped = Boolean(flippedIds[card.id]);
            return (
              <div
                key={card.id}
                className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-900/80 p-5"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      {flipped ? "Answer" : "Prompt"}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setFlippedIds((prev) => ({ ...prev, [card.id]: !prev[card.id] }))
                      }
                      className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                    >
                      <RotateCw className="h-3 w-3" />
                      {flipped ? "Show Front" : "Flip Card"}
                    </button>
                  </div>

                  <div
                    onClick={() =>
                      setFlippedIds((prev) => ({ ...prev, [card.id]: !prev[card.id] }))
                    }
                    className="mt-3 min-h-24 cursor-pointer rounded-lg border border-slate-800/80 bg-slate-950/70 p-4 text-sm leading-relaxed text-slate-100"
                  >
                    {flipped ? card.back : card.front}
                  </div>

                  {flipped && card.citations?.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-1.5">
                      {card.citations.map((cite, idx) => (
                        <button
                          key={`${cite.chunk_id}-${idx}`}
                          type="button"
                          onClick={() => onSelectCitation(cite)}
                          className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-indigo-300 hover:border-indigo-500"
                        >
                          <FileCode2 className="h-3 w-3" />
                          {cite.file_path}:{cite.start_line}-{cite.end_line}
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-3">
                  <div className="flex gap-1">
                    {(["new", "learning", "mastered"] as const).map((st) => (
                      <button
                        key={st}
                        type="button"
                        onClick={() => void handleStatusChange(card.id, st)}
                        className={`rounded-md px-2 py-1 text-[11px] capitalize transition ${
                          card.status === st
                            ? st === "mastered"
                              ? "bg-emerald-600/30 text-emerald-300 border border-emerald-500/40"
                              : st === "learning"
                                ? "bg-amber-600/30 text-amber-300 border border-amber-500/40"
                                : "bg-slate-700 text-white"
                            : "text-slate-500 hover:bg-slate-800 hover:text-slate-300"
                        }`}
                      >
                        {st}
                      </button>
                    ))}
                  </div>

                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      title="Ask Follow-Up"
                      onClick={() =>
                        onAskFollowUp({
                          artifact_type: "flashcard",
                          title: card.topic || "Flashcard",
                          excerpt: `${card.front} — ${card.back}`,
                        })
                      }
                      className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-indigo-300"
                    >
                      <MessageCircleQuestion className="h-4 w-4" />
                    </button>
                    <button
                      type="button"
                      title="Delete card"
                      onClick={() => void handleDelete(card.id)}
                      className="rounded p-1 text-slate-500 hover:bg-red-500/15 hover:text-red-400"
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
