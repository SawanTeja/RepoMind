import { Bot, FileCode2, User } from "lucide-react";
import Markdown from "react-markdown";
import type { ChatMessage, Citation } from "../../types";
import { TraceBadge } from "./TraceBadge";

interface MessageBubbleProps {
  message: ChatMessage;
  onSelectCitation: (citation: Citation) => void;
}

export function MessageBubble({ message, onSelectCitation }: MessageBubbleProps) {
  const isUser = message.role === "user";

  if (isUser) {
    return (
      <div className="flex justify-end">
        <div className="flex max-w-2xl items-start gap-2.5">
          <div className="rounded-2xl rounded-tr-sm bg-indigo-600 px-4 py-2.5 text-sm text-white shadow-sm">
            <p className="whitespace-pre-wrap leading-relaxed">{message.content}</p>
          </div>
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-800 text-slate-300">
            <User className="h-4 w-4" />
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex justify-start">
      <div className="flex max-w-3xl items-start gap-2.5">
        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-indigo-500/30 bg-indigo-500/15 text-indigo-300">
          <Bot className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1 rounded-2xl rounded-tl-sm border border-slate-800 bg-slate-900/90 px-4 py-3 text-sm text-slate-200 shadow-sm">
          <div className="markdown-body">
            <Markdown>{message.content}</Markdown>
          </div>

          {message.citations && message.citations.length > 0 && (
            <div className="mt-3 border-t border-slate-800 pt-2.5">
              <div className="mb-1.5 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Sources
              </div>
              <div className="flex flex-wrap gap-1.5">
                {message.citations.map((cite, idx) => (
                  <button
                    key={`${cite.chunk_id}-${cite.start_line}-${idx}`}
                    type="button"
                    onClick={() => onSelectCitation(cite)}
                    className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-950 px-2 py-1 font-mono text-[11px] text-indigo-300 transition hover:border-indigo-500 hover:bg-indigo-500/10"
                  >
                    <FileCode2 className="h-3 w-3 shrink-0" />
                    <span>
                      {cite.file_path}:{cite.start_line}-{cite.end_line}
                    </span>
                    {cite.symbol_name && (
                      <span className="text-slate-400">({cite.symbol_name})</span>
                    )}
                  </button>
                ))}
              </div>
            </div>
          )}

          <TraceBadge metadata={message.metadata} />
        </div>
      </div>
    </div>
  );
}
