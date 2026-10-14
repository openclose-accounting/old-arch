import assert from "node:assert/strict";
import { test } from "node:test";

import { fileProcessingState } from "../lib/file-processing-state.ts";

test("uploaded files are queued until a worker starts them", () => {
  assert.equal(fileProcessingState({ prepped: false, processing_status: "uploaded" }), "queued");
  assert.equal(fileProcessingState({ prepped: false }), "queued");
});

test("active client or server work is processing", () => {
  assert.equal(fileProcessingState({ prepped: false, processing_status: "processing" }), "processing");
  assert.equal(fileProcessingState({ prepped: false }, true), "processing");
});

test("failed and canceled files do not look like processing", () => {
  assert.equal(fileProcessingState({ prepped: false, processing_status: "failed" }), "failed");
  assert.equal(fileProcessingState({ prepped: false, processing_status: "failed_retryable" }), "failed");
  assert.equal(fileProcessingState({ prepped: false, processing_status: "canceled" }), "canceled");
});

test("imported files are ready", () => {
  assert.equal(fileProcessingState({ prepped: true, processing_status: "imported" }), "ready");
});
