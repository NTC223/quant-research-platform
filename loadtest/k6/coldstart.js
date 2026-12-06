import exec from "k6/execution";
import { mintAll, tokenFor, TOKEN_THRESHOLDS } from "./lib/auth.js";
import { hit, pick, summaryOut, SUMMARY_TREND_STATS } from "./lib/workload.js";

const RPS = Number(__ENV.COLDSTART_RPS || 5);
const DURATION_S = 360;
const BUCKETS = DURATION_S / 10;

const thresholds = Object.assign({}, TOKEN_THRESHOLDS);
for (let i = 0; i < BUCKETS; i++) {
  thresholds[`http_req_duration{bucket:${i}}`] = ["max>=0"];
  thresholds[`http_req_failed{bucket:${i}}`] = ["rate>=0"];
}

export const options = {
  scenarios: {
    coldstart: {
      executor: "constant-arrival-rate",
      rate: RPS,
      timeUnit: "1s",
      duration: `${DURATION_S}s`,
      preAllocatedVUs: RPS * 4,
      maxVUs: 200,
    },
  },
  thresholds,
  discardResponseBodies: true,
  setupTimeout: "120s",
  summaryTrendStats: SUMMARY_TREND_STATS,
};

export function setup() {
  const tokens = mintAll();
  console.log(`COLDSTART_T0 ${new Date().toISOString()}`);
  return { tokens };
}

export default function (data) {
  const elapsed = (Date.now() - exec.scenario.startTime) / 1000;
  const bucket = Math.min(BUCKETS - 1, Math.floor(elapsed / 10));
  const res = hit(pick(Math.random()), tokenFor(__VU, data), { bucket: String(bucket) });
  if (res.status !== 200) {
    console.log(`COLDSTART_ERR ${new Date().toISOString()} ${res.status}`);
  }
}

export function handleSummary(data) {
  return summaryOut(data);
}
