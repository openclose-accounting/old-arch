import "server-only";

/** Explicit local-only defaults for the one-database development setup. */
export const singleDatabaseMode = process.env.OPEN_CLOSE_SINGLE_DATABASE === "1";
export const developmentOrganizationId =
  process.env.OPEN_CLOSE_DEV_ORGANIZATION_ID ?? "organization-dev";

