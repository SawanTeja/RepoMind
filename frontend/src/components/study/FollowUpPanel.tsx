import { Loader2, MessageCircleQuestion, RotateCcw, Send, X } from "lucide-react";
import { FormEvent, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import type { ChatMessage, Citation, Repository, StudyContextPayload } from "../../types";
import { MessageBubble } from "../chat/MessageBubble";

interface FollowUpPanelProps {
  repo: Repository;
  open: boolean;
  studyContext: StudyContextPayload | null;
  onClose: () => void;
  onSelectCitation: (citation: Citation) => void;
}

export function FollowUpPanel({
  repo,
  open,
  studyContext,
  onClose,
  onSelectCitation,
}: FollowUpPanelProps) {
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setConversationId(null);
    setMessages([]);
    setError(null);
  }, [repo.id]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  if (!open) return null;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || sending) return;

    setSending(true);
    setError(null);
    const tempId = `temp-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      {
        id: tempId,
        conversation_id: conversationId || "pending",
        role: "user",
        content: trimmed,
        citations: [],
        metadata: {},
        created_at: new Date().toISOString(),
      },
    ]);
    setInput("");

    try {
      const turn = await api.askStudyFollowUp(repo.id, {
        question: trimmed,
        conversation_id: conversationId,
        study_context: studyContext ?? undefined,
      });
      setConversationId(turn.conversation_id);
      setMessages((prev) => [
        ...prev.filter((m) => m.id !== tempId),
        turn.user_message,
        turn.assistant_message,
      ]);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to send follow-up question");
      setMessages((prev) => prev.filter((m) => m.id !== tempId));
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="fixed inset-y-0 right-0 z-30 flex w-full max-w-lg flex-col border-l border-slate-800 bg-slate-950 shadow-2xl">
      <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900 px-4 py-3">
        <div className="flex items-center gap-2 min-w-0">
          <MessageCircleQuestion className="h-4 w-4 shrink-0 text-indigo-400" />
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-white">Study Follow-Up Tutor</h3>
            {studyContext?.title && (
              <p className="truncate text-[11px] text-slate-400">
                Context: {studyContext.title}
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-1">
          {messages.length > 0 && (
            <button
              type="button"
              title="Start fresh follow-up thread"
              onClick={() => {
                setConversationId(null);
                setMessages([]);
              }}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            >
              <RotateCcw className="h-4 w-4" />
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
      </div>

      {studyContext?.excerpt && (
        <div className="border-b border-slate-800 bg-indigo-500/10 px-4 py-2 text-xs text-indigo-200">
          <span className="font-medium">Focused on:</span>{" "}
          <span className="text-indigo-100/90">{studyContext.excerpt.slice(0, 180)}</span>
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {messages.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-400">
            Ask any follow-up question about what you&apos;re studying. Answers are grounded in{" "}
            <strong className="text-slate-200">{repo.name}</strong> through the LangGraph RAG
            workflow.
          </div>
        ) : (
          messages.map((msg) => (
            <MessageBubble
              key={msg.id}
              message={msg}
              onSelectCitation={onSelectCitation}
            />
          ))
        )}
        {sending && (
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-400" />
            Thinking with grounded repository context...
          </div>
        )}
        <div ref={endRef} />
      </div>

      {error && (
        <div className="mx-4 mb-2 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">
          {error}
        </div>
      )}

      <form onSubmit={handleSubmit} className="border-t border-slate-800 bg-slate-900 p-3">
        <div className="flex gap-2">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask a follow-up question..."
            className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={sending || !input.trim()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
          >
            <Send className="h-3.5 w-3.5" />
            Ask
          </button>
        </div>
      </form>
    </div>
  );
}
