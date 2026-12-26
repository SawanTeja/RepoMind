import { FileCode2, Loader2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { Citation, FileContent } from "../../types";

interface CitationDrawerProps {
  repoId: string;
  citation: Citation | null;
  onClose: () => void;
}

export function CitationDrawer({ repoId, citation, onClose }: CitationDrawerProps) {
  const [fileData, setFileData] = useState<FileContent | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!citation) {
      setFileData(null);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);

    const contextStart = Math.max(1, citation.start_line - 6);
    const contextEnd = citation.end_line + 12;

    api
      .getFileContent(repoId, citation.file_path, contextStart, contextEnd)
      .then((res) => {
        if (active) setFileData(res);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load source lines");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [repoId, citation]);

  if (!citation) return null;

  const lines = fileData ? fileData.content.split("\n") : citation.snippet.split("\n");
  const baseLine = fileData ? fileData.start_line : citation.start_line;

  return (
    <div className="fixed inset-y-0 right-0 z-40 flex w-full max-w-2xl flex-col border-l border-slate-800 bg-slate-950 shadow-2xl">
      <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900 px-4 py-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <FileCode2 className="h-4 w-4 shrink-0 text-indigo-400" />
            <span className="truncate font-mono text-sm font-medium text-white">
              {citation.file_path}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Lines {citation.start_line}–{citation.end_line}
            {citation.symbol_name ? ` · ${citation.symbol_name}` : ""}
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      <div className="flex-1 overflow-auto p-4">
        {loading ? (
          <div className="flex items-center gap-2 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading source snippet...
          </div>
        ) : (
          <>
            {error && (
              <div className="mb-3 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
                Showing cached snippet ({error})
              </div>
            )}
            <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-900/70 font-mono text-xs">
              {lines.map((line, idx) => {
                const lineNum = baseLine + idx;
                const isCited =
                  lineNum >= citation.start_line && lineNum <= citation.end_line;
                return (
                  <div
                    key={lineNum}
                    className={`flex px-3 py-0.5 ${
                      isCited
                        ? "border-l-2 border-indigo-400 bg-indigo-500/15 text-slate-100"
                        : "text-slate-400"
                    }`}
                  >
                    <span className="w-12 shrink-0 select-none pr-3 text-right text-slate-500">
                      {lineNum}
                    </span>
                    <span className="whitespace-pre">{line || " "}</span>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
