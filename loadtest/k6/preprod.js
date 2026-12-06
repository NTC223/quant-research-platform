import { mintAll, tokenFor } from "./lib/auth.js";
import exec from "k6/execution";
import { ENDPOINTS, pick, hit, SUMMARY_TREND_STATS } from "./lib/workload.js";

export const options = {
  scenarios: {
    preprod: {
      executor: "constant-arrival-rate",
      rate: 10,
      timeUnit: "1s",
      duration: "2m",
      preAllocatedVUs: 10,
      maxVUs: 50,
      exec: "work",
    },
  },
  thresholds: {
    http_req_duration: ["p(95)<1000"],
    http_req_failed: ["rate<0.01"],
    token_errors: ["count==0"],
  },
  discardResponseBodies: true,
  setupTimeout: "120s",
  summaryTrendStats: SUMMARY_TREND_STATS,
};

export function setup() {
  const users = parseInt(__ENV.USERS || "", 10);
  if (!(users >= 1 && users <= 3)) {
    exec.test.abort("USERS thiếu hoặc > 3 -- từ chối mint để bảo vệ Keycloak prod");
  }
  if (ENDPOINTS.length === 0) {
    exec.test.abort("ENDPOINTS rỗng sau EXCLUDE_ENDPOINTS -- không có gì để đo");
  }
  const tokens = mintAll();
  if (tokens.length === 0 || tokens.some((t) => !t || !t.access)) {
    exec.test.abort("mint token lỗi -- dừng ngay, không để iteration tự password grant");
  }
  return { tokens };
}

export function work(data) {
  hit(pick(Math.random()), tokenFor(__VU, data));
}
