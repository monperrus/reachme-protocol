// The page in real Chrome, with Chrome's own virtual passkey: `npm run test:chrome`.
// Uses a temporary profile and no network: the test itself answers the requests of the page.
// CHROME names another browser binary, CHROME_ARGS adds arguments.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { makeWorld, NUMBER, USERNAME } from "./world.js";

const w = await makeWorld();
const types = { "unlock.html": "text/html", "unlock.js": "text/javascript", "contact.json": "application/json" };
const page = "http://localhost/unlock.html";
function answer(url) {
  const name = new URL(url).pathname.slice(1);
  if (!Object.hasOwn(types, name)) return { responseCode: 404 };
  const file = name === "contact.json" ? w.file : new URL(`../${name}`, import.meta.url);
  return { responseCode: 200, responseHeaders: [{ name: "content-type", value: types[name] }],
    body: readFileSync(file).toString("base64") };
}

const profile = mkdtempSync(join(tmpdir(), "reachme-chrome-"));
const chrome = spawn(process.env.CHROME ?? "google-chrome",
  ["--headless=new", "--remote-debugging-pipe", `--user-data-dir=${profile}`, "--no-first-run",
    ...(process.env.CHROME_ARGS?.split(" ") ?? []), "about:blank"],
  { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] });
const waiting = new Map();
let buffer = "", count = 0;
chrome.on("error", (error) => { console.error(`Chrome cannot start: ${error.message}`); process.exit(1); });
chrome.stdio[4].on("data", (data) => {
  const parts = (buffer + data).split("\0");
  buffer = parts.pop();
  for (const part of parts) {
    const message = JSON.parse(part);
    if (message.method === "Fetch.requestPaused") {
      const { requestId, request } = message.params;
      send("Fetch.fulfillRequest", { requestId, ...answer(request.url) }, message.sessionId).catch(() => {});
      continue;
    }
    const [resolve, reject] = waiting.get(message.id) ?? [];
    if (message.error) reject?.(new Error(message.error.message));
    else resolve?.(message.result);
  }
});
const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
  waiting.set(++count, [resolve, reject]);
  chrome.stdio[3].write(`${JSON.stringify({ id: count, method, params, sessionId })}\0`);
});
const timer = setTimeout(() => { console.error("no result after 60 s"); chrome.kill(); process.exit(1); }, 60_000);

async function open(url, browserContextId) {
  const { targetId } = await send("Target.createTarget", { url: "about:blank", browserContextId });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const call = (method, params) => send(method, params, sessionId);
  const js = async (expression) => {
    const got = await call("Runtime.evaluate", { expression, returnByValue: true, userGesture: true });
    if (got.exceptionDetails) throw new Error(got.exceptionDetails.exception?.description ?? expression);
    return got.result.value;
  };
  const until = async (expression) => {
    for (let i = 0; i < 100; i++) {
      if (await js(expression).catch(() => false)) return;
      await new Promise((r) => setTimeout(r, 100));
    }
    throw new Error(`never true: ${expression}; status: ${await js("document.getElementById('status')?.textContent")}`);
  };
  const go = async (to) => {
    await call("Page.navigate", { url: "about:blank" });
    await call("Page.navigate", { url: to });
    await until("document.body?.dataset.ready === 'yes'");
  };
  const click = async (id) => {
    await js(`document.getElementById("${id}").click()`);
    await until(`!document.getElementById("${id}").disabled`);
  };
  await call("Fetch.enable");
  await call("WebAuthn.enable");
  await call("WebAuthn.addVirtualAuthenticator", { options: { protocol: "ctap2", ctap2Version: "ctap2_1",
    transport: "internal", hasResidentKey: true, hasUserVerification: true, hasPrf: true, isUserVerified: true } });
  await go(url);
  return { js, go, click, text: () => js("document.body.textContent") };
}

let failed = 0;
async function check(name, run) {
  try {
    await run();
    console.log(`ok - ${name}`);
  } catch (error) {
    failed++;
    console.log(`FAILED - ${name}\n  ${error.message}`);
  }
}

await check("passkey: request once, then one tap", async () => {
  const tab = await open(page);
  await tab.click("new-passkey");
  const key = await tab.js("document.getElementById('passkey-key').textContent");
  assert.match(key, /^age1/, await tab.js("document.getElementById('status').textContent"));
  w.grant("passkey-friend", key);
  await tab.go(page);
  await tab.click("passkey");
  const text = await tab.text();
  assert.ok(text.includes(NUMBER) && !text.includes(USERNAME));
});

await check("chat: the link opens here, in no other browser", async () => {
  const tab = await open(page);
  await tab.click("ask");
  const key = (await tab.js("document.getElementById('message').textContent")).split(" ").pop();
  w.grant("chat-friend", key);
  const link = page + new URL(w.link(key)).hash;
  await tab.go(link);
  assert.ok((await tab.text()).includes(NUMBER));
  const { browserContextId } = await send("Target.createBrowserContext");
  const other = await open(link, browserContextId);
  assert.ok(!(await other.text()).includes(NUMBER));
});

const gone = new Promise((done) => chrome.once("exit", done));
await send("Browser.close");
await gone;
clearTimeout(timer);
for (const dir of [profile, w.dir])
  // Helper processes of Chrome may still write for a moment after it has exited.
  await rm(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 200 });
process.exit(failed ? 1 : 0);
