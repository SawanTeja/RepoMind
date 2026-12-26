import {
  CheckCircle2,
  FileCode2,
  HelpCircle,
  Loader2,
  MessageCircleQuestion,
  Sparkles,
  XCircle,
} from "lucide-react";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import type {
  Citation,
  Quiz,
  QuizSubmitResponse,
  Repository,
  StudyContextPayload,
} from "../../types";

interface QuizTabProps {
  repo: Repository;
  onSelectCitation: (citation: Citation) => void;
  onAskFollowUp: (ctx: StudyContextPayload) => void;
}

export function QuizTab({ repo, onSelectCitation, onAskFollowUp }: QuizTabProps) {
  const [quizzes, setQuizzes] = useState<Quiz[]>([]);
  const [activeQuiz, setActiveQuiz] = useState<Quiz | null>(null);
  const [topic, setTopic] = useState("");
  const [difficulty, setDifficulty] = useState<"beginner" | "intermediate" | "advanced">(
    "intermediate"
  );
  const [numQuestions, setNumQuestions] = useState(5);

  const [answers, setAnswers] = useState<Record<string, number>>({});
  const [grade, setGrade] = useState<QuizSubmitResponse | null>(null);

  const [generating, setGenerating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadQuizzes = useCallback(async () => {
    const list = await api.listQuizzes(repo.id);
    setQuizzes(list);
    if (list.length > 0) {
      setActiveQuiz((curr) => curr ?? list[0]);
    }
  }, [repo.id]);

  useEffect(() => {
    setActiveQuiz(null);
    setAnswers({});
    setGrade(null);
    void loadQuizzes();
  }, [repo.id, loadQuizzes]);

  async function handleGenerate(e: FormEvent) {
    e.preventDefault();
    setGenerating(true);
    setError(null);
    try {
      const created = await api.generateQuiz(repo.id, {
        topic: topic.trim() || undefined,
        difficulty,
        num_questions: numQuestions,
      });
      setQuizzes((prev) => [created, ...prev]);
      setActiveQuiz(created);
      setAnswers({});
      setGrade(null);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to generate quiz");
    } finally {
      setGenerating(false);
    }
  }

  async function handleSubmit() {
    if (!activeQuiz) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.submitQuiz(activeQuiz.id, answers);
      setGrade(res);
      await loadQuizzes();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to grade quiz");
    } finally {
      setSubmitting(false);
    }
  }

  const gradeByQuestion = new Map((grade?.results || []).map((r) => [r.question_id, r]));

  return (
    <div className="space-y-6">
      <form
        onSubmit={handleGenerate}
        className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4"
      >
        <div className="min-w-52 flex-1">
          <label className="block text-xs font-medium text-slate-400">
            Topic or Module (optional)
          </label>
          <input
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="e.g., authentication, database models, routing..."
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-400">Difficulty</label>
          <select
            value={difficulty}
            onChange={(e) =>
              setDifficulty(e.target.value as "beginner" | "intermediate" | "advanced")
            }
            className="mt-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="beginner">Beginner</option>
            <option value="intermediate">Intermediate</option>
            <option value="advanced">Advanced</option>
          </select>
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-400">Questions</label>
          <select
            value={numQuestions}
            onChange={(e) => setNumQuestions(Number(e.target.value))}
            className="mt-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
          >
            {[3, 5, 8, 10].map((n) => (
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
          Generate Quiz
        </button>
      </form>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-300">
          {error}
        </div>
      )}

      {quizzes.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {quizzes.map((q) => (
            <button
              key={q.id}
              type="button"
              onClick={() => {
                setActiveQuiz(q);
                setAnswers(q.last_attempt?.answers ?? {});
                setGrade(
                  q.last_attempt
                    ? { quiz_id: q.id, ...q.last_attempt }
                    : null
                );
              }}
              className={`rounded-lg border px-3 py-1.5 text-xs transition ${
                activeQuiz?.id === q.id
                  ? "border-emerald-500 bg-emerald-500/15 text-emerald-200"
                  : "border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700 hover:text-slate-200"
              }`}
            >
              {q.title} · <span className="capitalize">{q.difficulty}</span>
              {q.last_attempt && ` (${q.last_attempt.score}/${q.last_attempt.total})`}
            </button>
          ))}
        </div>
      )}

      {!activeQuiz ? (
        <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center">
          <HelpCircle className="mx-auto h-9 w-9 text-slate-500" />
          <p className="mt-2 text-sm text-slate-300">
            Generate a codebase-grounded quiz to test your understanding of {repo.name}.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-lg font-semibold text-white">{activeQuiz.title}</h3>
              <p className="text-xs text-slate-400 capitalize">
                {activeQuiz.difficulty} · {activeQuiz.questions.length} questions
                {activeQuiz.topic ? ` · Topic: ${activeQuiz.topic}` : ""}
              </p>
            </div>
            {grade && (
              <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/15 px-3.5 py-1.5 text-sm font-semibold text-emerald-300">
                Score: {grade.score}/{grade.total} ({grade.percentage}%)
              </div>
            )}
          </div>

          {activeQuiz.questions.map((q, idx) => {
            const qGrade = gradeByQuestion.get(q.id);
            return (
              <div
                key={q.id}
                className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-3"
              >
                <div className="flex items-start justify-between gap-3">
                  <p className="text-sm font-medium text-white">
                    {idx + 1}. {q.question}
                  </p>
                  <button
                    type="button"
                    onClick={() =>
                      onAskFollowUp({
                        artifact_type: "quiz",
                        title: activeQuiz.title,
                        topic: activeQuiz.topic ?? undefined,
                        excerpt: q.question,
                      })
                    }
                    className="shrink-0 inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1 text-[11px] text-indigo-300 hover:bg-slate-800"
                  >
                    <MessageCircleQuestion className="h-3 w-3" />
                    Follow-Up
                  </button>
                </div>

                <div className="grid gap-2">
                  {q.options.map((opt, optIdx) => {
                    const picked = answers[q.id] === optIdx;
                    let cls =
                      "border-slate-800 bg-slate-950/70 text-slate-300 hover:border-slate-600";
                    if (qGrade) {
                      if (optIdx === qGrade.correct_index) {
                        cls = "border-emerald-500/60 bg-emerald-500/15 text-emerald-200";
                      } else if (picked && !qGrade.is_correct) {
                        cls = "border-red-500/60 bg-red-500/15 text-red-200";
                      }
                    } else if (picked) {
                      cls = "border-indigo-500 bg-indigo-500/20 text-white";
                    }

                    return (
                      <button
                        key={optIdx}
                        type="button"
                        onClick={() => {
                          if (!qGrade) {
                            setAnswers((prev) => ({ ...prev, [q.id]: optIdx }));
                          }
                        }}
                        className={`flex items-center justify-between rounded-lg border px-3.5 py-2.5 text-left text-xs transition ${cls}`}
                      >
                        <span>
                          <strong className="mr-2 font-mono">
                            {String.fromCharCode(65 + optIdx)}.
                          </strong>
                          {opt}
                        </span>
                        {qGrade && optIdx === qGrade.correct_index && (
                          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                        )}
                        {qGrade && picked && !qGrade.is_correct && (
                          <XCircle className="h-4 w-4 shrink-0 text-red-400" />
                        )}
                      </button>
                    );
                  })}
                </div>

                {qGrade && (
                  <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 text-xs text-slate-300 space-y-2">
                    <p>{qGrade.explanation}</p>
                    {qGrade.citations?.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {qGrade.citations.map((cite, cIdx) => (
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

          <div className="flex items-center justify-end gap-3">
            {grade && (
              <button
                type="button"
                onClick={() => {
                  setAnswers({});
                  setGrade(null);
                }}
                className="rounded-lg border border-slate-700 px-4 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
              >
                Retake Quiz
              </button>
            )}
            {!grade && (
              <button
                type="button"
                disabled={submitting || Object.keys(answers).length === 0}
                onClick={() => void handleSubmit()}
                className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
              >
                {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                Submit Answers
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
