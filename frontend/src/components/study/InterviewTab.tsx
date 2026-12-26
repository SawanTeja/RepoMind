import {
  Briefcase,
  ChevronDown,
  ChevronUp,
  FileCode2,
  Loader2,
  MessageCircleQuestion,
  Sparkles,
} from "lucide-react";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import type {
  Citation,
  InterviewArtifactContent,
  Repository,
  StudyArtifact,
  StudyContextPayload,
} from "../../types";

interface InterviewTabProps {
  repo: Repository;
  onSelectCitation: (citation: Citation) => void;
  onAskFollowUp: (ctx: StudyContextPayload) => void;
}

export function InterviewTab({
  repo,
  onSelectCitation,
  onAskFollowUp,
}: InterviewTabProps) {
  const [sets, setSets] = useState<StudyArtifact<InterviewArtifactContent>[]>([]);
  const [activeSet, setActiveSet] = useState<StudyArtifact<InterviewArtifactContent> | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [topic, setTopic] = useState("");
  const [count, setCount] = useState(6);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadSets = useCallback(async () => {
    const list = await api.listInterviews(repo.id);
    setSets(list);
    if (list.length > 0) {
      setActiveSet((curr) => curr ?? list[0]);
    }
  }, [repo.id]);

  useEffect(() => {
    setActiveSet(null);
    setExpanded({});
    void loadSets();
  }, [repo.id, loadSets]);

  async function handleGenerate(e: FormEvent) {
    e.preventDefault();
    setGenerating(true);
    setError(null);
    try {
      const created = await api.generateInterviews(repo.id, {
        topic: topic.trim() || undefined,
        count,
      });
      setSets((prev) => [created, ...prev]);
      setActiveSet(created);
      setExpanded({});
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to generate interview questions");
    } finally {
      setGenerating(false);
    }
  }

  return (
    <div className="space-y-6">
      <form
        onSubmit={handleGenerate}
        className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4"
      >
        <div className="min-w-52 flex-1">
          <label className="block text-xs font-medium text-slate-400">
            Interview Focus Area (optional)
          </label>
          <input
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="e.g., system design, RAG tradeoffs, error handling, scaling..."
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-400">Questions</label>
          <select
            value={count}
            onChange={(e) => setCount(Number(e.target.value))}
            className="mt-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
          >
            {[4, 6, 8, 10].map((n) => (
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
          Generate Interview Prep
        </button>
      </form>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-300">
          {error}
        </div>
      )}

      {sets.length > 1 && (
        <div className="flex flex-wrap gap-2">
          {sets.map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() => setActiveSet(s)}
              className={`rounded-lg border px-3 py-1.5 text-xs transition ${
                activeSet?.id === s.id
                  ? "border-emerald-500 bg-emerald-500/15 text-emerald-200"
                  : "border-slate-800 bg-slate-900 text-slate-400 hover:text-slate-200"
              }`}
            >
              {s.title}
            </button>
          ))}
        </div>
      )}

      {!activeSet ? (
        <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center">
          <Briefcase className="mx-auto h-9 w-9 text-slate-500" />
          <p className="mt-2 text-sm text-slate-300">
            Generate realistic technical interview questions tailored specifically to {repo.name}.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <h3 className="text-lg font-semibold text-white">{activeSet.title}</h3>
          {(activeSet.content.questions || []).map((item, idx) => {
            const isOpen = Boolean(expanded[item.id]);
            return (
              <div
                key={item.id}
                className="rounded-xl border border-slate-800 bg-slate-900/75 p-5 space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="rounded-md border border-indigo-500/30 bg-indigo-500/15 px-2 py-0.5 text-[11px] font-medium capitalize text-indigo-300">
                      {item.category}
                    </span>
                    <span className="rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 text-[11px] capitalize text-slate-300">
                      {item.difficulty}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      onAskFollowUp({
                        artifact_type: "interview_questions",
                        title: `Interview Q${idx + 1}`,
                        excerpt: item.question,
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/10 px-2.5 py-1 text-[11px] text-indigo-300 hover:bg-indigo-500/20"
                  >
                    <MessageCircleQuestion className="h-3.5 w-3.5" />
                    Practice Follow-Up
                  </button>
                </div>

                <p className="text-sm font-medium leading-relaxed text-white">
                  {idx + 1}. {item.question}
                </p>
                <p className="text-xs text-slate-400">
                  <strong className="text-slate-300">Why interviewers ask this:</strong>{" "}
                  {item.why_it_matters}
                </p>

                <button
                  type="button"
                  onClick={() =>
                    setExpanded((prev) => ({ ...prev, [item.id]: !prev[item.id] }))
                  }
                  className="inline-flex items-center gap-1 text-xs font-medium text-emerald-400 hover:text-emerald-300"
                >
                  {isOpen ? (
                    <>
                      <ChevronUp className="h-4 w-4" />
                      Hide Talking Points &amp; Follow-Ups
                    </>
                  ) : (
                    <>
                      <ChevronDown className="h-4 w-4" />
                      Reveal Strong-Answer Talking Points
                    </>
                  )}
                </button>

                {isOpen && (
                  <div className="space-y-3 rounded-lg border border-slate-800 bg-slate-950/75 p-4 text-xs">
                    <div>
                      <div className="font-semibold uppercase tracking-wider text-slate-400">
                        Key Talking Points
                      </div>
                      <ul className="mt-1.5 space-y-1.5 text-slate-200">
                        {item.talking_points.map((pt) => (
                          <li key={pt} className="leading-relaxed">
                            • {pt}
                          </li>
                        ))}
                      </ul>
                    </div>

                    {item.follow_up_questions?.length > 0 && (
                      <div>
                        <div className="font-semibold uppercase tracking-wider text-slate-400">
                          Likely Follow-Up Probes
                        </div>
                        <ul className="mt-1.5 space-y-1 text-slate-300">
                          {item.follow_up_questions.map((fq) => (
                            <li key={fq}>• {fq}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {item.citations?.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {item.citations.map((cite, cIdx) => (
                          <button
                            key={`${cite.chunk_id}-${cIdx}`}
                            type="button"
                            onClick={() => onSelectCitation(cite)}
                            className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-indigo-300 hover:border-indigo-500"
                          >
                            <FileCode2 className="h-3 w-3" />
                            {cite.file_path}:{cite.start_line}-{cite.end_line}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
