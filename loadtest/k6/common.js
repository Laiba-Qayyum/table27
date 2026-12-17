import http from "k6/http";
import { check } from "k6";

export const BASE = __ENV.BASE_URL || "http://nginx:8080";
export const PASSWORD = "loadtest-password-1";
export const VENUES = ["marina-skyline", "desert-bloom", "palm-lagoon", "creek-lantern"];
const JSON_HEADERS = { "Content-Type": "application/json" };

export function signupUsers(n, tag) {
  const users = [];
  for (let i = 0; i < n; i++) {
    const email = `k6-${tag}-${Date.now()}-${i}@example.com`;
    const res = http.post(`${BASE}/api/auth/signup`, JSON.stringify({ email, password: PASSWORD }), {
      headers: JSON_HEADERS,
    });
    check(res, { "signup 201": (r) => r.status === 201 });
    if (res.status === 201) users.push({ email, token: res.json("access_token") });
  }
  return users;
}

export function login(email) {
  return http.post(`${BASE}/api/auth/login`, JSON.stringify({ email, password: PASSWORD }), {
    headers: JSON_HEADERS,
    tags: { name: "login" },
  });
}

export function auth(token) {
  return { headers: { ...JSON_HEADERS, Authorization: `Bearer ${token}` } };
}
