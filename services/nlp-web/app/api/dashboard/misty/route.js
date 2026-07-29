// app/api/dashboard/misty/route.js
// Q-PRIME: served from the edge-cloud continuum, not from AWS Athena.
import { queryContinuum } from "@/lib/continuum";

export async function POST(request) {
    return queryContinuum(request);
}
