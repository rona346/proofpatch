import { apiPost, apiRequest } from "./auth";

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

export function listInvestigations(): Promise<InvestigationSummary[]> {
  return apiRequest<InvestigationSummary[]>("/api/investigations");
}

export function getInvestigation(investigationId: string): Promise<InvestigationDetail> {
  return apiRequest<InvestigationDetail>(`/api/investigations/${encodeURIComponent(investigationId)}`);
}

export function analyzeInvestigation(investigationId: string): Promise<Hypothesis[]> {
  return apiPost<Hypothesis[]>(`/api/investigations/${encodeURIComponent(investigationId)}/analyze`);
}

export function generatePatchProposal(
  investigationId: string,
  hypothesisId: number,
  artifactId: string,
): Promise<PatchProposal> {
  return apiPost<PatchProposal>(
    `/api/investigations/${encodeURIComponent(investigationId)}/hypotheses/${hypothesisId}/proposals`,
    { artifact_id: artifactId },
  );
}

export function generateRegressionTestProposal(
  investigationId: string,
  proposalId: number,
): Promise<RegressionTestProposal> {
  return apiPost<RegressionTestProposal>(
    `/api/investigations/${encodeURIComponent(investigationId)}/proposals/${proposalId}/test`,
  );
}

export function verifyProposal(
  investigationId: string,
  proposalId: number,
  testProposalId: number,
): Promise<VerificationRun> {
  return apiPost<VerificationRun>(
    `/api/investigations/${encodeURIComponent(investigationId)}/proposals/${proposalId}/verify`,
    { test_proposal_id: testProposalId },
  );
}
