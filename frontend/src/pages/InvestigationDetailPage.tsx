import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import {
  analyzeInvestigation,
  generatePatchProposal,
  generateRegressionTestProposal,
  getInvestigation,
  verifyProposal,
} from "../lib/investigations";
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
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [generatingHypothesisId, setGeneratingHypothesisId] = useState<number | null>(null);
  const [proposalError, setProposalError] = useState<string | null>(null);
  const [generatingTestProposalId, setGeneratingTestProposalId] = useState<number | null>(null);
  const [testProposalError, setTestProposalError] = useState<string | null>(null);
  const [verificationRunError, setVerificationRunError] = useState<string | null>(null);
  const [verifyingTestProposalId, setVerifyingTestProposalId] = useState<number | null>(null);
  const [selectedArtifacts, setSelectedArtifacts] = useState<Record<number, string>>({});

  const refreshDetail = useCallback(async () => {
    if (!investigationId) return;
    try {
      setDetail(await getInvestigation(investigationId));
    } catch (requestError) {
      setLoadError(requestError instanceof Error ? requestError.message : "Unable to load this investigation.");
    } finally {
      setIsLoading(false);
    }
  }, [investigationId]);

  function retryLoading() {
    setIsLoading(true);
    setLoadError(null);
    void refreshDetail();
  }

  useEffect(() => {
    if (!investigationId) return;
    let active = true;
    getInvestigation(investigationId)
      .then((item) => {
        if (active) setDetail(item);
      })
      .catch((requestError: unknown) => {
        if (active) setLoadError(requestError instanceof Error ? requestError.message : "Unable to load this investigation.");
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [investigationId]);

  async function handleAnalysis() {
    if (!investigationId || !detail) return;
    setIsAnalyzing(true);
    setAnalysisError(null);
    try {
      await analyzeInvestigation(investigationId);
      await refreshDetail();
    } catch (requestError) {
      setAnalysisError(
        requestError instanceof Error ? requestError.message : "Unable to analyze this investigation.",
      );
    } finally {
      setIsAnalyzing(false);
    }
  }

  async function handleProposal(hypothesisId: number, artifactId: string) {
    if (!investigationId || !artifactId) return;
    setGeneratingHypothesisId(hypothesisId);
    setProposalError(null);
    try {
      await generatePatchProposal(investigationId, hypothesisId, artifactId);
      await refreshDetail();
    } catch (requestError) {
      setProposalError(
        requestError instanceof Error ? requestError.message : "Unable to generate a patch proposal.",
      );
    } finally {
      setGeneratingHypothesisId(null);
    }
  }

  async function handleTestProposal(proposalId: number) {
    if (!investigationId) return;
    setGeneratingTestProposalId(proposalId);
    setTestProposalError(null);
    try {
      await generateRegressionTestProposal(investigationId, proposalId);
      await refreshDetail();
    } catch (requestError) {
      setTestProposalError(
        requestError instanceof Error ? requestError.message : "Unable to generate a regression test proposal.",
      );
    } finally {
      setGeneratingTestProposalId(null);
    }
  }

  async function handleVerification(proposalId: number, testProposalId: number) {
    if (!investigationId) return;
    setVerifyingTestProposalId(testProposalId);
    setVerificationRunError(null);
    try {
      await verifyProposal(investigationId, proposalId, testProposalId);
      await refreshDetail();
    } catch (requestError) {
      setVerificationRunError(
        requestError instanceof Error ? requestError.message : "Unable to record verification.",
      );
    } finally {
      setVerifyingTestProposalId(null);
    }
  }

  function verificationLabel(outcome: string, status: string): string {
    if (outcome === "runner_unavailable") return "RUNNER UNAVAILABLE";
    if (outcome === "passed" && status === "verified") return "PASSED";
    if (outcome === "failed") return "FAILED";
    if (outcome === "timeout") return "NOT VERIFIED · TIMEOUT";
    return "NOT VERIFIED";
  }

  if (isLoading) return <p className="mx-auto max-w-5xl text-sm text-slate-400">Loading investigation…</p>;
  if (loadError) {
    return (
      <section className="mx-auto max-w-5xl rounded-lg border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-200">
        <p>{loadError}</p>
        <button className="mt-3 font-semibold text-cyan-200 hover:text-cyan-100" onClick={retryLoading} type="button">Retry loading</button>
      </section>
    );
  }
  if (!detail) return null;

  const canAnalyze = detail.evidence.length > 0;

  return (
    <section className="mx-auto max-w-5xl">
      <Link className="text-sm font-semibold text-cyan-300 hover:text-cyan-200" to="/investigations">← All investigations</Link>
      <p className="mt-7 font-mono text-xs font-semibold uppercase tracking-[0.18em] text-cyan-300">Persisted record</p>
      <h1 className="mt-3 break-all font-mono text-2xl font-semibold text-white">{detail.id}</h1>
      <p className="mt-3 text-sm text-slate-400">Created {new Date(detail.created_at).toLocaleString()} · {detail.file_count} file{detail.file_count === 1 ? "" : "s"} · {detail.status}</p>

      <section className="mt-8 rounded-xl border border-amber-400/30 bg-amber-400/5 p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="font-mono text-xs font-semibold uppercase tracking-[0.16em] text-amber-200">AI investigation</p>
            <h2 className="mt-2 text-lg font-semibold text-white">Unverified hypotheses</h2>
            <p className="mt-1 max-w-2xl text-sm leading-6 text-slate-400">AI suggestions are separate from observed evidence. They are not confirmed causes and do not verify a fix.</p>
          </div>
          <button
            className="rounded-lg bg-amber-300 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-amber-200 disabled:cursor-not-allowed disabled:opacity-50"
            disabled={!canAnalyze || isAnalyzing}
            onClick={() => void handleAnalysis()}
            type="button"
          >
            {isAnalyzing ? "Analyzing evidence…" : detail.hypotheses.length > 0 ? "Analyze again" : "Analyze investigation"}
          </button>
        </div>
        {!canAnalyze && <p className="mt-4 text-sm text-amber-100">Analysis needs observed evidence. This intake has no extractable evidence to send.</p>}
        {analysisError && (
          <div className="mt-4 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
            <p>{analysisError}</p>
            <button className="mt-2 font-semibold text-cyan-200 hover:text-cyan-100" disabled={isAnalyzing} onClick={() => void handleAnalysis()} type="button">Retry analysis</button>
          </div>
        )}
        {detail.hypotheses.length === 0 && !isAnalyzing && !analysisError && canAnalyze && <p className="mt-4 text-sm text-slate-400">No AI hypotheses have been requested yet.</p>}
        {detail.hypotheses.length > 0 && (
          <div className="mt-5 space-y-3">
            {detail.hypotheses.map((hypothesis) => {
              const supportingArtifacts = detail.files.filter((file) => detail.evidence.some(
                (item) => hypothesis.evidence_ids.includes(item.id) && item.source_artifact_id === file.id,
              ));
              const selectedArtifact = selectedArtifacts[hypothesis.id] ?? supportingArtifacts[0]?.id ?? "";
              const proposals = detail.proposals.filter((proposal) => proposal.hypothesis_id === hypothesis.id);
              return (
              <article className="rounded-xl border border-amber-400/20 bg-slate-950/60 p-4" key={hypothesis.id}>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <span className="rounded-full border border-amber-300/40 bg-amber-300/10 px-2 py-1 text-xs font-bold tracking-wide text-amber-100">AI HYPOTHESIS · UNVERIFIED</span>
                  <span className="text-xs font-semibold capitalize text-slate-400">{hypothesis.confidence} confidence</span>
                </div>
                <h3 className="mt-3 text-base font-semibold text-white">{hypothesis.claim}</h3>
                <p className="mt-2 text-sm leading-6 text-slate-300">{hypothesis.rationale}</p>
                <div className="mt-4 border-t border-slate-800 pt-3">
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Supporting observed evidence</p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {hypothesis.evidence_ids.map((evidenceId) => (
                      <a className="rounded bg-cyan-400/10 px-2 py-1 font-mono text-xs text-cyan-200 hover:bg-cyan-400/20" href={`#evidence-${evidenceId}`} key={evidenceId}>{evidenceId}</a>
                    ))}
                  </div>
                </div>
                <div className="mt-4 border-t border-slate-800 pt-3">
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Evidence-linked proposed change</p>
                  {supportingArtifacts.length === 0 ? (
                    <p className="mt-2 text-sm text-slate-500">No uploaded source artifact is directly referenced by this hypothesis's evidence.</p>
                  ) : (
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <select
                        aria-label={`Target artifact for hypothesis ${hypothesis.id}`}
                        className="rounded-md border border-slate-700 bg-slate-900 px-2 py-2 text-sm text-slate-200"
                        onChange={(event) => setSelectedArtifacts((current) => ({ ...current, [hypothesis.id]: event.target.value }))}
                        value={selectedArtifact}
                      >
                        {supportingArtifacts.map((file) => <option key={file.id} value={file.id}>{file.name}</option>)}
                      </select>
                      <button
                        className="rounded-md border border-cyan-300/40 px-3 py-2 text-sm font-semibold text-cyan-100 hover:bg-cyan-300/10 disabled:cursor-not-allowed disabled:opacity-50"
                        disabled={generatingHypothesisId !== null}
                        onClick={() => void handleProposal(hypothesis.id, selectedArtifact)}
                        type="button"
                      >
                        {generatingHypothesisId === hypothesis.id ? "Generating proposal…" : "Generate proposed change"}
                      </button>
                    </div>
                  )}
                  {proposalError && generatingHypothesisId === null && <p className="mt-2 text-sm text-rose-200">{proposalError}</p>}
                  {proposals.length > 0 && (
                    <div className="mt-4 space-y-3">
                      {proposals.map((proposal) => (
                        <article className="rounded-lg border border-cyan-300/20 bg-slate-900/70 p-3" key={proposal.id}>
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="rounded-full border border-cyan-300/40 bg-cyan-300/10 px-2 py-1 text-xs font-bold tracking-wide text-cyan-100">AI-GENERATED · UNVERIFIED</span>
                            <span className="font-mono text-xs text-slate-500">Lines {proposal.start_line}–{proposal.end_line}</span>
                          </div>
                          <p className="mt-3 text-sm leading-6 text-slate-300">{proposal.rationale}</p>
                          <p className="mt-3 text-xs font-semibold uppercase tracking-wide text-slate-500">Supporting observed evidence</p>
                          <div className="mt-2 flex flex-wrap gap-2">{proposal.evidence_ids.map((id) => <a className="rounded bg-cyan-400/10 px-2 py-1 font-mono text-xs text-cyan-200" href={`#evidence-${id}`} key={id}>{id}</a>)}</div>
                          <p className="mt-3 text-xs font-semibold uppercase tracking-wide text-slate-500">Unified diff preview · not applied</p>
                          <pre className="mt-2 max-h-80 overflow-auto whitespace-pre rounded-md bg-slate-950 p-3 text-xs leading-5 text-slate-300">{proposal.unified_diff}</pre>
                          <div className="mt-4 border-t border-slate-800 pt-3">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Regression test proposal</p>
                              <button
                                className="rounded-md border border-violet-300/40 px-3 py-2 text-sm font-semibold text-violet-100 hover:bg-violet-300/10 disabled:cursor-not-allowed disabled:opacity-50"
                                disabled={generatingTestProposalId !== null}
                                onClick={() => void handleTestProposal(proposal.id)}
                                type="button"
                              >
                                {generatingTestProposalId === proposal.id ? "Generating test…" : "Generate regression test"}
                              </button>
                            </div>
                            {testProposalError && generatingTestProposalId === null && <p className="mt-2 text-sm text-rose-200">{testProposalError}</p>}
                            {detail.test_proposals.filter((test) => test.patch_proposal_id === proposal.id).map((test) => (
                              <article className="mt-3 rounded-lg border border-violet-300/20 bg-slate-950/70 p-3" key={test.id}>
                                <span className="rounded-full border border-violet-300/40 bg-violet-300/10 px-2 py-1 text-xs font-bold tracking-wide text-violet-100">AI-GENERATED · UNVERIFIED</span>
                                <p className="mt-3 text-sm text-slate-300"><strong className="text-slate-100">Purpose:</strong> {test.purpose}</p>
                                <p className="mt-2 text-sm text-slate-300"><strong className="text-slate-100">Expected behavior:</strong> {test.expected_behavior}</p>
                                <p className="mt-2 text-xs uppercase tracking-wide text-slate-500">{test.framework} · evidence: {test.evidence_ids.join(", ")}</p>
                                <p className="mt-3 text-xs font-semibold uppercase tracking-wide text-slate-500">Proposed test code · not executed</p>
                                <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap rounded-md bg-slate-950 p-3 text-xs leading-5 text-slate-300">{test.test_code}</pre>
                                <button
                                  className="mt-3 rounded-md border border-rose-300/40 px-3 py-2 text-sm font-semibold text-rose-100 hover:bg-rose-300/10 disabled:cursor-not-allowed disabled:opacity-50"
                                  disabled={verifyingTestProposalId !== null}
                                  onClick={() => void handleVerification(proposal.id, test.id)}
                                  type="button"
                                >
                                  {verifyingTestProposalId === test.id ? "Checking runner…" : "Verify proposed fix"}
                                </button>
                                {verificationRunError && verifyingTestProposalId === null && <p className="mt-2 text-sm text-rose-200">{verificationRunError}</p>}
                              </article>
                            ))}
                          </div>
                        </article>
                      ))}
                    </div>
                  )}
                </div>
              </article>
              );
            })}
          </div>
        )}
      </section>

      <section className="mt-8 rounded-xl border border-slate-800 bg-slate-900/30 p-5">
        <h2 className="text-lg font-semibold text-white">Verification results</h2>
        <p className="mt-1 text-sm text-slate-400">Only persisted runner results appear here. Proposed tests are never treated as passed before execution.</p>
        {detail.verification_runs.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">No verification runs recorded.</p>
        ) : (
          <div className="mt-4 space-y-3">
            {detail.verification_runs.map((run) => (
              <article className="rounded-lg border border-slate-800 bg-slate-950/60 p-4" key={run.id}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className={`rounded-full px-2 py-1 text-xs font-bold tracking-wide ${run.outcome === "passed" && run.status === "verified" ? "bg-emerald-400/10 text-emerald-200" : "bg-rose-400/10 text-rose-200"}`}>{verificationLabel(run.outcome, run.status)}</span>
                  <span className="font-mono text-xs text-slate-500">Run {run.id} · test {run.test_proposal_id}</span>
                </div>
                <p className="mt-3 text-sm text-slate-300">{run.output_summary}</p>
                <p className="mt-2 text-xs text-slate-500">Outcome: {run.outcome} · exit code: {run.exit_code ?? "—"} · runner: {run.runner_version}</p>
                {run.outcome === "runner_unavailable" && <p className="mt-3 text-sm text-amber-200">Verification is unavailable because no verified isolated execution backend is configured. The test was not executed and this result is not a pass.</p>}
              </article>
            ))}
          </div>
        )}
      </section>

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
              <article className="rounded-xl border border-slate-800 bg-slate-900/30 p-4" id={`evidence-${item.id}`} key={item.id}>
                <div className="flex flex-wrap items-center justify-between gap-2"><span className="rounded-full bg-cyan-400/10 px-2 py-1 text-xs font-semibold capitalize text-cyan-200">{evidenceLabel(item.type)}</span><span className="font-mono text-xs text-slate-500">{item.id}{item.file_reference ? ` · ${item.file_reference}${item.start_line ? `:${item.start_line}` : ""}` : ""}</span></div>
                <pre className="mt-3 max-h-56 overflow-auto whitespace-pre-wrap rounded-md bg-slate-950 p-3 text-xs leading-5 text-slate-300">{item.content}</pre>
              </article>
            ))}
          </div>
        )}
      </section>
    </section>
  );
}
