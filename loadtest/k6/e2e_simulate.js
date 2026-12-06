import http from "k6/http";
import { sleep } from "k6";
import exec from "k6/execution";
import { Counter } from "k6/metrics";
import { mintAll, tokenFor, TOKEN_THRESHOLDS } from "./lib/auth.js";
import { summaryOut, SUMMARY_TREND_STATS } from "./lib/workload.js";

const LEVELS = (__ENV.E2E_LEVELS || "1,3,6,10").split(",").map((s) => parseInt(s.trim(), 10));
const STAGE_S = parseInt(__ENV.E2E_STAGE_SECONDS || "1800", 10);
const USERS = parseInt(__ENV.USERS || "50", 10);

LEVELS.forEach((n, i) => {
  if (!Number.isInteger(n) || n < 1 || (i > 0 && n <= LEVELS[i - 1])) {
    throw new Error(`E2E_LEVELS phải là các số nguyên dương tăng ngặt (đang: ${__ENV.E2E_LEVELS})`);
  }
});
if (LEVELS[LEVELS.length - 1] > USERS) {
  throw new Error(`mức cao nhất ${LEVELS[LEVELS.length - 1]} > USERS=${USERS}: hai VU sẽ dùng chung một user`);
}
if (!Number.isInteger(STAGE_S) || STAGE_S < 60) {
  throw new Error(`E2E_STAGE_SECONDS phải >= 60 (đang: ${__ENV.E2E_STAGE_SECONDS})`);
}

const POLL_CAP_S = 15 * 60;

const TERMINAL = ["completed", "failed", "cancelled"];

const START_DATE = "2020-01-01";
const END_DATE = "2024-12-31";
const SETTINGS = {
  delay: 1,
  decay: 0,
  truncation: 0.08,
  neutralization: "market",
  pasteurize: "on",
  nan_handling: "off",
  book_size: 20000000,
  test_period_years: 0,
  universe: "TOP3000",
};

export const e2eTimeouts = new Counter("e2e_timeouts");
export const e2eErrors = new Counter("e2e_errors");
const MAX_POLL_ERRORS = 3;

const ENDPOINTS = ["create_alpha", "create_sim", "status", "result", "leaderboard"];

const thresholds = Object.assign({ e2e_timeouts: ["count>=0"], e2e_errors: ["count>=0"] }, TOKEN_THRESHOLDS);
for (const ep of ENDPOINTS) {
  thresholds[`http_req_duration{endpoint:${ep}}`] = ["max>=0"];
  thresholds[`http_req_failed{endpoint:${ep}}`] = ["rate>=0"];
}

const stages = [];
LEVELS.forEach((n, i) => {
  if (i === 0) {
    stages.push({ duration: `${STAGE_S}s`, target: n });
  } else {
    stages.push({ duration: "1s", target: n });
    stages.push({ duration: `${STAGE_S - 1}s`, target: n });
  }
});

const scenarios = {
  e2e: {
    executor: "ramping-vus",
    exec: "e2e",
    startVUs: LEVELS[0],
    stages,
    gracefulRampDown: "16m",
    gracefulStop: "16m",
  },
};

export const options = {
  scenarios,
  thresholds,
  setupTimeout: "120s",
  summaryTrendStats: SUMMARY_TREND_STATS,
};

const JSON_HEADERS = { "Content-Type": "application/json" };

function req(method, path, token, endpoint, okStatuses, body) {
  const params = {
    headers: Object.assign({ Authorization: "Bearer " + token }, body === undefined ? {} : JSON_HEADERS),
    redirects: 0,
    responseCallback: http.expectedStatuses(...okStatuses),
    tags: { endpoint },
  };
  const url = __ENV.TARGET_URL + path;
  return method === "GET" ? http.get(url, params) : http.post(url, JSON.stringify(body), params);
}

export function setup() {
  return { tokens: mintAll() };
}

export function e2e(data) {
  if (exec.scenario.iterationInTest === 0) {
    LEVELS.forEach((n, i) => {
      console.log(`E2E_STAGE ${n} ${new Date(exec.scenario.startTime + i * STAGE_S * 1000).toISOString()}`);
    });
  }
  try {
    loop(data);
  } catch (e) {
    e2eErrors.add(1);
    console.log(`E2E_ERR exception ${e}`);
    sleep(30);
  }
}

function loop(data) {
  const vu = __VU;
  const d = 2 + exec.vu.iterationInInstance;
  const expr = `rank(-ts_delta(close, ${d}))`;

  const a = req("POST", "/api/v1/alphas/", tokenFor(vu, data), "create_alpha", [200, 201], {
    name: `e2e-${d}`,
    raw_code: expr,
    settings: SETTINGS,
  });
  if (a.status !== 201 && a.status !== 200) {
    console.log(`E2E_ERR create_alpha ${a.status} ${String(a.body).slice(0, 200)}`);
    sleep(30);
    return;
  }
  if (a.status === 200) console.log(`E2E_DEDUPE vu=${vu} d=${d}`);
  const alphaId = a.json("id");

  const s = req("POST", "/api/v1/simulations/", tokenFor(vu, data), "create_sim", [201], {
    alpha_id: alphaId,
    start_date: START_DATE,
    end_date: END_DATE,
    settings: SETTINGS,
  });
  if (s.status !== 201) {
    console.log(`E2E_ERR create_sim ${s.status} ${String(s.body).slice(0, 200)}`);
    sleep(30);
    return;
  }
  const simId = s.json("id");

  const t0 = Date.now();
  let st = null;
  let pollErrors = 0;
  while ((Date.now() - t0) / 1000 < POLL_CAP_S) {
    sleep(5);
    let r;
    try {
      r = req("GET", `/api/v1/simulations/${simId}/status`, tokenFor(vu, data), "status", [200]);
    } catch (e) {
      e2eErrors.add(1);
      console.log(`E2E_ERR token sim=${simId} ${e}`);
      r = null;
    }
    if (r !== null && r.status !== 200) {
      e2eErrors.add(1);
      console.log(`E2E_ERR status ${r.status} sim=${simId}`);
    }
    if (r === null || r.status !== 200) {
      pollErrors += 1;
      if (pollErrors >= MAX_POLL_ERRORS) {
        st = "error";
        break;
      }
      continue;
    }
    pollErrors = 0;
    const cur = r.json("status") || r.json("db_status");
    if (TERMINAL.includes(cur)) {
      st = cur;
      break;
    }
  }

  if (st === "error") {
    console.log(`E2E_ERR poll_abandoned sim=${simId}`);
  } else if (st === null) {
    e2eTimeouts.add(1);
    console.log(`E2E_TIMEOUT sim=${simId} ${new Date().toISOString()}`);
  } else if (st === "completed") {
    req("GET", `/api/v1/simulations/${simId}/result`, tokenFor(vu, data), "result", [200]);
  } else {
    console.log(`E2E_SIM_${st.toUpperCase()} sim=${simId}`);
  }

  req("GET", "/api/v1/leaderboard", tokenFor(vu, data), "leaderboard", [200]);

  sleep(30);
}

export function handleSummary(data) {
  return summaryOut(data);
}
