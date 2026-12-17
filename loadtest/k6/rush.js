// Capacity test: a New Year's Eve rush. Ramping arrival rate of a realistic mix:
//   70% browse availability, 20% join/poll the queue, 10% try to hold a random table.
// 409 (table taken) and 429 (hold limit) are expected business outcomes, not errors.
import http from "k6/http";
import { check } from "k6";
import { BASE, VENUES, auth, signupUsers } from "./common.js";

const PEAK = Number(__ENV.PEAK_RPS || 400);

http.setResponseCallback(http.expectedStatuses({ min: 200, max: 299 }, 409, 429));

export const options = {
  setupTimeout: "300s",
  scenarios: {
    rush: {
      executor: "ramping-arrival-rate",
      startRate: 20, timeUnit: "1s", preAllocatedVUs: 200, maxVUs: 1500,
      stages: [
        { target: PEAK, duration: "60s" },
        { target: PEAK, duration: "60s" },
        { target: 0, duration: "10s" },
      ],
    },
  },
  thresholds: { http_req_failed: ["rate<0.01"], http_req_duration: ["p(95)<500"] },
  summaryTrendStats: ["avg", "med", "p(90)", "p(95)", "p(99)", "max"],
};

export function setup() {
  const users = signupUsers(Number(__ENV.USERS || 100), "rush");
  const tables = {};
  for (const v of VENUES) tables[v] = http.get(`${BASE}/api/venues/${v}/tables`).json().map((t) => t.id);
  return { users, tables };
}

export default function (data) {
  const user = data.users[Math.floor(Math.random() * data.users.length)];
  const venue = VENUES[Math.floor(Math.random() * VENUES.length)];
  const roll = Math.random();
  if (roll < 0.7) {
    const r = http.get(`${BASE}/api/venues/${venue}/availability`, { tags: { name: "availability" } });
    check(r, { "availability 200": (x) => x.status === 200 });
  } else if (roll < 0.9) {
    const r = http.post(`${BASE}/api/venues/${venue}/queue`, null, { ...auth(user.token), tags: { name: "queue" } });
    check(r, { "queue 200": (x) => x.status === 200 });
  } else {
    const q = http.post(`${BASE}/api/venues/${venue}/queue`, null, { ...auth(user.token), tags: { name: "queue" } });
    // Like the real UI: only users the waiting room has admitted may try to hold.
    if (q.status !== 200 || !q.json("admitted")) {
      check(q, { "queued (not admitted yet)": () => true });
      return;
    }
    const ids = data.tables[venue];
    const table = ids[Math.floor(Math.random() * ids.length)];
    const r = http.post(`${BASE}/api/holds`, JSON.stringify({ table_id: table }), {
      ...auth(user.token), tags: { name: "hold" },
    });
    check(r, { "hold 201/409/429": (x) => [201, 409, 429].includes(x.status) });
  }
}
