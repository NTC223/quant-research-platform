import http from "k6/http";

const ALL_ENDPOINTS = [
  { name: "auth_me", path: "/api/v1/auth/me", weight: 15 },
  { name: "leaderboard", path: "/api/v1/leaderboard", weight: 20 },
  { name: "community_topics", path: "/api/v1/community/topics", weight: 10 },
  { name: "community_posts", path: "/api/v1/community/posts", weight: 15 },
  { name: "alphas", path: "/api/v1/alphas/", weight: 15 },
  { name: "simulations", path: "/api/v1/simulations/", weight: 15 },
  { name: "catalog", path: "/api/v1/alphas/catalog", weight: 10 },
];

const EXCLUDED = (__ENV.EXCLUDE_ENDPOINTS || "").split(",").map((s) => s.trim()).filter(Boolean);
export const ENDPOINTS = ALL_ENDPOINTS.filter((e) => !EXCLUDED.includes(e.name));

export const HEALTH = { name: "health", path: "/api/v1/health" };

const TOTAL = ENDPOINTS.reduce((s, e) => s + e.weight, 0);

export function pick(r) {
  let x = r * TOTAL;
  for (const ep of ENDPOINTS) {
    if (x < ep.weight) return ep;
    x -= ep.weight;
  }
  return ENDPOINTS[ENDPOINTS.length - 1];
}

const OK_ONLY = http.expectedStatuses(200);

export function hit(ep, token, extraTags) {
  const headers = {};
  if (token) headers.Authorization = "Bearer " + token;
  if (__ENV.TARGET_HOST) headers.Host = __ENV.TARGET_HOST;
  return http.get(__ENV.TARGET_URL + ep.path, {
    headers,
    redirects: 0,
    responseCallback: OK_ONLY,
    tags: Object.assign({ endpoint: ep.name, slo: "1" }, extraTags || {}),
  });
}

export const SUMMARY_TREND_STATS = ["p(50)", "p(95)", "p(99)", "max", "count"];

export function summaryOut(data) {
  return { stdout: "\n===K6_SUMMARY_BEGIN===\n" + JSON.stringify(data) + "\n===K6_SUMMARY_END===\n" };
}
