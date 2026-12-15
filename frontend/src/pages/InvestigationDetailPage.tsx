import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { getInvestigation } from "../lib/investigations";
import type { InvestigationDetail } from "../lib/investigations";

function formatBytes(bytes: number): string {
  return bytes < 1024 ? `${bytes} B` : `${(bytes / 1024).toFixed(1)} KiB`;
}

function evidenceLabel(type: string): string {
  return type.replaceAll("_", " ");
}

export function InvestigationDetailPage() {
  const { investigationId } = useParams();
  const [detail, setDetail] = useState<InvestigationDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!investigationId) return;
    let active = true;
    getInvestigation(investigationId)
      .then((item) => {
        if (active) setDetail(item);
      })
      .catch((requestError: unknown) => {
        if (active) setError(requestError instanceof Error ? requestError.message : "Unable to load this investigation.");
      });
    return () => {
      active = false;
    };
  }, [investigationId]);

  if (error) {
    return <p className="mx-auto max-w-5xl rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">{error}</p>;
  }
  if (!detail) return <p className="mx-auto max-w-5xl text-sm text-slate-400">Loading investigation…</p>;

  return (
    <section className="mx-auto max-w-5xl">
      <Link className="text-sm font-semibold text-cyan-300 hover:text-cyan-200" to="/investigations">← All investigations</Link>
      <p className="mt-7 font-mono text-xs font-semibold uppercase tracking-[0.18em] text-cyan-300">Persisted record</p>
      <h1 className="mt-3 break-all font-mono text-2xl font-semibold text-white">{detail.id}</h1>
      <p className="mt-3 text-sm text-slate-400">Created {new Date(detail.created_at).toLocaleString()} · {detail.file_count} file{detail.file_count === 1 ? "" : "s"} · {detail.status}</p>

      <section className="mt-8 rounded-xl border border-slate-800 bg-slate-900/30 p-5">
        <h2 className="text-sm font-semibold text-white">Stored file metadata</h2>
        <p className="mt-1 text-xs text-slate-500">Private source contents and storage paths are intentionally not exposed here.</p>
        <ul className="mt-4 divide-y divide-slate-800">
          {detail.files.map((file) => <li className="flex justify-between gap-4 py-3 font-mono text-sm text-slate-300" key={file.id}><span className="truncate">{file.name}</span><span className="shrink-0 text-slate-500">{formatBytes(file.size_bytes)}</span></li>)}
        </ul>
      </section>

      <section className="mt-8">
        <h2 className="text-lg font-semibold text-white">Observed evidence</h2>
        <p className="mt-1 text-sm text-slate-400">Deterministic extraction only. These records do not establish a root cause or a verified fix.</p>
        {detail.evidence.length === 0 ? <p className="mt-5 text-sm text-slate-500">No structured evidence was extracted.</p> : (
          <div className="mt-5 space-y-3">
            {detail.evidence.map((item) => (
              <article className="rounded-xl border border-slate-800 bg-slate-900/30 p-4" key={item.id}>
                <div className="flex flex-wrap items-center justify-between gap-2"><span className="rounded-full bg-cyan-400/10 px-2 py-1 text-xs font-semibold capitalize text-cyan-200">{evidenceLabel(item.type)}</span>{item.file_reference && <span className="font-mono text-xs text-slate-500">{item.file_reference}{item.start_line ? `:${item.start_line}` : ""}</span>}</div>
                <pre className="mt-3 max-h-56 overflow-auto whitespace-pre-wrap rounded-md bg-slate-950 p-3 text-xs leading-5 text-slate-300">{item.content}</pre>
              </article>
            ))}
          </div>
        )}
      </section>
    </section>
  );
}
