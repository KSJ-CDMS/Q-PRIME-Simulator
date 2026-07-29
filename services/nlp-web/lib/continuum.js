/**
 * Query the Q-PRIME edge-cloud continuum.
 *
 * The dashboard used to talk to AWS Athena directly, which meant it could
 * only ever see the cloud tier (and needed credentials to see anything at
 * all). It now sends the same Presto SQL to the Q-PRIME core's
 * `GET /api/all_streams`, which spans both storage tiers behind one
 * `continuum` view and reports how many rows came from each.
 *
 * No AWS configuration is required anywhere.
 */

const CORE_URL = (
    process.env.QPRIME_CORE_URL || "http://qprime-core:5005"
).replace(/\/$/, "");

// Edge-only / cloud-only are optional filters; anything else is the continuum.
const SCOPE_TO_IS_CLOUD = {
    edge: "false",
    cloud: "true",
    continuum: "continuum",
};

/** Athena returned struct/array columns as text - keep parsing them that way. */
function reviveCell(value) {
    if (typeof value !== "string") return value;
    const trimmed = value.trim();
    if (!trimmed.startsWith("{") && !trimmed.startsWith("[")) return value;
    try {
        return JSON.parse(trimmed);
    } catch {
        return value;
    }
}

function reviveRow(row) {
    if (!row || typeof row !== "object") return row;
    const out = {};
    for (const [key, value] of Object.entries(row)) {
        out[key] = reviveCell(value);
    }
    return out;
}

/**
 * Run one SQL statement against the continuum.
 * Returns a Response in the shape the dashboard hooks expect.
 */
export async function queryContinuum(request) {
    try {
        const body = await request.json();
        const { query, scope, databaseLayer } = body || {};

        if (!query || !String(query).trim()) {
            return Response.json({ error: "Query is empty" }, { status: 400 });
        }

        const isCloud =
            SCOPE_TO_IS_CLOUD[String(scope || databaseLayer || "continuum")] ||
            "continuum";

        const url = new URL(`${CORE_URL}/api/all_streams`);
        url.searchParams.set("query", query);
        url.searchParams.set("isCloud", isCloud);
        url.searchParams.set("query_timestamp", String(Date.now()));

        const response = await fetch(url, { cache: "no-store" });
        const payload = await response.json();

        if (!response.ok || payload.error) {
            return Response.json(
                { error: payload.error || `Q-PRIME core error ${response.status}` },
                { status: response.status === 200 ? 500 : response.status }
            );
        }

        const data = (payload.results || []).map(reviveRow);
        return Response.json({
            success: true,
            data,
            count: data.length,
            edgeCount: payload.edge_count ?? 0,
            cloudCount: payload.cloud_count ?? 0,
            scope: payload.scope || "continuum",
        });
    } catch (error) {
        console.error("Continuum query error:", error);
        return Response.json({ error: error.message }, { status: 500 });
    }
}
