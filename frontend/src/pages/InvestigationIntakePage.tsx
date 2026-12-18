import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import type { ChangeEvent, DragEvent, FormEvent } from "react";

const MAX_FILES = 20;
const MAX_FILE_BYTES = 1024 * 1024;
const MAX_TOTAL_BYTES = 5 * 1024 * 1024;
const ACCEPTED_EXTENSIONS = [".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".txt"];
const ACCEPT_ATTRIBUTE = ACCEPTED_EXTENSIONS.join(",");

type AcceptedFile = { name: string; size_bytes: number; preview: string; truncated: boolean };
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
type IntakeResult = { intake_id: string; status: "received"; files: AcceptedFile[]; evidence: Evidence[] };
type ErrorResponse = { message?: string };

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
    if (!ACCEPTED_EXTENSIONS.includes(extension)) return `${file.name} is not an allowed source file.`;
    if (file.size === 0) return `${file.name} is empty.`;
    if (file.size > MAX_FILE_BYTES) return `${file.name} exceeds the 1 MiB file limit.`;
  }
  return null;
}

function evidenceLabel(type: string): string { return type.replaceAll("_", " "); }

export function InvestigationIntakePage() {
  const [errorLog, setErrorLog] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<IntakeResult | null>(null);
  const localError = useMemo(() => localValidation(files), [files]);
  const totalSize = useMemo(() => files.reduce((sum, file) => sum + file.size, 0), [files]);

  function selectFiles(nextFiles: File[]) {
    setResult(null);
    setError(null);
    setFiles(nextFiles);
  }

  function onFilesChanged(event: ChangeEvent<HTMLInputElement>) { selectFiles(Array.from(event.target.files ?? [])); }
  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setIsDragging(false);
    selectFiles(Array.from(event.dataTransfer.files));
  }
  function removeFile(name: string) { setResult(null); setFiles((current) => current.filter((file) => file.name !== name)); }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setResult(null);
    if (!errorLog.trim()) { setError("Add the error log or traceback before submitting."); return; }
    if (localError) { setError(localError); return; }
    const formData = new FormData();
    formData.append("error_log", errorLog);
    files.forEach((file) => formData.append("source_files", file));
    setIsSubmitting(true);
    try {
      const response = await fetch(`${import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000"}/api/investigations`, { method: "POST", body: formData });
      const body = (await response.json()) as IntakeResult & ErrorResponse;
      if (!response.ok) throw new Error(body.message ?? "The intake request could not be accepted.");
      setResult(body);
    } catch (submissionError) {
      setError(submissionError instanceof Error ? submissionError.message : "The intake request could not be accepted.");
    } finally { setIsSubmitting(false); }
  }

  return (
    <section className="page-shell">
      <header>
        <p className="page-eyebrow">Evidence workspace</p>
        <h1 className="page-title">New Investigation</h1>
        <p className="page-description">Start with the evidence. ProofPatch extracts observable signals from your error log and source files before any AI hypothesis is considered.</p>
      </header>

      <form className="mt-8 space-y-5" onSubmit={submit}>
        <section className="panel p-5 sm:p-7">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div><h2 className="panel-heading">Error log or traceback</h2><p className="panel-copy mt-1">Paste the failure exactly as observed. This becomes the starting point for deterministic evidence extraction.</p></div>
            <span className="status-pill px-2.5 py-1">Required · 64 KiB max</span>
          </div>
          <label className="mt-5 block" htmlFor="error-log"><span className="sr-only">Error log or traceback</span><textarea className="text-input min-h-56 w-full resize-y px-4 py-3 font-mono text-sm leading-6" id="error-log" maxLength={64 * 1024} onChange={(event) => { setErrorLog(event.target.value); setError(null); }} placeholder="Paste the observed error or traceback…" value={errorLog} /></label>
          <p className="field-help mt-2">Keep stack frames, exception messages and timestamps intact when available.</p>
        </section>

        <section className="panel p-5 sm:p-7">
          <div className="flex flex-wrap items-start justify-between gap-4"><div><h2 className="panel-heading">Relevant source files</h2><p className="panel-copy mt-1">Add the small set of text files needed to connect traceback references to source evidence.</p></div><span className="status-pill px-2.5 py-1">{files.length}/{MAX_FILES} files</span></div>
          <label className={`dropzone mt-5 block cursor-pointer p-6 text-center sm:p-9 ${isDragging ? "dropzone-active" : ""}`} htmlFor="source-files" onDragEnter={(event) => { event.preventDefault(); setIsDragging(true); }} onDragOver={(event) => event.preventDefault()} onDragLeave={() => setIsDragging(false)} onDrop={onDrop}>
            <span className="dropzone-icon mx-auto">↑</span>
            <span className="mt-3 block text-sm font-bold" style={{ color: "var(--text-primary)" }}>Drop source files here or browse</span>
            <span className="field-help mt-1 block">{ACCEPTED_EXTENSIONS.join(", ")} · 1 MiB each · 5 MiB total</span>
            <input accept={ACCEPT_ATTRIBUTE} className="sr-only" id="source-files" multiple onChange={onFilesChanged} type="file" />
          </label>
          {files.length > 0 && <div className="mt-5 space-y-2"><div className="flex items-center justify-between"><p className="field-label">Selected artifacts</p><span className="field-help">{formatBytes(totalSize)} total</span></div><ul className="space-y-2">{files.map((file) => <li className="file-row flex items-center gap-3 px-3.5 py-3" key={`${file.name}-${file.size}`}><span className="grid size-8 shrink-0 place-items-center rounded-lg" style={{ background: "var(--teal-soft)", color: "var(--teal)" }}>⌁</span><span className="min-w-0 flex-1"><span className="file-name block truncate">{file.name}</span><span className="file-meta block">{formatBytes(file.size)}</span></span><button className="file-remove shrink-0" onClick={() => removeFile(file.name)} type="button">Remove</button></li>)}</ul></div>}
          {localError && <p className="alert-error mt-4 px-4 py-3" role="alert">{localError}</p>}
        </section>

        <div className="flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-center"><p className="field-help max-w-xl">Uploaded text is stored privately and never executed from this interface. Start only when the log and relevant source files are ready.</p><button className="primary-button w-full px-5 py-3 sm:w-auto" disabled={isSubmitting} type="submit">{isSubmitting ? "Starting investigation…" : "Start Investigation"}</button></div>
        {error && <p className="alert-error px-4 py-3" role="alert">{error}</p>}
      </form>

      {result && <section className="success-panel panel mt-8 p-5 sm:p-7" aria-live="polite"><p className="page-eyebrow">Intake received</p><h2 className="mt-2 text-xl font-bold" style={{ color: "var(--text-primary)" }}>Observed evidence is ready to review.</h2><p className="panel-copy mt-2">Files are stored privately. These records are extracted observations, not AI conclusions or verified fixes.</p><Link className="secondary-button mt-4 px-4 py-2.5" to={`/investigations/${result.intake_id}`}>Open investigation →</Link><div className="mt-7 grid gap-5 lg:grid-cols-2"><div><h3 className="panel-heading">Uploaded source material</h3><div className="mt-3 space-y-2">{result.files.map((file) => <div className="file-row px-3.5 py-3" key={file.name}><div className="flex justify-between gap-3"><span className="file-name truncate">{file.name}</span><span className="file-meta">{formatBytes(file.size_bytes)}</span></div><pre className="code-panel mt-3 max-h-48 overflow-auto whitespace-pre-wrap p-3 text-xs leading-5">{file.preview}{file.truncated ? "\n… preview truncated" : ""}</pre></div>)}</div></div><div><h3 className="panel-heading">Observed evidence</h3>{result.evidence.length === 0 ? <p className="panel-copy mt-3">No structured traceback, exception, timestamp or severity markers were found.</p> : <div className="mt-3 space-y-2">{result.evidence.map((item) => <article className="file-row p-3.5" key={item.id}><div className="flex flex-wrap items-center justify-between gap-2"><span className="status-pill px-2 py-1" style={{ color: "var(--teal)" }}>{evidenceLabel(item.type)}</span>{item.file_reference && <span className="file-meta font-mono">{item.file_reference}{item.start_line ? `:${item.start_line}` : ""}</span>}</div><pre className="code-panel mt-3 max-h-48 overflow-auto whitespace-pre-wrap p-3 text-xs leading-5">{item.content}</pre>{item.occurrence_count > 1 && <p className="field-help mt-2">Observed {item.occurrence_count} times.</p>}</article>)}</div>}</div></div></section>}
    </section>
  );
}
