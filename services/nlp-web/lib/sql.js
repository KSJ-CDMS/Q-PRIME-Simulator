/**
 * The one table the dashboard queries: the Q-PRIME continuum view, which
 * unions the edge store and the cloud tier. `NEXT_PUBLIC_SQL_TABLE_NAME` can
 * still override it, but nothing has to be configured for the stack to work.
 */
export const SQL_TABLE =
    process.env.NEXT_PUBLIC_SQL_TABLE_NAME || "qprime.continuum";

/** "Continuum (edge + cloud)" is the default; the others are filters. */
export const DATA_SCOPES = [
    { value: "continuum", label: "Continuum (edge + cloud)", short: "Continuum" },
    { value: "edge", label: "Edge only", short: "Edge" },
    { value: "cloud", label: "Cloud only", short: "Cloud" },
];

export const DEFAULT_SCOPE = "continuum";
