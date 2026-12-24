import assert from "node:assert/strict";
import http from "node:http";
import { dirname, resolve } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";

import { createServer as createViteServer } from "../frontend/node_modules/vite/dist/node/index.js";

const here = dirname(fileURLToPath(import.meta.url));
const frontendDir = resolve(here, "../frontend");
const ADMIN_PATH = "test-admin";
const ADMIN_URL = `/job/${ADMIN_PATH}/`;
const LOGIN_URL = `${ADMIN_URL}login/?next=${ADMIN_URL}`;
const UPSTREAM_LOGIN_URL = `/${ADMIN_PATH}/login/?next=${ADMIN_URL}`;
const CSS_PATH = "/job/static/admin/css/base.css";

const upstreamRequests = [];
const previousBackendTarget = process.env.VITE_BACKEND_TARGET;
let upstream;
let vite;
let baseUrl;

function handleUpstream(request, response) {
  upstreamRequests.push(request.url ?? "");

  if (request.url === "/health") {
    response.writeHead(200, { "content-type": "application/json" });
    response.end(JSON.stringify({ status: "ok", python: "test", db: "ok" }));
    return;
  }

  if (request.url === `/${ADMIN_PATH}/`) {
    response.writeHead(302, { location: LOGIN_URL });
    response.end();
    return;
  }

  if (request.url === UPSTREAM_LOGIN_URL) {
    response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
    response.end(
      `<!doctype html><link rel="stylesheet" href="${CSS_PATH}">` +
        `<form method="post" action="${LOGIN_URL}"></form>`
    );
    return;
  }

  if (request.url === "/static/admin/css/base.css") {
    response.writeHead(200, { "content-type": "text/css; charset=utf-8" });
    response.end("body { color: #000; }");
    return;
  }

  response.writeHead(404, { "content-type": "text/plain; charset=utf-8" });
  response.end(`unexpected upstream request: ${request.url}`);
}

before(async () => {
  upstream = http.createServer(handleUpstream);
  await new Promise((resolveListen, rejectListen) => {
    upstream.once("error", rejectListen);
    upstream.listen(0, "127.0.0.1", resolveListen);
  });
  const upstreamAddress = upstream.address();
  assert.ok(upstreamAddress && typeof upstreamAddress === "object");
  process.env.VITE_BACKEND_TARGET = `http://127.0.0.1:${upstreamAddress.port}`;

  // Load the real frontend/vite.config.ts, including its proxy key and rewrite.
  vite = await createViteServer({
    configFile: resolve(frontendDir, "vite.config.ts"),
    logLevel: "error",
    server: { host: "127.0.0.1", port: 0, strictPort: false },
  });
  await vite.listen();
  const address = vite.httpServer.address();
  assert.ok(address && typeof address === "object");
  baseUrl = `http://127.0.0.1:${address.port}`;
});

after(async () => {
  if (vite) {
    await vite.close();
  }
  if (upstream) {
    await new Promise((resolveClose) => {
      upstream.close(resolveClose);
      upstream.closeAllConnections();
    });
  }
  if (previousBackendTarget === undefined) {
    delete process.env.VITE_BACKEND_TARGET;
  } else {
    process.env.VITE_BACKEND_TARGET = previousBackendTarget;
  }
});

test("the actual Vite proxy forwards /job/* without capturing /jobs", async () => {
  const health = await fetch(`${baseUrl}/job/health`);
  assert.equal(health.status, 200);
  assert.deepEqual(await health.json(), { status: "ok", python: "test", db: "ok" });
  assert.ok(upstreamRequests.includes("/health"));
  assert.ok(!upstreamRequests.some((url) => url.startsWith("/job/")));

  const beforeJobs = upstreamRequests.length;
  const jobs = await fetch(`${baseUrl}/jobs`);
  assert.equal(jobs.status, 200);
  assert.match(jobs.headers.get("content-type") ?? "", /text\/html/);
  assert.match(await jobs.text(), /<div id="root"><\/div>/);
  assert.equal(upstreamRequests.length, beforeJobs);
});

test("admin CSS, redirects, and form actions retain the /job mount through the real Vite proxy", async () => {
  const redirect = await fetch(`${baseUrl}${ADMIN_URL}`, { redirect: "manual" });
  assert.equal(redirect.status, 302);
  assert.equal(redirect.headers.get("location"), LOGIN_URL);
  assert.ok(upstreamRequests.includes(`/${ADMIN_PATH}/`));

  const login = await fetch(`${baseUrl}${LOGIN_URL}`);
  assert.equal(login.status, 200);
  const loginHtml = await login.text();
  assert.ok(loginHtml.includes(`href="${CSS_PATH}"`));
  assert.ok(loginHtml.includes(`action="${LOGIN_URL}"`));
  assert.ok(upstreamRequests.includes(UPSTREAM_LOGIN_URL));

  const css = await fetch(`${baseUrl}${CSS_PATH}`);
  assert.equal(css.status, 200);
  assert.match(css.headers.get("content-type") ?? "", /text\/css/);
  assert.equal(await css.text(), "body { color: #000; }");
  assert.ok(upstreamRequests.includes("/static/admin/css/base.css"));
  assert.ok(!upstreamRequests.some((url) => url.startsWith("/job/")));
});
