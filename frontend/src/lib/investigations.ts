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

export type InvestigationDetail = InvestigationSummary & {
  files: Array<{ id: string; name: string; size_bytes: number; sha256: string }>;
  evidence: Evidence[];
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

export function listInvestigations(): Promise<InvestigationSummary[]> {
  return request<InvestigationSummary[]>("/api/investigations");
}

export function getInvestigation(investigationId: string): Promise<InvestigationDetail> {
  return request<InvestigationDetail>(`/api/investigations/${encodeURIComponent(investigationId)}`);
}
