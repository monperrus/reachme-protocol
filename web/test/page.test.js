// The built page in a simulated browser (jsdom), with a simulated passkey. Real Chrome: chrome.mjs.
import "fake-indexeddb/auto";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { JSDOM } from "jsdom";
import { stringify } from "yaml";
import { IDBFactory } from "fake-indexeddb";
import { makeWorld, NUMBER, USERNAME } from "./world.js";

const at = (name) => readFileSync(new URL(`../${name}`, import.meta.url), "utf8");

function passkey(secret, { prf = true } = {}) {
  const answer = async (options) => {
    const salt = options.publicKey.extensions.prf.eval.first;
    const key = await crypto.subtle.importKey("raw", secret, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const first = await crypto.subtle.sign("HMAC", key, salt);
    return { getClientExtensionResults: () => (prf ? { prf: { enabled: true, results: { first } } } : {}) };
  };
  return { create: answer, get: answer };
}

async function openPage(w, { hash = "", credentials = {}, change = (c) => c } = {}) {
  const dom = new JSDOM(at("unlock.html"), { url: `https://example.org/unlock.html${hash}` });
  const { window } = dom;
  const set = (name, value) => Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
  for (const name of ["document", "location", "history"]) set(name, window[name]);
  set("addEventListener", window.addEventListener.bind(window));
  set("navigator", { credentials });
  set("fetch", async () => ({ ok: true, text: async () => stringify(change(w.read())) }));
  (0, eval)(at("unlock.js"));
  const $ = (id) => window.document.getElementById(id);
  const until = async (ready) => {
    for (let i = 0; i < 300 && !ready(); i++) await new Promise((r) => setTimeout(r, 10));
    assert.ok(ready(), `status: ${$("status").textContent}`);
  };
  await until(() => window.document.body.dataset.ready);
  const click = async (id) => {
    $(id).click();
    await until(() => !$(id).disabled);
  };
  return { $, click, window, text: () => window.document.body.textContent };
}

test("chat: ask, get the link, open it; another browser sees nothing", async () => {
  const w = await makeWorld();
  const page = await openPage(w);
  assert.ok(!page.text().includes(NUMBER));
  await page.click("ask");
  const key = page.$("message").textContent.replace("reachme unlock ", "");
  assert.equal(page.$("chat-code").textContent, w.run(["code", key]));
  assert.deepEqual([...page.$("apps").querySelectorAll("a")].map((a) => a.textContent), ["Telegram"]);
  w.grant("friend", key);
  const url = w.link(key);
  const again = await openPage(w, { hash: new URL(url).hash });
  assert.ok(again.text().includes(NUMBER) && !again.text().includes(USERNAME));
  assert.equal(again.window.location.hash, "");
  indexedDB = new IDBFactory();
  const elsewhere = await openPage(w, { hash: new URL(url).hash });
  assert.ok(!elsewhere.text().includes(NUMBER));
  assert.match(elsewhere.$("status").textContent, /another browser/);
});

test("chat: the link can be pasted", async () => {
  const w = await makeWorld();
  const page = await openPage(w);
  await page.click("ask");
  const key = page.$("message").textContent.replace("reachme unlock ", "");
  w.grant("friend", key);
  page.$("pasted").value = "no link here";
  await page.click("open");
  assert.match(page.$("status").textContent, /no unlock link/);
  const fresh = await openPage(w);
  fresh.$("pasted").value = `Here: ${w.link(key)}`;
  await fresh.click("open");
  assert.ok(fresh.text().includes(NUMBER));
});

test("passkey: request once, then one tap", async () => {
  const w = await makeWorld();
  const credentials = passkey(new Uint8Array(32).fill(7));
  const page = await openPage(w, { credentials });
  await page.click("new-passkey");
  assert.equal(page.$("request").hidden, false);
  const key = page.$("passkey-key").textContent;
  assert.ok(decodeURIComponent(page.$("mail").href).includes(key));
  w.grant("friend", key);
  const later = await openPage(w, { credentials });
  await later.click("passkey");
  assert.ok(later.text().includes(NUMBER) && !later.text().includes(USERNAME));
});

test("passkey that cannot encrypt: says what to do", async () => {
  const w = await makeWorld();
  const page = await openPage(w, { credentials: passkey(new Uint8Array(32), { prf: false }) });
  for (const id of ["passkey", "new-passkey"]) {
    await page.click(id);
    assert.match(page.$("status").textContent, /ask in our chat/);
  }
});

test("the card cannot put HTML or a script link in the page", async () => {
  const w = await makeWorld();
  const page = await openPage(w, { change: (c) => {
    c.emails.main.label = "<img src=x onerror=alert(1)>";
    c.onlineServices.linkedin.uri = "javascript:alert(1)";
    return c;
  } });
  assert.equal(page.window.document.querySelector("img"), null);
  assert.equal(page.window.document.querySelector("a[href^='javascript']"), null);
});
