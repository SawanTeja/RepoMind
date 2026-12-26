import { Loader2, Send, Sparkles } from "lucide-react";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import type { ChatMessage, Citation, Conversation, Repository } from "../../types";
import { CitationDrawer } from "./CitationDrawer";
import { ConversationSidebar } from "./ConversationSidebar";
import { MessageBubble } from "./MessageBubble";

interface ChatViewProps {
  repo: Repository;
}

const STARTER_PROMPTS = [
  "Explain the overall architecture and key modules of this repository.",
  "What are the main entrypoints and how does execution start?",
  "How is error handling or input validation implemented?",
];

export function ChatView({ repo }: ChatViewProps) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [loadingThread, setLoadingThread] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<Citation | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  const refreshConversations = useCallback(async () => {
    const list = await api.listConversations(repo.id);
    setConversations(list);
    return list;
  }, [repo.id]);

  const loadConversation = useCallback(async (convId: string) => {
    setLoadingThread(true);
    setError(null);
    try {
      const detail = await api.getConversation(convId);
      setActiveConvId(detail.id);
      setMessages(detail.messages);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load conversation");
    } finally {
      setLoadingThread(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    setActiveConvId(null);
    setMessages([]);
    setActiveCitation(null);
    refreshConversations()
      .then((list) => {
        if (active && list.length > 0) {
          void loadConversation(list[0].id);
        }
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load conversations");
      });
    return () => {
      active = false;
    };
  }, [repo.id, refreshConversations, loadConversation]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  async function handleNewChat() {
    setError(null);
    try {
      const created = await api.createConversation(repo.id, { mode: "chat" });
      setConversations((prev) => [created, ...prev]);
      setActiveConvId(created.id);
      setMessages([]);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create conversation");
    }
  }

  async function handleDeleteConv(convId: string) {
    try {
      await api.deleteConversation(convId);
      const next = conversations.filter((c) => c.id !== convId);
      setConversations(next);
      if (activeConvId === convId) {
        if (next.length > 0) {
          void loadConversation(next[0].id);
        } else {
          setActiveConvId(null);
          setMessages([]);
        }
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete conversation");
    }
  }

  async function submitQuestion(text: string) {
    const trimmed = text.trim();
    if (!trimmed || sending) return;

    setSending(true);
    setError(null);
    try {
      let convId = activeConvId;
      if (!convId) {
        const created = await api.createConversation(repo.id, { mode: "chat" });
        convId = created.id;
        setActiveConvId(convId);
      }

      const optimisticUser: ChatMessage = {
        id: `temp-${Date.now()}`,
        conversation_id: convId,
        role: "user",
        content: trimmed,
        citations: [],
        metadata: {},
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, optimisticUser]);
      setInput("");

      const turn = await api.sendMessage(convId, trimmed);
      setMessages((prev) => [
        ...prev.filter((m) => m.id !== optimisticUser.id),
        turn.user_message,
        turn.assistant_message,
      ]);
      await refreshConversations();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to send message");
      setMessages((prev) => prev.filter((m) => !m.id.startsWith("temp-")));
    } finally {
      setSending(false);
    }
  }

  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    void submitQuestion(input);
  }

  return (
    <div className="flex h-full overflow-hidden">
      <ConversationSidebar
        conversations={conversations}
        activeId={activeConvId}
        onSelect={(id) => void loadConversation(id)}
        onCreate={() => void handleNewChat()}
        onDelete={(id) => void handleDeleteConv(id)}
      />

      <div className="flex flex-1 flex-col overflow-hidden">
        <div className="flex-1 overflow-y-auto px-6 py-6">
          {loadingThread ? (
            <div className="flex h-full items-center justify-center text-sm text-slate-400">
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              Loading conversation...
            </div>
          ) : messages.length === 0 ? (
            <div className="mx-auto flex h-full max-w-2xl flex-col items-center justify-center text-center">
              <Sparkles className="h-8 w-8 text-indigo-400" />
              <h2 className="mt-3 text-lg font-semibold text-white">Ask about {repo.name}</h2>
              <p className="mt-1 text-sm text-slate-400">
                Hybrid retrieval (Qdrant + PostgreSQL FTS), BGE reranking, and LangGraph grounding
                validation with exact file &amp; line citations.
              </p>
              <div className="mt-6 grid w-full gap-2.5">
                {STARTER_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => void submitQuestion(prompt)}
                    className="rounded-lg border border-slate-800 bg-slate-900/70 px-4 py-3 text-left text-xs text-slate-300 transition hover:border-indigo-500/50 hover:bg-slate-900"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="mx-auto max-w-4xl space-y-5">
              {messages.map((msg) => (
                <MessageBubble
                  key={msg.id}
                  message={msg}
                  onSelectCitation={(cite) => setActiveCitation(cite)}
                />
              ))}
              {sending && (
                <div className="flex items-center gap-2 text-xs text-slate-400">
                  <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
                  Retrieving code, reranking, and validating grounding...
                </div>
              )}
              <div ref={bottomRef} />
            </div>
          )}
        </div>

        {error && (
          <div className="mx-6 mb-2 rounded-lg border border-red-500/30 bg-red-500/10 px-3.5 py-2 text-xs text-red-300">
            {error}
          </div>
        )}

        <form
          onSubmit={handleFormSubmit}
          className="border-t border-slate-800 bg-slate-900/70 px-6 py-4"
        >
          <div className="mx-auto flex max-w-4xl items-end gap-2.5">
            <textarea
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void submitQuestion(input);
                }
              }}
              placeholder={`Ask a question about ${repo.name}... (Enter to send, Shift+Enter for newline)`}
              className="flex-1 resize-none rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="inline-flex h-11 items-center gap-2 rounded-xl bg-indigo-600 px-4 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
            >
              {sending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
              Send
            </button>
          </div>
        </form>
      </div>

      <CitationDrawer
        repoId={repo.id}
        citation={activeCitation}
        onClose={() => setActiveCitation(null)}
      />
    </div>
  );
}
