const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export type Evidence = {
  id: string;
  type: string;
  source_artifact_id: string | null;
  file_reference: string | null;
  start_line: number | null;
  end_line: number | null;
  content: string;
  extraction_method: string;
  occurrence_count: number;
};

export type InvestigationSummary = {
  id: string;
  created_at: string;
  status: string;
  file_count: number;
};

export type Hypothesis = {
  id: number;
  claim: string;
  rationale: string;
  evidence_ids: string[];
  confidence: "low" | "medium" | "high";
  status: "unverified";
};

export type PatchProposal = {
  id: number;
  hypothesis_id: number;
  artifact_id: string;
  evidence_ids: string[];
  start_line: number;
  end_line: number;
  rationale: string;
  unified_diff: string;
  status: "unverified";
  created_at: string;
};

export type RegressionTestProposal = {
  id: number;
  patch_proposal_id: number;
  hypothesis_id: number;
  evidence_ids: string[];
  purpose: string;
  expected_behavior: string;
  framework: "pytest";
  test_code: string;
  status: "unverified";
  created_at: string;
};

export type VerificationRun = {
  id: number;
  patch_proposal_id: number;
  test_proposal_id: number;
  status: "verified" | "not_verified" | "inconclusive";
  outcome: "passed" | "failed" | "timeout" | "runner_unavailable" | "patch_failed";
  exit_code: number | null;
  output_summary: string;
  runner_version: string;
  started_at: string;
  finished_at: string;
};

export type InvestigationDetail = InvestigationSummary & {
  files: Array<{ id: string; name: string; size_bytes: number; sha256: string }>;
  evidence: Evidence[];
  hypotheses: Hypothesis[];
  proposals: PatchProposal[];
  test_proposals: RegressionTestProposal[];
  verification_runs: VerificationRun[];
};

type ErrorResponse = { detail?: string; message?: string };

async function request<T>(path: string): Promise<T> {
  const response = await fetch(`${apiBaseUrl}${path}`);
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ErrorResponse;
    throw new Error(body.detail ?? body.message ?? "The request could not be completed.");
  }
  return (await response.json()) as T;
}

async function post<T>(path: string, body?: object): Promise<T> {
  const response = await fetch(`${apiBaseUrl}${path}`, {
    method: "POST",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ErrorResponse;
    throw new Error(body.detail ?? body.message ?? "The analysis request could not be completed.");
  }
  return (await response.json()) as T;
}

export function listInvestigations(): Promise<InvestigationSummary[]> {
  return request<InvestigationSummary[]>("/api/investigations");
}

export function getInvestigation(investigationId: string): Promise<InvestigationDetail> {
  return request<InvestigationDetail>(`/api/investigations/${encodeURIComponent(investigationId)}`);
}

export function analyzeInvestigation(investigationId: string): Promise<Hypothesis[]> {
  return post<Hypothesis[]>(`/api/investigations/${encodeURIComponent(investigationId)}/analyze`);
}

export function generatePatchProposal(
  investigationId: string,
  hypothesisId: number,
  artifactId: string,
): Promise<PatchProposal> {
  return post<PatchProposal>(
    `/api/investigations/${encodeURIComponent(investigationId)}/hypotheses/${hypothesisId}/proposals`,
    { artifact_id: artifactId },
  );
}

export function generateRegressionTestProposal(
  investigationId: string,
  proposalId: number,
): Promise<RegressionTestProposal> {
  return post<RegressionTestProposal>(
    `/api/investigations/${encodeURIComponent(investigationId)}/proposals/${proposalId}/test`,
  );
}

export function verifyProposal(
  investigationId: string,
  proposalId: number,
  testProposalId: number,
): Promise<VerificationRun> {
  return post<VerificationRun>(
    `/api/investigations/${encodeURIComponent(investigationId)}/proposals/${proposalId}/verify`,
    { test_proposal_id: testProposalId },
  );
}
