import { check } from "k6";
import { mintAll, tokenFor } from "./lib/auth.js";
import { ENDPOINTS, HEALTH, hit, summaryOut, SUMMARY_TREND_STATS } from "./lib/workload.js";

export const options = {
  vus: 1,
  iterations: 1,
  setupTimeout: "120s",
  summaryTrendStats: SUMMARY_TREND_STATS,
  thresholds: { checks: ["rate==1"] },
};

export function setup() {
  return { tokens: mintAll() };
}

export default function (data) {
  const h = hit(HEALTH, null);
  check(h, { "health 200": (r) => r.status === 200 });
  const missing = (data.tokens || []).filter((t) => !t).length;
  if (missing) console.log(`SMOKE_AUTH_FAIL token ${missing}/${data.tokens.length} user không lấy được token`);
  check(null, { "all USERS tokens minted": () => missing === 0 });

  let token;
  try {
    token = tokenFor(__VU, data);
  } catch (e) {
    console.log(`SMOKE_AUTH_FAIL token ${String(e).slice(0, 200)}`);
    check(null, { "token minted": () => false });
    return;
  }
  for (const ep of ENDPOINTS) {
    const r = hit(ep, token);
    const ok = check(r, { [`${ep.name} 200`]: (x) => x.status === 200 });
    if (ep.name === "auth_me") {
      console.log(ok ? "SMOKE_ISS_OK" : `SMOKE_AUTH_FAIL ${r.status} ${String(r.body).slice(0, 200)}`);
    } else if (!ok) {
      console.log(`SMOKE_FAIL ${ep.name} ${r.status} ${String(r.body).slice(0, 200)}`);
    }
  }
}

export function handleSummary(data) {
  return summaryOut(data);
}
