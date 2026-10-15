import assert from "node:assert/strict";
import { test } from "node:test";

let version = 0;
async function config({ mode, single = "1", base = "http://127.0.0.1:8021" }) {
  if (mode === undefined) delete process.env.OPEN_CLOSE_LOCAL_MODE;
  else process.env.OPEN_CLOSE_LOCAL_MODE = mode;
  process.env.OPEN_CLOSE_SINGLE_DATABASE = single;
  process.env.CLIENT_API_BASE = base;
  return import(`../lib/local-development.ts?case=${version++}`);
}

test("hosted authentication is the default", async () => {
  assert.equal((await config({ mode: undefined })).localMode, false);
});

test("explicit local mode accepts loopback only", async () => {
  for (const base of ["http://localhost:8021", "http://127.0.0.1:8021", "http://[::1]:8021"]) {
    const settings = await config({ mode: "1", base });
    assert.equal(settings.localMode, true);
    assert.equal(settings.localUserId, "local-operator");
  }
});

test("local mode rejects remote backend or multi-tenant routing", async () => {
  await assert.rejects(config({ mode: "1", base: "https://remote.example" }), /loopback/);
  await assert.rejects(config({ mode: "1", single: "0" }), /SINGLE_DATABASE/);
});
