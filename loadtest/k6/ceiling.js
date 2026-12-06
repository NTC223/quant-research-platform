import { mintAll, tokenFor, TOKEN_THRESHOLDS } from "./lib/auth.js";
import { ENDPOINTS, HEALTH, hit, pick, summaryOut, SUMMARY_TREND_STATS } from "./lib/workload.js";

const MAX_RPS = Number(__ENV.MAX_RPS || 400);
const RATES = (__ENV.RATES || "10,20,40,80,160,320")
  .split(",")
  .map(Number)
  .filter((r) => r > 0 && r <= MAX_RPS);
const STEP = Number(__ENV.STEP_SECONDS || 120);
const MAX_VUS = Number(__ENV.MAX_VUS || 500);
const BASELINE_SECONDS = 60;

const scenarios = {
  baseline_health: {
    executor: "constant-arrival-rate",
    rate: 50,
    timeUnit: "1s",
    duration: `${BASELINE_SECONDS}s`,
    preAllocatedVUs: 20,
    maxVUs: 100,
    exec: "health",
  },
};
const thresholds = Object.assign(
  { "http_req_duration{scenario:baseline_health}": ["max>=0"] },
  TOKEN_THRESHOLDS,
);

RATES.forEach((r, i) => {
  const sc = `rps_${r}`;
  scenarios[sc] = {
    executor: "constant-arrival-rate",
    rate: r,
    timeUnit: "1s",
    duration: `${STEP}s`,
    startTime: `${BASELINE_SECONDS + i * STEP}s`,
    preAllocatedVUs: Math.min(MAX_VUS, Math.max(20, 2 * r)),
    maxVUs: MAX_VUS,
    exec: "work",
  };
  thresholds[`http_req_duration{scenario:${sc},slo:1}`] = [
    "p(99)<500",
    { threshold: "p(99)<5000", abortOnFail: true, delayAbortEval: "30s" },
  ];
  thresholds[`http_req_failed{scenario:${sc},slo:1}`] = [
    "rate<0.01",
    { threshold: "rate<0.05", abortOnFail: true, delayAbortEval: "30s" },
  ];
  thresholds[`iterations{scenario:${sc}}`] = ["count>=0"];
  thresholds[`dropped_iterations{scenario:${sc}}`] = ["count>=0"];
  for (const ep of ENDPOINTS) {
    thresholds[`http_req_duration{scenario:${sc},endpoint:${ep.name}}`] = ["max>=0"];
  }
});

export const options = {
  scenarios,
  thresholds,
  discardResponseBodies: true,
  setupTimeout: "120s",
  summaryTrendStats: SUMMARY_TREND_STATS,
};

export function setup() {
  const tokens = mintAll();
  console.log(`CEILING_T0 ${new Date().toISOString()}`);
  return { tokens };
}

export function health() {
  hit(HEALTH, null);
}

export function work(data) {
  hit(pick(Math.random()), tokenFor(__VU, data));
}

export function handleSummary(data) {
  return summaryOut(data);
}
