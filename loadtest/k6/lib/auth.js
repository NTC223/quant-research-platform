import http from "k6/http";
import { sleep } from "k6";
import { Counter } from "k6/metrics";

export const tokenErrors = new Counter("token_errors");

const TOKEN_URL =
  __ENV.TOKEN_URL ||
  "http://alpha-auth-keycloak.auth.svc.cluster.local/realms/data-platform/protocol/openid-connect/token";
const USERS = parseInt(__ENV.USERS || "50", 10);
const MARGIN_MS = 30000;

let cache = null;

function pad3(n) {
  return String(n).padStart(3, "0");
}

export function userFor(vu) {
  return `loadtest-${pad3(((vu - 1) % USERS) + 1)}`;
}

function grant(form) {
  const res = http.post(
    TOKEN_URL,
    Object.assign({ client_id: __ENV.CLIENT_ID, client_secret: __ENV.CLIENT_SECRET }, form),
    { tags: { endpoint: "token" }, responseType: "text" },
  );
  if (res.status !== 200) {
    throw new Error(`token ${res.status}: ${String(res.body).slice(0, 200)}`);
  }
  const j = res.json();
  const now = Date.now();
  return {
    access: j.access_token,
    refresh: j.refresh_token,
    expAt: now + j.expires_in * 1000,
    refreshExpAt: now + (j.refresh_expires_in || 0) * 1000,
  };
}

function passwordGrant(username) {
  return grant({ grant_type: "password", username, password: __ENV.LOADTEST_PASSWORD, scope: "openid" });
}

export function mintAll() {
  const out = [];
  for (let i = 1; i <= USERS; i++) {
    try {
      out.push(passwordGrant(userFor(i)));
      sleep(0.5);
    } catch (e) {
      console.log(`TOKEN_FAIL ${userFor(i)} ${e}`);
      out.push(null);
    }
  }
  return out;
}

export function tokenFor(vu, data) {
  const now = Date.now();
  if (cache === null && data && data.tokens) {
    cache = data.tokens[(vu - 1) % USERS];
  }
  if (cache && cache.expAt - now > MARGIN_MS) {
    return cache.access;
  }
  if (cache && cache.refresh && cache.refreshExpAt - now > MARGIN_MS) {
    try {
      cache = grant({ grant_type: "refresh_token", refresh_token: cache.refresh });
      return cache.access;
    } catch (e) {
      cache = null;
    }
  }
  try {
    cache = passwordGrant(userFor(vu));
  } catch (e) {
    tokenErrors.add(1);
    throw e;
  }
  return cache.access;
}

export const TOKEN_THRESHOLDS = {
  "http_reqs{endpoint:token}": ["count>=0"],
  "http_req_failed{endpoint:token}": ["rate>=0"],
  token_errors: ["count>=0"],
};
