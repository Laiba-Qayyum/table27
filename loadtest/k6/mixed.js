// Bottleneck probe: steady browsing traffic plus a trickle of logins.
// Compare browse latency (tag name=availability) with and without the login stream.
import http from "k6/http";
import { check } from "k6";
import { BASE, VENUES, login, signupUsers } from "./common.js";

const BROWSE_RPS = Number(__ENV.BROWSE_RPS || 150);
const LOGIN_RPS = Number(__ENV.LOGIN_RPS || 10);

const scenarios = {
  browse: {
    executor: "constant-arrival-rate", exec: "browse",
    rate: BROWSE_RPS, timeUnit: "1s", duration: "60s", preAllocatedVUs: 100, maxVUs: 400,
  },
};
if (LOGIN_RPS > 0) {
  scenarios.logins = {
    executor: "constant-arrival-rate", exec: "logins",
    rate: LOGIN_RPS, timeUnit: "1s", duration: "60s", preAllocatedVUs: 20, maxVUs: 200,
  };
}

export const options = {
  setupTimeout: "180s",
  scenarios,
  thresholds: {
    "http_req_duration{name:availability}": ["p(95)<1000"],
    "http_req_failed": ["rate<0.01"],
  },
  summaryTrendStats: ["avg", "med", "p(90)", "p(95)", "p(99)", "max"],
};

export function setup() {
  return { users: LOGIN_RPS > 0 ? signupUsers(20, "mixed") : [] };
}

export function browse() {
  const venue = VENUES[Math.floor(Math.random() * VENUES.length)];
  const res = http.get(`${BASE}/api/venues/${venue}/availability`, { tags: { name: "availability" } });
  check(res, { "availability 200": (r) => r.status === 200 });
}

export function logins(data) {
  const user = data.users[Math.floor(Math.random() * data.users.length)];
  check(login(user.email), { "login 200": (r) => r.status === 200 });
}
