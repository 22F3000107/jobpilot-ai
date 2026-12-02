import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const apiPath = new URL("../src/services/api.js", import.meta.url);
const appPath = new URL("../src/App.vue", import.meta.url);
const proxyPath = new URL("../vercel.json", import.meta.url);
const vitePath = new URL("../vite.config.js", import.meta.url);

test("API uses a same-origin path and does not persist authentication tokens", async () => {
  const [apiSource, appSource] = await Promise.all([
    readFile(apiPath, "utf8"),
    readFile(appPath, "utf8"),
  ]);
  assert.match(apiSource, /baseURL:\s*"\/api"/);
  assert.match(apiSource, /withCredentials:\s*true/);
  assert.match(apiSource, /X-CSRF-Token/);
  assert.doesNotMatch(
    `${apiSource}\n${appSource}`,
    /localStorage|sessionStorage/,
  );
  assert.match(appSource, /getAuthSession\(\)/);
});

test("Vercel and Vite proxy only the fixed API paths", async () => {
  const [proxySource, viteSource] = await Promise.all([
    readFile(proxyPath, "utf8"),
    readFile(vitePath, "utf8"),
  ]);
  const proxy = JSON.parse(proxySource);

  assert.deepEqual(proxy.rewrites, [{
    source: "/api/(.*)",
    destination: "https://jobpilot-ai-ivm3.onrender.com/api/$1",
  }]);
  assert.match(
    viteSource,
    /proxy:\s*\{\s*"\/api":\s*"http:\/\/127\.0\.0\.1:5000"/,
  );
});
