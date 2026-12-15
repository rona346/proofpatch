"""Deterministic log and source evidence extraction with bounded display output."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import PurePath

MAX_EVIDENCE_ITEMS = 80
MAX_LOG_CONTENT_CHARACTERS = 1_000
MAX_SNIPPET_LINES = 7
MAX_SNIPPET_CHARACTERS = 3_000
MAX_STACK_FRAMES = 30
MAX_TIMESTAMPS = 10

PYTHON_FRAME_PATTERN = re.compile(
    r'^\s*File ["\'](?P<path>.+?)["\'], line (?P<line>\d+)(?:, in (?P<function>.+))?\s*$'
)
JAVASCRIPT_FRAME_PATTERN = re.compile(
    r"^\s*at .*?\(?(?P<path>[^()]+?):(?P<line>\d+):(?P<column>\d+)\)?\s*$"
)
FIREFOX_FRAME_PATTERN = re.compile(
    r"^\s*(?:[^@\s]+@)?(?P<path>.+?):(?P<line>\d+):(?P<column>\d+)\s*$"
)
EXCEPTION_PATTERN = re.compile(
    r"(?P<name>(?:[A-Za-z_]\w*\.)*(?:[A-Za-z_]\w*(?:Error|Exception|Fault|Warning)|Error|Exception))"
    r"(?::\s*(?P<message>.*))?\s*$"
)
TIMESTAMP_PATTERN = re.compile(
    r"(?P<timestamp>\b\d{4}-\d{2}-\d{2}(?:[ T])\d{2}:\d{2}:\d{2}"
    r"(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b)"
)
SEVERITY_PATTERN = re.compile(r"\b(?P<severity>CRITICAL|FATAL|ERROR|WARN(?:ING)?)\b", re.IGNORECASE)
ASSIGNMENT_SECRET_PATTERN = re.compile(
    r"(?i)(\b[\w-]*(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|passwd|secret)"
    r"[\w-]*[\"']?\s*[:=]\s*)"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;)}]+)"
)
BEARER_SECRET_PATTERN = re.compile(r"(?i)(\bAuthorization\s*:\s*Bearer\s+)[^\s]+")
OPENAI_KEY_PATTERN = re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b")


@dataclass(frozen=True)
class SourceArtifact:
    """Text source paired with its opaque private-artifact identifier."""

    id: str
    name: str
    text: str


@dataclass(frozen=True)
class EvidenceRecord:
    """A bounded fact directly extracted from a submitted log or source file."""

    id: str
    type: str
    source_artifact_id: str | None
    file_reference: str | None
    start_line: int | None
    end_line: int | None
    content: str
    extraction_method: str
    occurrence_count: int = 1


def redact_for_display(text: str) -> str:
    """Redact common credential forms before any submitted text reaches a response."""

    redacted = ASSIGNMENT_SECRET_PATTERN.sub(r"\1[REDACTED]", text)
    redacted = BEARER_SECRET_PATTERN.sub(r"\1[REDACTED]", redacted)
    return OPENAI_KEY_PATTERN.sub("[REDACTED]", redacted)


def _bounded_text(text: str, limit: int) -> str:
    safe_text = redact_for_display(text)
    if len(safe_text) <= limit:
        return safe_text
    return f"{safe_text[:limit]}…"


def _display_filename(path: str) -> str:
    """Return a basename only; logs never cause filesystem access."""

    normalized = path.replace("\\", "/")
    name = normalized.rsplit("/", maxsplit=1)[-1]
    return PurePath(name).name or "unknown"


class _EvidenceCollector:
    def __init__(self) -> None:
        self.records: list[EvidenceRecord] = []

    def add(
        self,
        evidence_type: str,
        content: str,
        extraction_method: str,
        *,
        source_artifact_id: str | None = None,
        file_reference: str | None = None,
        start_line: int | None = None,
        end_line: int | None = None,
        occurrence_count: int = 1,
    ) -> None:
        if len(self.records) >= MAX_EVIDENCE_ITEMS:
            return
        bounded_content = _bounded_text(content, MAX_LOG_CONTENT_CHARACTERS)
        fingerprint = "|".join(
            [
                evidence_type,
                source_artifact_id or "",
                file_reference or "",
                str(start_line or ""),
                str(end_line or ""),
                bounded_content,
                extraction_method,
                str(occurrence_count),
                str(len(self.records)),
            ]
        )
        self.records.append(
            EvidenceRecord(
                id=f"ev_{hashlib.sha256(fingerprint.encode('utf-8')).hexdigest()[:20]}",
                type=evidence_type,
                source_artifact_id=source_artifact_id,
                file_reference=file_reference,
                start_line=start_line,
                end_line=end_line,
                content=bounded_content,
                extraction_method=extraction_method,
                occurrence_count=occurrence_count,
            )
        )


def _parse_stack_frame(line: str) -> tuple[str, int, str] | None:
    for pattern, method in (
        (PYTHON_FRAME_PATTERN, "python_traceback_frame"),
        (JAVASCRIPT_FRAME_PATTERN, "javascript_stack_frame"),
        (FIREFOX_FRAME_PATTERN, "javascript_stack_frame"),
    ):
        match = pattern.match(line)
        if match:
            return match.group("path"), int(match.group("line")), method
    return None


def _source_snippet(source: SourceArtifact, line_number: int) -> tuple[int, int, str] | None:
    lines = source.text.splitlines()
    if not 1 <= line_number <= len(lines):
        return None
    radius = (MAX_SNIPPET_LINES - 1) // 2
    start = max(1, line_number - radius)
    end = min(len(lines), start + MAX_SNIPPET_LINES - 1)
    start = max(1, end - MAX_SNIPPET_LINES + 1)
    content = "\n".join(f"{index:>4} | {lines[index - 1]}" for index in range(start, end + 1))
    return start, end, _bounded_text(content, MAX_SNIPPET_CHARACTERS)


def extract_evidence(error_log: str, artifacts: list[SourceArtifact]) -> list[EvidenceRecord]:
    """Extract explicit log markers and source context without interpreting a cause."""

    collector = _EvidenceCollector()
    sources_by_name = {artifact.name.casefold(): artifact for artifact in artifacts}
    log_lines = error_log.splitlines()

    exceptions: list[tuple[int, str, str]] = []
    frames: list[tuple[int, str, int, str, str]] = []
    timestamps: list[tuple[int, str]] = []
    severities: list[tuple[int, str]] = []

    for log_line_number, raw_line in enumerate(log_lines, start=1):
        exception_match = EXCEPTION_PATTERN.search(raw_line)
        if exception_match:
            name = exception_match.group("name")
            message = exception_match.group("message") or ""
            exceptions.append((log_line_number, name, message))

        frame = _parse_stack_frame(raw_line)
        if frame and len(frames) < MAX_STACK_FRAMES:
            path, line_number, method = frame
            frames.append((log_line_number, path, line_number, method, raw_line))

        if len(timestamps) < MAX_TIMESTAMPS:
            timestamp_match = TIMESTAMP_PATTERN.search(raw_line)
            if timestamp_match:
                timestamps.append((log_line_number, timestamp_match.group("timestamp")))

        severity_match = SEVERITY_PATTERN.search(raw_line)
        if severity_match:
            severities.append((log_line_number, severity_match.group("severity").upper()))

    exception_counts = Counter((name, message) for _, name, message in exceptions)
    recorded_exceptions: set[tuple[str, str]] = set()
    for log_line_number, name, message in exceptions:
        key = (name, message)
        if key in recorded_exceptions:
            continue
        recorded_exceptions.add(key)
        content = f"{name}: {message}" if message else name
        occurrences = exception_counts[key]
        collector.add(
            "exception",
            content,
            "exception_line_pattern",
            start_line=log_line_number,
            end_line=log_line_number,
            occurrence_count=occurrences,
        )
        if occurrences > 1:
            collector.add(
                "repeated_error_pattern",
                f"{content} occurred {occurrences} times in the submitted log.",
                "exception_frequency_count",
                start_line=log_line_number,
                end_line=log_line_number,
                occurrence_count=occurrences,
            )

    for log_line_number, timestamp in timestamps:
        collector.add(
            "timestamp",
            timestamp,
            "timestamp_pattern",
            start_line=log_line_number,
            end_line=log_line_number,
        )

    for log_line_number, severity in severities[:MAX_TIMESTAMPS]:
        collector.add(
            "severity",
            severity,
            "severity_keyword",
            start_line=log_line_number,
            end_line=log_line_number,
        )
    if exceptions and not severities:
        collector.add("severity", "ERROR", "exception_classification")

    referenced_snippets: set[tuple[str, int]] = set()
    for log_line_number, raw_path, line_number, method, raw_line in frames:
        filename = _display_filename(raw_path)
        collector.add(
            "stack_frame",
            raw_line,
            method,
            file_reference=filename,
            start_line=line_number,
            end_line=line_number,
        )
        source = sources_by_name.get(filename.casefold())
        if source is None:
            collector.add(
                "missing_source_reference",
                f"No uploaded source file matches {filename}.",
                "uploaded_artifact_filename_match",
                file_reference=filename,
                start_line=line_number,
                end_line=line_number,
            )
            continue
        snippet_key = (source.id, line_number)
        if snippet_key in referenced_snippets:
            continue
        referenced_snippets.add(snippet_key)
        snippet = _source_snippet(source, line_number)
        if snippet is None:
            collector.add(
                "invalid_line_reference",
                f"Referenced line {line_number} is outside uploaded file {filename}.",
                "source_line_bounds_check",
                source_artifact_id=source.id,
                file_reference=filename,
                start_line=line_number,
                end_line=line_number,
            )
            continue
        start, end, content = snippet
        collector.add(
            "source_snippet",
            content,
            "referenced_line_context",
            source_artifact_id=source.id,
            file_reference=filename,
            start_line=start,
            end_line=end,
        )

    return collector.records
