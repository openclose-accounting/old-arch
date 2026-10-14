export type FileProcessingState = "queued" | "processing" | "failed" | "canceled" | "ready";

type FileProcessingFields = {
  prepped: boolean;
  processing_status?: string;
};

/** Map durable file state and local work to one consistent UI status. */
export function fileProcessingState(
  file: FileProcessingFields,
  activelyExtracting = false,
): FileProcessingState {
  if (file.processing_status === "canceled") return "canceled";
  if (file.processing_status === "failed" || file.processing_status === "failed_retryable") {
    return "failed";
  }
  if (file.prepped || file.processing_status === "imported") return "ready";
  if (activelyExtracting || file.processing_status === "processing") return "processing";
  return "queued";
}
