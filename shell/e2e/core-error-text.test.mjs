// Run-error sentences must not send the user to check the wrong thing (P-365).
//
// Measured 2026-10-29 against the configured provider: a real chat completion answered
// HTTP 503 with {"error":{"message":"ServiceUnavailableError: ... The request queue is
// full."}}. Core sends the run reason "model_provider_http_error (HTTP 503)" -- and the
// shell threw the status away (raw.split(" ")[0]) and told the user to "check API Key,
// model name and quota", i.e. it sent them to inspect a key that was working.
//
// This runs the real module with Node type stripping (no build step) so the sentence is
// checked as behaviour, not as source text.
import assert from "node:assert/strict";

import { describeRunError } from "../src/lib/coreErrorText.ts";

const busy = /忙|稍后|排队|过载/;
const keyCheck = /API Key|密钥|权限/;

const cases = [
  { reason: "model_provider_http_error (HTTP 503)", want: busy, why: "queue full is busy, not a key problem" },
  { reason: "model_provider_http_error (HTTP 502)", want: busy, why: "an upstream outage is busy too" },
  { reason: "model_provider_http_error (HTTP 500)", want: busy, why: "5xx is the provider failing" },
  { reason: "model_provider_http_error (HTTP 429)", want: busy, why: "rate limiting is busy, and the user was told limits exist" },
  { reason: "model_provider_http_error (HTTP 401)", want: keyCheck, why: "401 really is the key" },
  { reason: "model_provider_http_error (HTTP 403)", want: keyCheck, why: "403 really is permission" },
];

for (const c of cases) {
  const text = describeRunError(c.reason);
  assert.match(text, c.want, `${c.reason} -> ${text} (${c.why})`);
}

// The status x sentence pairing must not leak the other way: a busy status must NOT tell
// the user to check a key that is fine, and an auth status must not just say "try later".
for (const status of [500, 502, 503, 429]) {
  const text = describeRunError(`model_provider_http_error (HTTP ${status})`);
  assert.doesNotMatch(text, keyCheck, `HTTP ${status} must not blame the key: ${text}`);
}
for (const status of [401, 403]) {
  const text = describeRunError(`model_provider_http_error (HTTP ${status})`);
  assert.doesNotMatch(text, busy, `HTTP ${status} must not be explained away as busy: ${text}`);
}

// Everything outside that pair keeps its old sentence.
assert.match(describeRunError("model_provider_timeout"), /超时/);
assert.match(describeRunError("model_provider_http_error (HTTP 400)"), /API Key/);
assert.equal(describeRunError(null), "这次回应没有完成。可以再发一次，或改用离线模型。");
assert.equal(describeRunError("something_new"), "这次回应没有完成。可以再发一次，或改用离线模型。");

console.log("CORE_ERROR_TEXT_OK");