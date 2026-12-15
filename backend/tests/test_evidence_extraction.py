from app.evidence.extractor import MAX_EVIDENCE_ITEMS, SourceArtifact, extract_evidence


def source(name: str, text: str, identifier: str = "artifact-1") -> SourceArtifact:
    return SourceArtifact(id=identifier, name=name, text=text)


def test_extracts_python_exception_traceback_snippet_timestamp_and_severity() -> None:
    error_log = """2026-12-15 09:10:11 ERROR request failed
Traceback (most recent call last):
  File "service.py", line 4, in load_user
    return users[user_id]
KeyError: 'user-42'
"""
    source_file = source(
        "service.py",
        "OPENROUTER_API_KEY = 'do-not-display'\nusers = {}\ndef load_user(user_id):\n"
        "    return users[user_id]\n",
    )

    evidence = extract_evidence(error_log, [source_file])

    exception = next(item for item in evidence if item.type == "exception")
    frame = next(item for item in evidence if item.type == "stack_frame")
    snippet = next(item for item in evidence if item.type == "source_snippet")
    assert exception.content == "KeyError: 'user-42'"
    assert frame.file_reference == "service.py"
    assert frame.start_line == 4
    assert snippet.source_artifact_id == "artifact-1"
    assert snippet.start_line == 1
    assert snippet.end_line == 4
    assert "[REDACTED]" in snippet.content
    assert "do-not-display" not in snippet.content
    assert any(item.type == "timestamp" and "2026-12-15" in item.content for item in evidence)
    assert any(item.type == "severity" and item.content == "ERROR" for item in evidence)


def test_extracts_javascript_stack_trace_with_windows_path() -> None:
    error_log = """2026-12-15T09:10:11Z FATAL TypeError: Cannot read properties of undefined
    at renderCard (C:\\workspace\\client.ts:3:12)
"""
    evidence = extract_evidence(
        error_log,
        [source("client.ts", "export function renderCard() {\n  return value.title;\n}\n")],
    )

    exception = next(item for item in evidence if item.type == "exception")
    frame = next(item for item in evidence if item.type == "stack_frame")
    snippet = next(item for item in evidence if item.type == "source_snippet")
    assert exception.content.startswith("TypeError:")
    assert frame.file_reference == "client.ts"
    assert frame.start_line == 3
    assert snippet.start_line == 1
    assert snippet.end_line == 3


def test_records_repeated_exceptions_without_claiming_a_cause() -> None:
    evidence = extract_evidence("ValueError: invalid input\nValueError: invalid input", [])

    exception = next(item for item in evidence if item.type == "exception")
    repeated = next(item for item in evidence if item.type == "repeated_error_pattern")
    assert exception.occurrence_count == 2
    assert repeated.occurrence_count == 2
    assert "occurred 2 times" in repeated.content
    assert not any("cause" in item.content.lower() for item in evidence)


def test_handles_malformed_logs_missing_files_and_invalid_lines_safely() -> None:
    error_log = """not a conventional traceback
  File "service.py", line 99, in missing
  File "not-uploaded.py", line 2, in absent
"""
    evidence = extract_evidence(error_log, [source("service.py", "one\ntwo")])

    invalid_line = next(item for item in evidence if item.type == "invalid_line_reference")
    missing = next(item for item in evidence if item.type == "missing_source_reference")
    assert invalid_line.file_reference == "service.py"
    assert invalid_line.start_line == 99
    assert missing.file_reference == "not-uploaded.py"
    assert extract_evidence("partial log without structured markers", []) == []


def test_bounds_evidence_records() -> None:
    error_log = "\n".join(
        f'  File "missing-{index}.py", line 1, in generated' for index in range(100)
    )

    evidence = extract_evidence(error_log, [])

    assert len(evidence) <= MAX_EVIDENCE_ITEMS
