import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { listInvestigations } from "../lib/investigations";
import type { InvestigationSummary } from "../lib/investigations";

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

export function InvestigationHistoryPage() {
  const [investigations, setInvestigations] = useState<InvestigationSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    listInvestigations()
      .then((items) => {
        if (active) setInvestigations(items);
      })
      .catch((requestError: unknown) => {
        if (active) setError(requestError instanceof Error ? requestError.message : "Unable to load investigations.");
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <section className="mx-auto max-w-5xl">
      <p className="font-mono text-xs font-semibold uppercase tracking-[0.18em] text-cyan-300">Read-only history</p>
      <h1 className="mt-4 text-4xl font-semibold tracking-tight text-white">Investigations</h1>
      <p className="mt-4 text-lg text-slate-400">Persisted intake metadata and observed evidence. No analysis has been generated.</p>

      {error && <p className="mt-8 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">{error}</p>}
      {investigations === null && !error && <p className="mt-8 text-sm text-slate-400">Loading investigation history…</p>}
      {investigations?.length === 0 && (
        <div className="mt-8 rounded-xl border border-dashed border-slate-700 p-6 text-sm text-slate-400">
          No investigations yet. <Link className="font-semibold text-cyan-300 hover:text-cyan-200" to="/">Submit the first intake.</Link>
        </div>
      )}
      {investigations && investigations.length > 0 && (
        <div className="mt-8 divide-y divide-slate-800 overflow-hidden rounded-xl border border-slate-800">
          {investigations.map((investigation) => (
            <Link
              className="block bg-slate-900/30 px-5 py-4 transition hover:bg-slate-900"
              key={investigation.id}
              to={`/investigations/${investigation.id}`}
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span className="font-mono text-sm font-semibold text-cyan-200">{investigation.id}</span>
                <span className="rounded-full bg-slate-800 px-2 py-1 text-xs capitalize text-slate-300">{investigation.status}</span>
              </div>
              <p className="mt-2 text-sm text-slate-400">{formatDate(investigation.created_at)} · {investigation.file_count} file{investigation.file_count === 1 ? "" : "s"}</p>
            </Link>
          ))}
        </div>
      )}
    </section>
  );
}
