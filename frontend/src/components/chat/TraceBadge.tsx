import { AlertTriangle, CheckCircle2, Info, RotateCcw, ShieldCheck } from "lucide-react";
import type { MessageMetadata } from "../../types";

interface TraceBadgeProps {
  metadata?: MessageMetadata;
}

export function TraceBadge({ metadata }: TraceBadgeProps) {
  if (!metadata || Object.keys(metadata).length === 0) return null;

  const status = metadata.grounding_status;
  let statusBadge = (
    <span className="inline-flex items-center gap-1 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[11px] text-emerald-300">
      <ShieldCheck className="h-3 w-3" />
      Grounded
    </span>
  );

  if (status === "revised") {
    statusBadge = (
      <span className="inline-flex items-center gap-1 rounded-md border border-sky-500/30 bg-sky-500/10 px-2 py-0.5 text-[11px] text-sky-300">
        <CheckCircle2 className="h-3 w-3" />
        Verified (Revised)
      </span>
    );
  } else if (status === "insufficient_context") {
    statusBadge = (
      <span className="inline-flex items-center gap-1 rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-300">
        <AlertTriangle className="h-3 w-3" />
        Insufficient Context
      </span>
    );
  } else if (status === "out_of_scope") {
    statusBadge = (
      <span className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">
        <Info className="h-3 w-3" />
        Out of Scope
      </span>
    );
  }

  return (
    <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
      {statusBadge}
      {metadata.query_type && (
        <span className="rounded-md border border-slate-800 bg-slate-950 px-2 py-0.5 font-mono text-slate-400">
          {metadata.query_type}
        </span>
      )}
      {typeof metadata.retry_count === "number" && metadata.retry_count > 0 && (
        <span
          title={
            metadata.rewritten_queries?.length
              ? `Rewritten queries: ${metadata.rewritten_queries.join(" -> ")}`
              : undefined
          }
          className="inline-flex items-center gap-1 rounded-md border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-indigo-300"
        >
          <RotateCcw className="h-3 w-3" />
          {metadata.retry_count} rewrite{metadata.retry_count > 1 ? "s" : ""}
        </span>
      )}
      {typeof metadata.retrieved_count === "number" && metadata.retrieved_count > 0 && (
        <span className="text-slate-500">{metadata.retrieved_count} chunks</span>
      )}
      {typeof metadata.latency_ms === "number" && (
        <span className="text-slate-500">{(metadata.latency_ms / 1000).toFixed(1)}s</span>
      )}
    </div>
  );
}
