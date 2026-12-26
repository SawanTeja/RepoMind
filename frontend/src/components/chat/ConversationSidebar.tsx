import { BookOpen, MessageSquare, Plus, Trash2 } from "lucide-react";
import type { Conversation } from "../../types";

interface ConversationSidebarProps {
  conversations: Conversation[];
  activeId: string | null;
  onSelect: (convId: string) => void;
  onCreate: () => void;
  onDelete: (convId: string) => void;
}

export function ConversationSidebar({
  conversations,
  activeId,
  onSelect,
  onCreate,
  onDelete,
}: ConversationSidebarProps) {
  return (
    <aside className="flex w-64 shrink-0 flex-col border-r border-slate-800 bg-slate-900/60">
      <div className="border-b border-slate-800 p-3">
        <button
          type="button"
          onClick={onCreate}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-medium text-white hover:bg-indigo-500"
        >
          <Plus className="h-4 w-4" />
          New Chat
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-2 space-y-1">
        {conversations.length === 0 ? (
          <p className="px-2 py-6 text-center text-xs text-slate-500">
            No conversations yet. Ask a question to start.
          </p>
        ) : (
          conversations.map((conv) => {
            const selected = conv.id === activeId;
            return (
              <div
                key={conv.id}
                onClick={() => onSelect(conv.id)}
                className={`group flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs transition ${
                  selected
                    ? "bg-slate-800 text-white"
                    : "text-slate-400 hover:bg-slate-800/50 hover:text-slate-200"
                }`}
              >
                <div className="flex min-w-0 items-center gap-2">
                  {conv.mode === "study" ? (
                    <BookOpen className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                  ) : (
                    <MessageSquare className="h-3.5 w-3.5 shrink-0 text-indigo-400" />
                  )}
                  <div className="min-w-0">
                    <div className="truncate font-medium">{conv.title}</div>
                    <div className="text-[10px] text-slate-500">
                      {conv.message_count} msg{conv.message_count === 1 ? "" : "s"}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  title="Delete conversation"
                  onClick={(e) => {
                    e.stopPropagation();
                    onDelete(conv.id);
                  }}
                  className="rounded p-1 text-slate-500 opacity-0 transition hover:bg-red-500/15 hover:text-red-400 group-hover:opacity-100"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}
