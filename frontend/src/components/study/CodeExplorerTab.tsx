import {
  Code2,
  FileCode2,
  Loader2,
  MessageCircleQuestion,
  Search,
  Sparkles,
  Wrench,
} from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type {
  Citation,
  CodeExplanationContent,
  FileContent,
  RepoFile,
  Repository,
  StudyArtifact,
  StudyContextPayload,
} from "../../types";

interface CodeExplorerTabProps {
  repo: Repository;
  onSelectCitation: (citation: Citation) => void;
  onAskFollowUp: (ctx: StudyContextPayload) => void;
}

export function CodeExplorerTab({
  repo,
  onSelectCitation,
  onAskFollowUp,
}: CodeExplorerTabProps) {
  const [files, setFiles] = useState<RepoFile[]>([]);
  const [search, setSearch] = useState("");
  const [language, setLanguage] = useState("");
  const [loadingFiles, setLoadingFiles] = useState(true);

  const [selectedFile, setSelectedFile] = useState<RepoFile | null>(null);
  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(null);
  const [fileContent, setFileContent] = useState<FileContent | null>(null);
  const [loadingCode, setLoadingCode] = useState(false);

  const [explanation, setExplanation] = useState<StudyArtifact<CodeExplanationContent> | null>(
    null
  );
  const [explaining, setExplaining] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoadingFiles(true);
    api
      .listRepoFiles(repo.id, {
        search: search.trim() || undefined,
        language: language || undefined,
      })
      .then((res) => {
        if (active) setFiles(res.files);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load files");
      })
      .finally(() => {
        if (active) setLoadingFiles(false);
      });
    return () => {
      active = false;
    };
  }, [repo.id, search, language]);

  async function selectTarget(file: RepoFile, symbolName: string | null = null) {
    setSelectedFile(file);
    setSelectedSymbol(symbolName);
    setExplanation(null);
    setError(null);
    setLoadingCode(true);
    try {
      const sym = symbolName
        ? file.symbols.find((s) => s.symbol_name === symbolName)
        : undefined;
      const content = await api.getFileContent(
        repo.id,
        file.file_path,
        sym ? sym.start_line : 1,
        sym ? sym.end_line : 160
      );
      setFileContent(content);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load file source");
      setFileContent(null);
    } finally {
      setLoadingCode(false);
    }
  }

  async function runExplain(focus: "overview" | "implementation_details") {
    if (!selectedFile) return;
    setExplaining(true);
    setError(null);
    try {
      const res = await api.explainCode(repo.id, {
        file_path: selectedFile.file_path,
        symbol_name: selectedSymbol,
        focus,
      });
      setExplanation(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to generate explanation");
    } finally {
      setExplaining(false);
    }
  }

  const languages = Object.keys(repo.languages || {});

  return (
    <div className="grid gap-5 lg:grid-cols-12">
      {/* Left: File & Symbol Tree */}
      <div className="flex flex-col rounded-xl border border-slate-800 bg-slate-900/70 lg:col-span-4 max-h-[72vh]">
        <div className="space-y-2 border-b border-slate-800 p-3">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter files by path..."
              className="w-full rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>
          {languages.length > 0 && (
            <select
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
            >
              <option value="">All languages ({repo.file_count} files)</option>
              {languages.map((lang) => (
                <option key={lang} value={lang}>
                  {lang} ({repo.languages[lang]})
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="flex-1 overflow-y-auto p-2 space-y-1">
          {loadingFiles ? (
            <div className="flex items-center justify-center py-8 text-xs text-slate-400">
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              Loading files...
            </div>
          ) : files.length === 0 ? (
            <p className="py-8 text-center text-xs text-slate-500">No matching files.</p>
          ) : (
            files.map((file) => {
              const isSelected = selectedFile?.id === file.id && selectedSymbol === null;
              return (
                <div key={file.id} className="rounded-lg">
                  <button
                    type="button"
                    onClick={() => void selectTarget(file, null)}
                    className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition ${
                      isSelected
                        ? "bg-indigo-600/25 text-indigo-200"
                        : "text-slate-300 hover:bg-slate-800/70"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-1.5">
                      <FileCode2 className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                      <span className="truncate font-mono">{file.file_path}</span>
                    </span>
                    <span className="shrink-0 text-[10px] text-slate-500">{file.line_count}L</span>
                  </button>
                  {file.symbols.length > 0 && selectedFile?.id === file.id && (
                    <div className="ml-5 mt-1 mb-1.5 flex flex-wrap gap-1">
                      {file.symbols.slice(0, 20).map((sym) => {
                        const symActive = selectedSymbol === sym.symbol_name;
                        return (
                          <button
                            key={`${sym.symbol_name}-${sym.start_line}`}
                            type="button"
                            onClick={() => void selectTarget(file, sym.symbol_name)}
                            className={`rounded border px-1.5 py-0.5 font-mono text-[10px] transition ${
                              symActive
                                ? "border-emerald-500 bg-emerald-500/20 text-emerald-200"
                                : "border-slate-800 bg-slate-950 text-slate-400 hover:border-slate-600 hover:text-slate-200"
                            }`}
                          >
                            {sym.parent_symbol
                              ? `${sym.parent_symbol}.${sym.symbol_name}`
                              : sym.symbol_name}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>

      {/* Right: Source Viewer + Grounded AI Explainer */}
      <div className="space-y-4 lg:col-span-8">
        {!selectedFile ? (
          <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/40 p-12 text-center">
            <Code2 className="mx-auto h-9 w-9 text-slate-500" />
            <h3 className="mt-3 text-sm font-medium text-slate-200">
              Select a file or AST symbol to study
            </h3>
            <p className="mt-1 text-xs text-slate-400">
              Pick any file from the left to inspect its source code, functions, and classes, and
              generate grounded explanations.
            </p>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/80 p-4">
              <div className="min-w-0">
                <div className="truncate font-mono text-sm font-semibold text-white">
                  {selectedFile.file_path}
                  {selectedSymbol ? ` :: ${selectedSymbol}` : ""}
                </div>
                <div className="mt-0.5 text-xs text-slate-400">
                  {selectedFile.language} · {selectedFile.line_count} lines ·{" "}
                  {selectedFile.symbols.length} AST symbol
                  {selectedFile.symbols.length === 1 ? "" : "s"}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={explaining}
                  onClick={() => void runExplain("overview")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                >
                  {explaining ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  Explain
                </button>
                <button
                  type="button"
                  disabled={explaining}
                  onClick={() => void runExplain("implementation_details")}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
                >
                  <Wrench className="h-3.5 w-3.5 text-amber-400" />
                  Implementation Details
                </button>
                <button
                  type="button"
                  onClick={() =>
                    onAskFollowUp({
                      artifact_type: selectedSymbol ? "symbol_explanation" : "file_explanation",
                      title: selectedSymbol
                        ? `${selectedFile.file_path}::${selectedSymbol}`
                        : selectedFile.file_path,
                      file_path: selectedFile.file_path,
                      symbol_name: selectedSymbol ?? undefined,
                    })
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-300 hover:bg-indigo-500/25"
                >
                  <MessageCircleQuestion className="h-3.5 w-3.5" />
                  Ask Follow-Up
                </button>
              </div>
            </div>

            {error && (
              <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-300">
                {error}
              </div>
            )}

            {explanation && (
              <div className="space-y-4 rounded-xl border border-emerald-500/30 bg-slate-900/90 p-5">
                <div className="flex items-center justify-between">
                  <h3 className="text-base font-semibold text-white">{explanation.title}</h3>
                  <span className="text-[11px] text-slate-400">
                    {explanation.cached ? "Cached" : "Fresh"} · {explanation.content.focus}
                  </span>
                </div>
                <p className="text-sm leading-relaxed text-slate-200">
                  {explanation.content.overview}
                </p>
                <div>
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    How It Works
                  </h4>
                  <p className="mt-1 text-sm leading-relaxed text-slate-300">
                    {explanation.content.how_it_works}
                  </p>
                </div>

                {explanation.content.key_implementation_details?.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Key Implementation Details
                    </h4>
                    <div className="mt-2 space-y-2">
                      {explanation.content.key_implementation_details.map((item) => (
                        <div
                          key={item.title}
                          className="rounded-lg border border-slate-800 bg-slate-950/70 p-3"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-semibold text-emerald-300">
                              {item.title}
                            </span>
                            {item.citation && (
                              <button
                                type="button"
                                onClick={() => onSelectCitation(item.citation!)}
                                className="font-mono text-[11px] text-indigo-300 hover:underline"
                              >
                                {item.citation.file_path}:{item.citation.start_line}-
                                {item.citation.end_line}
                              </button>
                            )}
                          </div>
                          <p className="mt-1 text-xs leading-relaxed text-slate-300">
                            {item.explanation}
                          </p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {explanation.content.dependencies_and_interactions?.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Dependencies &amp; Interactions
                    </h4>
                    <ul className="mt-1 space-y-1 text-xs text-slate-300">
                      {explanation.content.dependencies_and_interactions.map((dep) => (
                        <li key={dep}>• {dep}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {explanation.content.edge_cases_and_notes?.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Edge Cases &amp; Notes
                    </h4>
                    <ul className="mt-1 space-y-1 text-xs text-slate-300">
                      {explanation.content.edge_cases_and_notes.map((note) => (
                        <li key={note}>• {note}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {explanation.content.citations?.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 border-t border-slate-800 pt-3">
                    {explanation.content.citations.map((cite, idx) => (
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
            )}

            {/* Source Preview */}
            <div className="rounded-xl border border-slate-800 bg-slate-900/60 overflow-hidden">
              <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900 px-4 py-2 text-xs text-slate-400">
                <span>Source Preview</span>
                {fileContent && (
                  <span className="font-mono">
                    Lines {fileContent.start_line}–{fileContent.end_line} of{" "}
                    {fileContent.total_lines}
                  </span>
                )}
              </div>
              {loadingCode ? (
                <div className="flex items-center gap-2 p-6 text-xs text-slate-400">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Loading source code...
                </div>
              ) : fileContent ? (
                <div className="max-h-96 overflow-auto p-3 font-mono text-xs text-slate-300">
                  {fileContent.content.split("\n").map((line, i) => (
                    <div key={fileContent.start_line + i} className="flex">
                      <span className="w-10 shrink-0 select-none pr-3 text-right text-slate-600">
                        {fileContent.start_line + i}
                      </span>
                      <span className="whitespace-pre">{line || " "}</span>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
