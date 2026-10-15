import "server-only";

/** Explicit local-only defaults for the one-database development setup. */
export const singleDatabaseMode = process.env.OPEN_CLOSE_SINGLE_DATABASE === "1";
export const developmentOrganizationId =
  process.env.OPEN_CLOSE_DEV_ORGANIZATION_ID ?? "organization-dev";

export const localMode = process.env.OPEN_CLOSE_LOCAL_MODE === "1";
export const localUserId = "local-operator";
export const loopbackHosts = new Set(["localhost", "127.0.0.1", "[::1]"]);

if (localMode && (!singleDatabaseMode || !loopbackHosts.has(
  new URL(process.env.CLIENT_API_BASE ?? "http://127.0.0.1:8000").hostname,
))) {
  throw new Error("Local mode requires OPEN_CLOSE_SINGLE_DATABASE=1 and a loopback CLIENT_API_BASE.");
}
