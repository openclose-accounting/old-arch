"use client";

import Image from "next/image";
import {
  Check,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Download,
  FileText,
  Loader2,
  RotateCcw,
  X,
} from "lucide-react";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useTransition,
  type CSSProperties,
} from "react";

import {
  exportDocumentAction,
  loadDocumentEvidenceCropAction,
  loadDocumentPageAction,
  reviewDocumentRowAction,
} from "@/app/case/[id]/actions";
import type {
  DocumentReviewFieldEvidence,
  DocumentReviewFieldReview,
  DocumentReviewResponse,
  DocumentReviewRow,
} from "@/lib/types";
import { cn } from "@/lib/utils";
import { ParamLink } from "@/components/workspace/param-link";

function fieldKey(
  field: Pick<DocumentReviewFieldReview, "document_id" | "row_id" | "field_name">,
): string {
  return `${field.document_id}:${field.row_id}:${field.field_name}`;
}

function displayValue(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function isOpenField(field: DocumentReviewFieldReview): boolean {
  return !["accepted", "rejected", "excluded"].includes(field.status);
}

function confidenceLabel(confidence: string | null): string {
  return confidence || "Not provided";
}

function sourceProofLabel(field: DocumentReviewFieldReview): string {
  if (!field.evidence.length) return "No source proof";
  return `${field.evidence.length} source proof${field.evidence.length === 1 ? "" : "s"}`;
}

function overlayStyle(
  locator: DocumentReviewFieldEvidence["locator"],
  pageWidth: number,
  pageHeight: number,
): CSSProperties | null {
  const bbox = locator?.bbox;
  const width = locator?.page_width ?? pageWidth;
  const height = locator?.page_height ?? pageHeight;
  if (!bbox || !width || !height || width <= 0 || height <= 0) return null;
  if (!bbox.every(Number.isFinite) || bbox[2] <= bbox[0] || bbox[3] <= bbox[1]) return null;

  const left = Math.max(0, Math.min(100, (bbox[0] / width) * 100));
  const top = Math.max(0, Math.min(100, (bbox[1] / height) * 100));
  const right = Math.max(0, Math.min(100, (bbox[2] / width) * 100));
  const bottom = Math.max(0, Math.min(100, (bbox[3] / height) * 100));
  if (right <= left || bottom <= top) return null;
  return {
    left: `${left}%`,
    top: `${top}%`,
    width: `${right - left}%`,
    height: `${bottom - top}%`,
  };
}

function evidencePage(field: DocumentReviewFieldReview): number {
  return (
    field.evidence.find((item) => typeof item.locator?.page === "number")?.locator?.page ?? 1
  );
}

function rowForField(
  rows: DocumentReviewRow[],
  field: DocumentReviewFieldReview,
): DocumentReviewRow | null {
  return rows.find((row) => row.row_id === field.row_id) ?? null;
}

function fieldStatusLabel(field: DocumentReviewFieldReview): string {
  if (field.status === "needs_review") return "Needs review";
  if (field.status === "deferred") return "Deferred";
  if (field.status === "rejected") return "Rejected";
  if (field.status === "accepted") return "Accepted";
  return "Unreviewed";
}

function fieldStatusClass(field: DocumentReviewFieldReview): string {
  if (field.status === "needs_review" || field.status === "unreviewed") {
    return "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200";
  }
  if (field.status === "rejected") {
    return "border-destructive/30 bg-destructive/5 text-destructive";
  }
  return "border-border bg-muted/30 text-muted-foreground";
}

export function DocumentReviewView({
  caseId,
  documentId,
  review,
  initialPageImage,
  continueHref,
}: {
  caseId: string;
  documentId: string;
  review: DocumentReviewResponse;
  initialPageImage: string | null;
  continueHref: string;
}) {
  const [fields, setFields] = useState(review.field_reviews);
  const [rows, setRows] = useState(review.rows);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [pageImage, setPageImage] = useState(initialPageImage);
  const [cropImage, setCropImage] = useState<string | null>(null);
  const [correctedValue, setCorrectedValue] = useState("");
  const [reason, setReason] = useState("Reviewed against source evidence");
  const [fitWidth, setFitWidth] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exportStatus, setExportStatus] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const previousDocumentId = useRef<string | null>(null);

  const openFields = useMemo(() => fields.filter(isOpenField), [fields]);
  const selectedField =
    (selectedKey ? fields.find((field) => fieldKey(field) === selectedKey) : undefined) ??
    openFields[0] ??
    null;
  const selectedEvidence = selectedField?.evidence ?? [];
  const selectedPage = selectedField ? evidencePage(selectedField) : 1;
  const pageDetails = review.pages.find((item) => item.page === page);
  const pageEvidence = selectedEvidence.filter((item) => item.locator?.page === page);
  const unresolvedCount = openFields.length;
  const reviewedCount = Math.max(0, fields.length - unresolvedCount);
  const selectedRow = selectedField ? rowForField(rows, selectedField) : null;
  const provider = String(review.document.metadata.engine ?? "Document processor");
  const documentStatus = review.document.status;
  const hasNextField = selectedField
    ? openFields.some((field) => fieldKey(field) !== fieldKey(selectedField))
    : false;

  useEffect(() => {
    const documentChanged = previousDocumentId.current !== documentId;
    setFields(review.field_reviews);
    setRows(review.rows);
    if (documentChanged) {
      setSelectedKey(null);
      setPage(1);
      setPageImage(initialPageImage);
      setCropImage(null);
      setCorrectedValue("");
      setError(null);
      setExportStatus(null);
    }
    previousDocumentId.current = documentId;
  }, [documentId, initialPageImage, review]);

  useEffect(() => {
    if (!selectedField) {
      setCorrectedValue("");
      setCropImage(null);
      return;
    }
    setCorrectedValue(displayValue(selectedField.current_value));
    setCropImage(null);
    const nextPage = evidencePage(selectedField);
    if (nextPage !== page) {
      setPage(nextPage);
      startTransition(async () => {
        const result = await loadDocumentPageAction(caseId, documentId, nextPage);
        if (result.ok) setPageImage(result.data);
        else setError(result.error);
      });
    }
    // Selection is the trigger; the field's server response is already
    // captured in the stable key and should not cause another page request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedKey]);

  useEffect(() => {
    const evidenceId = selectedEvidence[0]?.evidence_id;
    if (!evidenceId) return;
    startTransition(async () => {
      const result = await loadDocumentEvidenceCropAction(caseId, documentId, evidenceId);
      if (result.ok) setCropImage(result.data);
      else setError(result.error);
    });
    // The selected key deliberately controls the crop request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedKey]);

  function selectField(field: DocumentReviewFieldReview) {
    setSelectedKey(fieldKey(field));
    setError(null);
  }

  function selectPage(nextPage: number) {
    setPage(nextPage);
    setError(null);
    startTransition(async () => {
      const result = await loadDocumentPageAction(caseId, documentId, nextPage);
      if (result.ok) setPageImage(result.data);
      else setError(result.error);
    });
  }

  function applyReview(action: "accept" | "reject" | "correct" | "defer") {
    if (!selectedField) return;
    if (action === "correct" && !correctedValue.trim()) {
      setError("Enter a corrected value before saving.");
      return;
    }
    const row = selectedRow;
    if (!row) {
      setError("The selected field is not attached to a source row.");
      return;
    }
    const evidenceId = selectedEvidence[0]?.evidence_id;
    const version = row.payload.review_version ?? 0;
    const idempotencyKey = `${fieldKey(selectedField)}:${version}:${action}:${correctedValue}`;
    setError(null);
    startTransition(async () => {
      const result = await reviewDocumentRowAction(caseId, documentId, {
        row_id: selectedField.row_id,
        action,
        reason: reason.trim() || "Reviewed against source evidence",
        expected_version: version,
        idempotency_key: idempotencyKey,
        field_name: selectedField.field_name,
        ...(action === "correct" ? { corrected_value: correctedValue.trim() } : {}),
        ...(evidenceId ? { evidence_id: evidenceId } : {}),
      });
      if (!result.ok) {
        setError(result.error);
        return;
      }
      const responseField = result.data.row.payload.field_reviews?.[selectedField.field_name];
      const nextStatus =
        responseField?.status ??
        (action === "correct" || action === "accept"
          ? "accepted"
          : action === "reject"
            ? "rejected"
            : "needs_review");
      setFields((current) =>
        current.map((field) => {
          if (fieldKey(field) !== fieldKey(selectedField)) return field;
          return {
            ...field,
            current_value:
              result.data.row.payload.fields?.[selectedField.field_name] ?? field.current_value,
            status: nextStatus,
            review_history: [...field.review_history, result.data.event],
          };
        }),
      );
      setRows((current) =>
        current.map((item) => (item.row_id === result.data.row.row_id ? result.data.row : item)),
      );
      const next = openFields.find((field) => fieldKey(field) !== fieldKey(selectedField));
      setSelectedKey(next ? fieldKey(next) : null);
    });
  }

  function exportCsv() {
    setError(null);
    setExportStatus(null);
    startTransition(async () => {
      const result = await exportDocumentAction(caseId, documentId);
      if (!result.ok) {
        setError(result.error);
        return;
      }
      const blob = new Blob([result.data.csv], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = result.data.filename;
      anchor.click();
      URL.revokeObjectURL(url);
      setExportStatus(`Exported ${result.data.row_count} rows.`);
    });
  }

  if (!selectedField && documentStatus !== "failed_retryable") {
    return (
      <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-4 p-6 text-center">
        <Check className="size-8 rounded-full bg-primary/10 p-1.5 text-primary" />
        <div>
          <p className="text-sm font-medium">Document review complete</p>
          <p className="mt-1 text-xs text-muted-foreground">
            All extracted fields have an explicit review outcome.
          </p>
        </div>
        <div className="flex flex-wrap justify-center gap-2 text-[11px] text-muted-foreground">
          <span className="rounded-full border border-border px-2 py-1">
            {review.rows.length} extracted {review.rows.length === 1 ? "row" : "rows"}
          </span>
          <span className="rounded-full border border-border px-2 py-1">
            Original evidence retained
          </span>
        </div>
        <div className="flex flex-wrap justify-center gap-2">
          <button
            type="button"
            onClick={exportCsv}
            disabled={pending}
            className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-2 text-xs font-medium hover:border-ring disabled:opacity-50"
          >
            <Download className="size-3.5" />
            {pending ? "Preparing CSV…" : "Export CSV"}
          </button>
          <ParamLink
            href={continueHref}
            className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90"
          >
            Continue to reconciliation workspace <ArrowRight className="size-3.5" />
          </ParamLink>
        </div>
        {exportStatus && (
          <p className="text-xs text-primary" role="status" aria-live="polite">
            {exportStatus}
          </p>
        )}
        {error && (
          <p className="max-w-md text-xs text-destructive" role="alert">
            {error}
          </p>
        )}
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-3 py-2">
        <div className="min-w-0">
          <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
            Step 3 of 3 · Review exceptions
          </p>
          <p className="truncate text-sm font-medium">{review.document.filename}</p>
          <p className="text-xs text-muted-foreground" role="status" aria-live="polite">
            {provider} · {review.pages.length} pages · {unresolvedCount} need attention · {reviewedCount} resolved
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span
            className={cn(
              "rounded-full border px-2 py-1",
              documentStatus === "failed_retryable"
                ? "border-destructive/30 bg-destructive/5 text-destructive"
                : "border-border bg-muted/30 text-muted-foreground",
            )}
          >
            {documentStatus === "failed_retryable"
              ? "Processing failed"
              : unresolvedCount
                ? "Review required"
                : "Ready"}
          </span>
          {selectedField && (
            <span className="text-muted-foreground">
              Field {openFields.findIndex((field) => fieldKey(field) === fieldKey(selectedField)) + 1} of {openFields.length}
            </span>
          )}
        </div>
      </div>

      {error && (
        <p className="border-b border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive" role="alert">
          {error}
        </p>
      )}

      <div className="grid min-h-0 flex-1 grid-cols-[minmax(180px,220px)_minmax(0,1fr)_minmax(280px,360px)] overflow-hidden max-lg:grid-cols-1">
        <aside
          className="min-h-0 overflow-auto border-r border-border max-lg:max-h-44 max-lg:border-b max-lg:border-r-0"
          aria-label="Fields needing review"
        >
          <div className="sticky top-0 z-10 border-b border-border bg-background px-3 py-2">
            <p className="text-xs font-medium">Needs attention</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">
              Select a field to see its source proof.
            </p>
          </div>
          <div className="divide-y divide-border">
            {openFields.map((field) => (
              <button
                key={fieldKey(field)}
                type="button"
                onClick={() => selectField(field)}
                className={cn(
                  "w-full px-3 py-2.5 text-left transition-colors",
                  selectedField && fieldKey(field) === fieldKey(selectedField)
                    ? "bg-primary/10"
                    : "hover:bg-muted/60",
                )}
              >
                <span className="flex items-center justify-between gap-2">
                  <span className="truncate text-xs font-medium">
                    {field.field_name.replaceAll("_", " ")}
                  </span>
                  <span
                    className={cn(
                      "shrink-0 rounded border px-1.5 py-0.5 text-[10px]",
                      fieldStatusClass(field),
                    )}
                  >
                    {fieldStatusLabel(field)}
                  </span>
                </span>
                <span className="mt-1 block truncate text-[11px] text-muted-foreground">
                  {displayValue(field.current_value) || "No extracted value"}
                </span>
                <span className="mt-1 block text-[10px] text-muted-foreground">
                  Row {field.row_id} · {sourceProofLabel(field)}
                </span>
              </button>
            ))}
          </div>
        </aside>

        <section className="min-h-0 min-w-0 overflow-auto bg-muted/20 p-3" aria-label="Source document viewer">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="text-muted-foreground">
              {selectedField
                ? `Source proof for ${selectedField.field_name.replaceAll("_", " ")}`
                : "Select an unresolved field"}
              {selectedEvidence.length
                ? ` · ${selectedEvidence.length} evidence item${selectedEvidence.length === 1 ? "" : "s"}`
                : " · no evidence"}
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setFitWidth((current) => !current)}
                className="rounded-md border border-border px-2 py-1 text-[11px] hover:border-ring"
              >
                {fitWidth ? "Fit page" : "Fit width"}
              </button>
              <button
                type="button"
                onClick={() => page > 1 && selectPage(page - 1)}
                disabled={page <= 1 || pending}
                className="rounded border border-border p-1 disabled:opacity-40"
                aria-label="Previous page"
              >
                <ChevronLeft className="size-3.5" />
              </button>
              <span className="min-w-16 text-center text-[11px] text-muted-foreground">
                Page {page} of {review.pages.length}
              </span>
              <button
                type="button"
                onClick={() => page < review.pages.length && selectPage(page + 1)}
                disabled={page >= review.pages.length || pending}
                className="rounded border border-border p-1 disabled:opacity-40"
                aria-label="Next page"
              >
                <ChevronRight className="size-3.5" />
              </button>
              {selectedField && selectedPage !== page && (
                <button
                  type="button"
                  onClick={() => selectPage(selectedPage)}
                  disabled={pending}
                  className="rounded-md border border-border px-2 py-1 text-[11px] hover:border-ring disabled:opacity-50"
                >
                  Field page {selectedPage}
                </button>
              )}
            </div>
          </div>
          {pageImage && pageDetails ? (
            <div
              className={cn(
                "relative mx-auto",
                fitWidth ? "w-full max-w-4xl" : "w-fit max-w-full",
              )}
            >
              <Image
                src={pageImage}
                alt={`Page ${page}`}
                width={pageDetails.width}
                height={pageDetails.height}
                unoptimized
                className={cn(
                  "h-auto shadow-sm",
                  fitWidth
                    ? "w-full"
                    : "max-h-[calc(100dvh-230px)] w-auto max-w-full",
                )}
              />
              {pageEvidence.map((item) => {
                const style = overlayStyle(item.locator, pageDetails.width, pageDetails.height);
                if (!style) return null;
                return (
                  <span
                    key={item.evidence_id}
                    title={item.raw_text ?? item.evidence_id}
                    className="pointer-events-none absolute border-2 border-primary bg-primary/15"
                    style={style}
                  />
                );
              })}
            </div>
          ) : (
            <div className="flex min-h-64 items-center justify-center gap-2 text-sm text-muted-foreground">
              {pending ? <Loader2 className="size-4 animate-spin" /> : "Preview unavailable"}
            </div>
          )}
        </section>

        <aside
          className="flex min-h-0 min-w-0 flex-col overflow-hidden border-l border-border bg-background max-lg:border-l-0 max-lg:border-t"
          aria-label="Selected field review"
          aria-busy={pending}
        >
          {selectedField ? (
            <>
              <div className="min-h-0 flex-1 overflow-auto p-3 pb-5">
                <div className="space-y-4">
                  <div className="flex items-start justify-between gap-2 border-b border-border pb-3">
                    <div>
                      <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
                        Field review
                      </p>
                      <h2 className="mt-1 text-sm font-medium">
                        Row {selectedField.row_id} · {selectedField.field_name.replaceAll("_", " ")}
                      </h2>
                    </div>
                    <span
                      className={cn(
                        "rounded border px-1.5 py-0.5 text-[10px]",
                        fieldStatusClass(selectedField),
                      )}
                    >
                      {fieldStatusLabel(selectedField)}
                    </span>
                  </div>

                  <div className="space-y-1.5">
                    <label htmlFor="document-corrected-value" className="text-xs font-medium">
                      Extracted value
                    </label>
                    <input
                      id="document-corrected-value"
                      value={correctedValue}
                      onChange={(event) => setCorrectedValue(event.target.value)}
                      className="w-full rounded-md border border-border bg-background px-2.5 py-2 text-sm"
                      aria-describedby="document-raw-value"
                    />
                    <p id="document-raw-value" className="text-[11px] text-muted-foreground">
                      Raw source: {selectedField.raw_text || "not provided"}
                    </p>
                  </div>

                  <div className="rounded-md border border-border bg-muted/20 p-2.5">
                    <div className="flex items-center justify-between gap-2 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
                      <span>Source crop</span>
                      <span>Confidence: {confidenceLabel(selectedField.confidence)}</span>
                    </div>
                    {cropImage ? (
                      <Image
                        src={cropImage}
                        alt={`Source crop for ${selectedField.field_name}`}
                        width={640}
                        height={240}
                        unoptimized
                        className="mt-2 max-h-40 w-full object-contain"
                      />
                    ) : (
                      <div className="mt-2 flex h-20 items-center justify-center text-xs text-muted-foreground">
                        {pending ? <Loader2 className="size-4" /> : "Crop unavailable"}
                      </div>
                    )}
                    <p className="mt-2 text-[11px] text-muted-foreground">
                      {selectedEvidence[0]?.raw_text || "No raw evidence text provided."}
                    </p>
                  </div>

                  {(selectedField.validation_issues.length > 0 || selectedEvidence.length === 0) && (
                    <div className="rounded-md border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
                      <div className="flex items-center gap-1.5 font-medium">
                        <CircleAlert className="size-3.5" /> Review issue
                      </div>
                      <p className="mt-1">
                        {selectedField.validation_issues.join(" · ") ||
                          "Evidence is missing. Verify this value manually before accepting it."}
                      </p>
                      {selectedField.validation_issues.includes("invalid_date") && (
                        <p className="mt-2 border-t border-amber-300/60 pt-2 text-[11px] dark:border-amber-800/60">
                          Enter a complete date only when the source document proves it. The original
                          source text remains unchanged.
                        </p>
                      )}
                    </div>
                  )}

                  <div className="space-y-1.5">
                    <label htmlFor="document-review-reason" className="text-xs font-medium">
                      Review note <span className="font-normal text-muted-foreground">(optional)</span>
                    </label>
                    <textarea
                      id="document-review-reason"
                      value={reason}
                      onChange={(event) => setReason(event.target.value)}
                      className="min-h-16 w-full resize-y rounded-md border border-border bg-background px-2.5 py-2 text-xs"
                    />
                  </div>

                  {selectedField.review_history.length > 0 && (
                    <details className="rounded-md border border-border px-2.5 py-2">
                      <summary className="cursor-pointer text-xs font-medium">
                        Review history ({selectedField.review_history.length})
                      </summary>
                      <div className="mt-2 space-y-2 text-[11px] text-muted-foreground">
                        {selectedField.review_history.map((event) => (
                          <p key={event.event_id}>
                            <span className="font-medium text-foreground">{event.action}</span> · {event.reason}
                          </p>
                        ))}
                      </div>
                    </details>
                  )}

                  <p className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                    <FileText className="size-3.5" /> Original source remains unchanged; corrections are recorded as review events.
                  </p>
                </div>
              </div>

              <div className="shrink-0 border-t border-border bg-background p-3">
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    disabled={pending}
                    onClick={() => applyReview("defer")}
                    className="rounded-md border border-border px-2 py-2 text-xs hover:border-ring disabled:opacity-50"
                  >
                    {hasNextField ? "Defer & next" : "Defer"}
                  </button>
                  <button
                    type="button"
                    disabled={pending}
                    onClick={() => applyReview("reject")}
                    className="inline-flex items-center justify-center gap-1 rounded-md border border-destructive/30 px-2 py-2 text-xs text-destructive hover:bg-destructive/5 disabled:opacity-50"
                  >
                    <X className="size-3.5" /> {hasNextField ? "Reject & next" : "Reject"}
                  </button>
                  <button
                    type="button"
                    disabled={pending}
                    onClick={() => applyReview("accept")}
                    className="inline-flex items-center justify-center gap-1 rounded-md border border-border px-2 py-2 text-xs hover:border-ring disabled:opacity-50"
                  >
                    <Check className="size-3.5" /> {hasNextField ? "Accept & next" : "Accept"}
                  </button>
                  <button
                    type="button"
                    disabled={pending}
                    onClick={() => applyReview("correct")}
                    className="rounded-md bg-primary px-2 py-2 text-xs text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                  >
                    {hasNextField ? "Save & next" : "Save correction"}
                  </button>
                </div>
                <p className="mt-2 text-[10px] text-muted-foreground" role="status" aria-live="polite">
                  {pending ? "Saving review decision…" : "Your decision is recorded without changing the original file."}
                </p>
              </div>
            </>
          ) : (
            <div className="flex h-full min-h-48 flex-col items-center justify-center gap-2 p-6 text-center text-sm text-muted-foreground">
              <RotateCcw className="size-5" />
              <p>No fields need attention.</p>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
