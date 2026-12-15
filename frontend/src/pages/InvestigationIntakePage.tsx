import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import type { ChangeEvent, FormEvent } from "react";

const MAX_FILES = 20;
const MAX_FILE_BYTES = 1024 * 1024;
const MAX_TOTAL_BYTES = 5 * 1024 * 1024;
const ACCEPTED_EXTENSIONS = [".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".txt"];
const ACCEPT_ATTRIBUTE = ACCEPTED_EXTENSIONS.join(",");

type AcceptedFile = {
  name: string;
  size_bytes: number;
  preview: string;
  truncated: boolean;
};

type Evidence = {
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

type IntakeResult = {
  intake_id: string;
  status: "received";
  files: AcceptedFile[];
  evidence: Evidence[];
};

type ErrorResponse = {
  message?: string;
};

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KiB`;
}

function localValidation(files: File[]): string | null {
  if (files.length === 0) return "Add at least one source file.";
  if (files.length > MAX_FILES) return `Add no more than ${MAX_FILES} files.`;
  const total = files.reduce((sum, file) => sum + file.size, 0);
  if (total > MAX_TOTAL_BYTES) return "Selected files exceed the 5 MiB total limit.";
  for (const file of files) {
    const extension = `.${file.name.split(".").pop()?.toLowerCase() ?? ""}`;
    if (!ACCEPTED_EXTENSIONS.includes(extension)) {
      return `${file.name} is not an allowed source file.`;
    }
    if (file.size === 0) return `${file.name} is empty.`;
    if (file.size > MAX_FILE_BYTES) return `${file.name} exceeds the 1 MiB file limit.`;
  }
  return null;
}

function evidenceLabel(type: string): string {
  return type.replaceAll("_", " ");
}

export function InvestigationIntakePage() {
  const [errorLog, setErrorLog] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<IntakeResult | null>(null);

  const localError = useMemo(() => localValidation(files), [files]);
  const totalSize = useMemo(() => files.reduce((sum, file) => sum + file.size, 0), [files]);

  function onFilesChanged(event: ChangeEvent<HTMLInputElement>) {
    setResult(null);
    setError(null);
    setFiles(Array.from(event.target.files ?? []));
  }

  function removeFile(name: string) {
    setResult(null);
    setFiles((current) => current.filter((file) => file.name !== name));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setResult(null);

    if (!errorLog.trim()) {
      setError("Add the error log or traceback before submitting.");
      return;
    }
    if (localError) {
      setError(localError);
      return;
    }

    const formData = new FormData();
    formData.append("error_log", errorLog);
    files.forEach((file) => formData.append("source_files", file));

    setIsSubmitting(true);
    try {
      const response = await fetch(
        `${import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000"}/api/investigations`,
        { method: "POST", body: formData },
      );
      const body = (await response.json()) as IntakeResult & ErrorResponse;
      if (!response.ok) {
        throw new Error(body.message ?? "The intake request could not be accepted.");
      }
      setResult(body);
    } catch (submissionError) {
      setError(
        submissionError instanceof Error
          ? submissionError.message
          : "The intake request could not be accepted.",
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <section className="mx-auto max-w-5xl">
      <p className="font-mono text-xs font-semibold uppercase tracking-[0.18em] text-cyan-300">New investigation</p>
      <h1 className="mt-4 text-4xl font-semibold tracking-tight text-white">Start with the evidence.</h1>
      <p className="mt-4 max-w-2xl text-lg leading-8 text-slate-400">
        Submit an error log and relevant text files. ProofPatch extracts observed traceback and source evidence only; it does not execute code or generate conclusions.
      </p>

      <form className="mt-10 space-y-7" onSubmit={submit}>
        <label className="block">
          <span className="text-sm font-semibold text-slate-200">Error log or traceback</span>
          <textarea
            className="mt-2 min-h-52 w-full rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 font-mono text-sm leading-6 text-slate-100 outline-none placeholder:text-slate-600 focus:border-cyan-400"
            maxLength={64 * 1024}
            onChange={(event) => setErrorLog(event.target.value)}
            placeholder="Paste the observed error or traceback…"
            value={errorLog}
          />
          <span className="mt-2 block text-xs text-slate-500">Required. Maximum 64 KiB.</span>
        </label>

        <div>
          <label className="block text-sm font-semibold text-slate-200" htmlFor="source-files">
            Relevant source files
          </label>
          <input
            accept={ACCEPT_ATTRIBUTE}
            className="mt-2 block w-full cursor-pointer rounded-xl border border-dashed border-slate-700 bg-slate-900/60 px-4 py-5 text-sm text-slate-300 file:mr-4 file:rounded-md file:border-0 file:bg-cyan-400 file:px-3 file:py-2 file:text-sm file:font-semibold file:text-slate-950 hover:border-cyan-400"
            id="source-files"
            multiple
            onChange={onFilesChanged}
            type="file"
          />
          <p className="mt-2 text-xs leading-5 text-slate-500">
            {ACCEPTED_EXTENSIONS.join(", ")} only · up to {MAX_FILES} files · 1 MiB each · 5 MiB total
          </p>
        </div>

        {files.length > 0 && (
          <div className="overflow-hidden rounded-xl border border-slate-800">
            <div className="flex items-center justify-between bg-slate-900 px-4 py-3 text-sm">
              <span className="font-semibold text-slate-200">Selected files</span>
              <span className="text-slate-500">{formatBytes(totalSize)} total</span>
            </div>
            <ul className="divide-y divide-slate-800">
              {files.map((file) => (
                <li className="flex items-center justify-between gap-4 px-4 py-3" key={`${file.name}-${file.size}`}>
                  <span className="min-w-0 truncate font-mono text-sm text-slate-300">{file.name}</span>
                  <span className="shrink-0 text-xs text-slate-500">{formatBytes(file.size)}</span>
                  <button
                    className="shrink-0 text-xs font-semibold text-slate-400 hover:text-rose-300"
                    onClick={() => removeFile(file.name)}
                    type="button"
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {error && <p className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">{error}</p>}

        <button
          className="rounded-lg bg-cyan-400 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:cursor-not-allowed disabled:opacity-50"
          disabled={isSubmitting}
          type="submit"
        >
          {isSubmitting ? "Submitting intake…" : "Submit intake"}
        </button>
      </form>

      {result && (
        <section className="mt-10 rounded-xl border border-emerald-400/30 bg-emerald-400/5 p-6" aria-live="polite">
          <p className="text-sm font-semibold text-emerald-200">Intake received</p>
          <p className="mt-1 text-sm text-slate-400">Files are stored privately. The records below are extracted observations, not AI conclusions or verified fixes.</p>
          <Link className="mt-3 inline-block text-sm font-semibold text-cyan-200 hover:text-cyan-100" to={`/investigations/${result.intake_id}`}>Open persisted investigation →</Link>
          <div className="mt-5 space-y-4">
            {result.files.map((file) => (
              <article className="rounded-lg border border-slate-800 bg-slate-950/70 p-4" key={file.name}>
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h2 className="font-mono text-sm font-semibold text-slate-100">{file.name}</h2>
                  <span className="text-xs text-slate-500">{formatBytes(file.size_bytes)}</span>
                </div>
                <pre className="mt-3 max-h-52 overflow-auto whitespace-pre-wrap rounded-md bg-slate-900 p-3 text-xs leading-5 text-slate-300">
                  {file.preview}{file.truncated ? "\n… preview truncated" : ""}
                </pre>
              </article>
            ))}
          </div>
          <div className="mt-7 border-t border-emerald-400/20 pt-6">
            <h2 className="text-sm font-semibold text-emerald-100">Observed evidence</h2>
            {result.evidence.length === 0 ? (
              <p className="mt-2 text-sm text-slate-400">No structured traceback, exception, timestamp, or severity markers were found in this log.</p>
            ) : (
              <div className="mt-4 space-y-3">
                {result.evidence.map((item) => (
                  <article className="rounded-lg border border-slate-800 bg-slate-950/70 p-4" key={item.id}>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="rounded-full bg-cyan-400/10 px-2 py-1 text-xs font-semibold capitalize text-cyan-200">
                        {evidenceLabel(item.type)}
                      </span>
                      {item.file_reference && (
                        <span className="font-mono text-xs text-slate-500">
                          {item.file_reference}{item.start_line ? `:${item.start_line}${item.end_line && item.end_line !== item.start_line ? `-${item.end_line}` : ""}` : ""}
                        </span>
                      )}
                    </div>
                    <pre className="mt-3 max-h-56 overflow-auto whitespace-pre-wrap rounded-md bg-slate-900 p-3 text-xs leading-5 text-slate-300">{item.content}</pre>
                    {item.occurrence_count > 1 && <p className="mt-2 text-xs text-slate-500">Observed {item.occurrence_count} times.</p>}
                  </article>
                ))}
              </div>
            )}
          </div>
        </section>
      )}
    </section>
  );
}
