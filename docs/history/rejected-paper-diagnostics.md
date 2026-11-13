# Opt-in rejected paper responses

Individual-paper diagnostics can preserve a failed Gemini HTTP response for local
investigation. Capture is **disabled by default**, has no environment-variable
switch, and is enabled only for an explicit analysis invocation. It does not
authorize a model request, change the prompt, spend an allowance by itself,
retry a failure, or relax any evidence/approval rule. Existing v2/v3/v4/v5 request
identities and historic records are unchanged. The separately opt-in
[v6 source-span contract](source-span-evidence.md) also supports capture of rejected
ID selections; capture itself does not select or repair evidence.

## Location and privacy

On Windows the fixed default is:

```text
%LOCALAPPDATA%\ResearchGapDiscovery\diagnostics\rejected-paper-responses
```

For the current workstation this resolves to
`C:\Users\vivek\AppData\Local\ResearchGapDiscovery\diagnostics\rejected-paper-responses`.
It is outside the OneDrive repository. No directory is created just by importing
the module, viewing a preview, or starting an analysis with capture disabled.
The non-Windows fallback is `~/.local/state/research-gap-discovery/rejected-paper-responses`.

Windows directories receive a protected current-user-only DACL; POSIX directories
use mode 0700 and files 0600. Permission failures refuse storage. Repository paths,
known OneDrive/cloud-folder paths, UNC network paths, symlinks and Windows reparse
points are refused. Cleanup/load reject linked or integrity-invalid files.
The browser API does not expose this folder or its artifacts.

Files are **not encrypted**. They can contain generated research interpretations,
source quotations, provider metadata and any other response body contents. Base64
is an exact binary encoding, not encryption. Administrators, malware running as
your account, backup software, or a sync product separately configured to watch
LocalAppData may still access them. Path checks cannot detect every backup/sync
product. Do not upload artifacts, add them to Git, or casually paste them into chat.

## Enable for one separately authorized execution

After a new exact-scope model request has been separately approved, add
`--capture-rejected-response` to that invocation of `research.pilot_cli analyze`:

```powershell
$python = "$env:LOCALAPPDATA/venvs/research-gap-discovery/Scripts/python.exe"
$env:PYTHONPATH = 'src'
& $python -m research.pilot_cli analyze `
  --pilot-id pilot-d5a6472d7ce14dd28f66a8659dda08af `
  --analysis-contract individual-paper-v5 `
  --analysis-paper-id paper-1c0a8ff08a2e17299bf5b581de4571e6 `
  --approval PATH-TO-NEW-APPROVAL.json --ledger PATH-TO-NEW-ALLOWANCE.json `
  --env-file .env --capture-rejected-response --execute
```

This is a future command template, **not authorization to run it**. The last
Perazzo allowance is spent and cannot be reused. The capture execution identifier
is the supplied, validated approval ID; each artifact also identifies its paper
and exact request hash. A later command without the flag does not capture.
The flag is available only on `analyze`, not discovery, PDF retrieval or synthesis.

Python integrations can explicitly pass
`CaptureExecution(execution_id)` from `analysis.rejected_capture` as the
`diagnostic_capture=` argument to **one** `PaperAnalyzer.analyze(...)` call.
The analyzer clears that binding on exit; it never persists consent to a later run.

## What is stored

The transport supplies original HTTP **body bytes** on a failed parse/validation,
before trusted caching. Each exclusive `failure-<uuid>.json` artifact contains:

- Original body encoded as Base64, with its SHA-256; whitespace, JSON escaping,
  provider envelope and trailing bytes are preserved exactly. No response is
  re-serialized, truncated, repaired or substituted.
- Paper ID, evidence contract, execution ID, requested model, original PDF hash,
  full source-extraction hash, request-body hash and matching-policy identifier.
- Sanitized validation category and JSON field paths, permitted counts/hashes,
  creation/expiry timestamps, and a manifest integrity hash.
- Explicit `trusted: false` and `researcher_approved: false` markers.

The failed quotation and cited physical page remain in the original response.
HTTP/request headers, the API key, environment variables, source documents and
request bodies are not copied into metadata. Response bodies are conservatively
screened for the configured key (including JSON escapes/split text parts), known
credential patterns and credential-valued fields. Unsafe or undecodable bodies
are refused entirely; redacting them would destroy the exact original.
Unknown metadata fields and arbitrary exception text are not retained.

Capture applies to HTTP response parsing, structured fields, completion and
academic/source validation failures. HTTP access errors/timeouts do not produce
analysis-response artifacts. A failed cached parsed object has no original bytes
available and is **not reconstructed or re-requested**. Successful responses are
not diagnostic failures. Capture never supplies data back to the research engine.

## Bounds, retention and failures

- At most **five** artifacts in the private store, across executions. A sixth is
  skipped (`capacity_reached`); unexpired captures are not silently evicted.
- At most **1,000,000 bytes per entire artifact**, including Base64 and metadata.
  Consequently the maximum raw body is smaller. An oversized body is skipped
  (`size_exceeded`), not truncated or split across files.
- Each artifact expires after **seven days**. Expired captures are deleted before
  capture, private loading, and explicit cleanup. Expired data cannot be returned
  by the inspection loader. Cleanup only removes validated service-owned expired
  artifacts in the fixed private directory, never research files or unknown data.
- An exclusive directory lock serializes writers. If busy, capture is skipped;
  no request is retried. A crash may leave a stale `.capture.lock`; verify no
  diagnostic writer is running before manually removing that lock in this folder.
- Credential, permission, disk and capture-hook failures leave the original
  analysis rejection authoritative. A bounded status/opaque artifact ID may be
  recorded with the failure, never the captured body or a credential-bearing error.

There is no background service. If the application is closed, expired files may
remain physically on disk until the next cleanup. Corrupted/foreign files are
left untouched rather than risking unrelated deletion. Schedule the cleanup
command in Windows Task Scheduler if deletion while the application is idle is
needed; OS shutdown and backups can still delay physical removal. This is an
explicit retention limitation, not a promise of secure erasure or backup deletion.

Offline maintenance (no credentials, API calls or research-database access):

```powershell
& $python -m analysis.rejected_capture location
& $python -m analysis.rejected_capture cleanup
```

For private offline investigation, `RejectedResponseStore().load(artifact_id)`
returns `(manifest, original_body_bytes)` after expiry/integrity checks. Inspect
locally; it does not validate or approve the research, and never promotes an
artifact to a checkpoint, analysis, synthesis or report. The old unpreserved
Perazzo response cannot be recovered by enabling capture now.

## Verification

Synthetic tests in `tests/test_rejected_capture.py` cover exact bytes, disabled and
execution-scoped consent, native pilot/CLI integration, size/count/expiry bounds,
privacy and permissions, credential exclusion, corrupt/path inputs, write failures,
cache separation, no reconstruction, and no retries caused by capture failures.
All provider interactions in these tests are mocked; no real paper is submitted.
