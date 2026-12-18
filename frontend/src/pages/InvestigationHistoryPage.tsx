import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { listInvestigations } from "../lib/investigations";
import type { InvestigationSummary } from "../lib/investigations";

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function statusLabel(status: string): string { return status.replaceAll("_", " "); }

export function InvestigationHistoryPage() {
  const [investigations, setInvestigations] = useState<InvestigationSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const loadInvestigations = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try { setInvestigations(await listInvestigations()); }
    catch (requestError) { setError(requestError instanceof Error ? requestError.message : "Unable to load investigations."); }
    finally { setIsLoading(false); }
  }, []);

  useEffect(() => {
    let active = true;
    listInvestigations()
      .then((items) => { if (active) setInvestigations(items); })
      .catch((requestError: unknown) => {
        if (active) setError(requestError instanceof Error ? requestError.message : "Unable to load investigations.");
      })
      .finally(() => { if (active) setIsLoading(false); });
    return () => { active = false; };
  }, []);

  return (
    <section className="page-shell">
      <header className="page-header">
        <div><p className="page-eyebrow">Workspace history</p><h1 className="page-title">Investigations</h1><p className="page-description">Review persisted intake records and follow each case from observed evidence to a cautious, evidence-linked conclusion.</p></div>
        <Link className="primary-button history-new-investigation-desktop shrink-0 px-4 py-3" to="/">New Investigation</Link>
      </header>

      <div className="mt-7 flex items-center justify-between gap-4"><div><p className="panel-heading">Investigation history</p>{investigations && !error && <p className="field-help mt-1">{investigations.length} investigation{investigations.length === 1 ? "" : "s"} persisted</p>}</div><Link className="primary-button history-new-investigation-mobile px-4 py-2.5" to="/">New Investigation</Link></div>

      {isLoading && <div aria-label="Loading investigations" aria-live="polite" className="mt-4 space-y-3" role="status"><div className="panel h-24 p-5"><div className="skeleton h-4 w-2/5" /><div className="skeleton mt-3 h-3 w-3/5" /></div><div className="panel h-24 p-5"><div className="skeleton h-4 w-1/3" /><div className="skeleton mt-3 h-3 w-1/2" /></div><div className="panel h-24 p-5"><div className="skeleton h-4 w-1/2" /><div className="skeleton mt-3 h-3 w-2/3" /></div></div>}

      {!isLoading && error && <div className="alert-error mt-4 flex flex-col items-start justify-between gap-4 px-4 py-4 sm:flex-row sm:items-center" role="alert"><span>{error}</span><button className="secondary-button px-3 py-2" onClick={() => void loadInvestigations()} type="button">Retry</button></div>}

      {!isLoading && !error && investigations?.length === 0 && <div className="panel mt-4 px-6 py-12 text-center"><div aria-hidden="true" className="mx-auto grid size-12 place-items-center rounded-2xl" style={{ background: "var(--emerald-soft)", color: "var(--emerald)" }}>⌁</div><h2 className="mt-4 text-xl font-bold" style={{ color: "var(--text-primary)" }}>No investigations yet</h2><p className="panel-copy mx-auto mt-2 max-w-md">Start with an error log and a few relevant source files. ProofPatch will keep the observed evidence reviewable.</p><Link className="primary-button mt-5 px-4 py-3" to="/">Start your first investigation</Link></div>}

      {!isLoading && !error && investigations && investigations.length > 0 && <div className="mt-4 space-y-3">{investigations.map((investigation) => <Link className="history-row px-5 py-4 sm:px-6 sm:py-5" key={investigation.id} to={`/investigations/${investigation.id}`}><div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between"><div className="min-w-0"><p className="field-help">Investigation</p><p className="history-id mt-1">{investigation.id}</p></div><div className="flex items-center justify-between gap-5 sm:justify-end"><div className="text-left sm:text-right"><p className="field-help">Created</p><p className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>{formatDate(investigation.created_at)}</p></div><span className="status-pill px-2.5 py-1">{statusLabel(investigation.status)}</span></div></div><div className="mt-4 flex items-center justify-between border-t pt-3" style={{ borderColor: "var(--border)" }}><span className="field-help">{investigation.file_count} file{investigation.file_count === 1 ? "" : "s"}</span><span className="text-sm font-bold" style={{ color: "var(--teal)" }}>Open record <span aria-hidden="true">→</span></span></div></Link>)}</div>}
    </section>
  );
}
