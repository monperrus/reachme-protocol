// The unlock page. Everything from the card is put in the page as text, never as HTML.
import { parse } from "yaml";
import * as core from "./core.js";

const P = "reachme:";
const PRF_SALT = new TextEncoder().encode("reachme-protocol/prf/v1");
const $ = (id) => document.getElementById(id);
let card;

function el(tag, text, attributes = {}) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

function say(text) {
  $("status").textContent = text;
}

function valueNode(group, value) {
  let href = null;
  if (/^(https|sgnl|mailto|tel):/i.test(value)) href = value;
  else if (group === "emails") href = `mailto:${value}`;
  else if (group === "phones" && /^[+\d][\d ().-]+$/.test(value)) href = `tel:${value.replace(/[^+\d]/g, "")}`;
  return href ? el("a", value, { href, rel: "noreferrer" }) : el("span", value);
}

function render(opened = {}) {
  const list = $("channels");
  list.replaceChildren();
  const order = (e) => (e[P + "avoid"] ? 1e9 : 0) + (e[P + "rank"] ?? 1e6);
  for (const { group, key, entry } of [...core.channels(card)].sort((a, b) => order(a.entry) - order(b.entry))) {
    const item = el("li");
    item.dataset.channel = `${group}/${key}`;
    item.append(el("strong", entry.label ?? entry.service ?? key), " ");
    const boxes = entry[core.SEALED] ?? {};
    for (const field of ["address", "number", "uri", "user", "full"]) {
      const path = `${group}/${key}/${field}`;
      if (Object.hasOwn(boxes, field)) {
        if (Object.hasOwn(opened, path)) item.append("🔓 ", valueNode(group, opened[path]));
        else item.append(el("span", `🔒 for ${boxes[field].circles.join(", ")}. ${boxes[field].hint}`));
      } else if (typeof entry[field] === "string") item.append(valueNode(group, entry[field]));
    }
    if (entry[P + "avoid"]) item.append(" 🚫 please avoid");
    if (entry[P + "useFor"]) item.append(el("div", entry[P + "useFor"], { class: "note" }));
    if (entry[P + "avoidFor"]) item.append(el("div", `Not for: ${entry[P + "avoidFor"]}`, { class: "note" }));
    list.append(item);
  }
}

function showOpened(opened, otherwise) {
  const n = Object.keys(opened).length;
  if (n) render(opened);
  say(n ? `🔓 ${n} unlocked.` : otherwise);
  return n > 0;
}

// The key of this browser, for answers that come through a chat.
function store(mode, run) {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("reachme", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("keys");
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const action = run(request.result.transaction("keys", mode).objectStore("keys"));
      action.onsuccess = () => resolve(action.result);
      action.onerror = () => reject(action.error);
    };
  });
}
const savedKey = () => store("readonly", (s) => s.get("browser"));

async function browserKey() {
  let key = await savedKey();
  if (!key) {
    key = await core.newBrowserKey();
    await store("readwrite", (s) => s.put(key, "browser"));
  }
  return key;
}

async function openLink(text) {
  const part = core.linkPart(text);
  if (!part) return say("This text holds no unlock link.");
  const key = await savedKey();
  const elsewhere = "This link was made for another browser. Copy it, open this page in the browser where " +
    "you asked, and paste it there.";
  if (!key) return say(elsewhere);
  try {
    showOpened(await core.openLink(card, part, key), "This link is out of date. Please ask again.");
  } catch {
    say(elsewhere);
  }
}

async function askInChat() {
  const key = await core.publicKey(await browserKey());
  const text = core.requestText(key);
  const q = encodeURIComponent(text);
  $("message").textContent = text;
  $("chat-code").textContent = await core.shortCode(key);
  const means = new Set([...core.sealedFields(card)].flatMap(({ box }) => box.unlock));
  const apps = {
    telegram: ["Telegram", `https://t.me/share/url?url=${q}`],
    whatsapp: ["WhatsApp", `https://wa.me/?text=${q}`],
    "native-messages": ["Messages", `sms:?&body=${q}`],
  };
  $("apps").replaceChildren(...Object.entries(apps).filter(([m]) => means.has(m))
    .map(([, [name, href]]) => el("a", name, { href, rel: "noreferrer", class: "button" })));
  if (means.has("signal")) $("apps").append(el("span", "Signal: copy the message and paste it in our chat."));
  $("chat").hidden = false;
}

async function withPasskey(create) {
  const prf = { eval: { first: PRF_SALT } };
  const challenge = crypto.getRandomValues(new Uint8Array(32));
  let output;
  if (create) {
    const made = await navigator.credentials.create({ publicKey: {
      challenge, rp: { name: document.title }, extensions: { prf },
      user: { id: crypto.getRandomValues(new Uint8Array(16)), name: "contact details", displayName: "Contact details" },
      pubKeyCredParams: [{ type: "public-key", alg: -7 }, { type: "public-key", alg: -257 }],
      authenticatorSelection: { residentKey: "required", userVerification: "required" } } });
    const result = made.getClientExtensionResults().prf;
    if (!result?.enabled) throw new Error("This passkey cannot encrypt. Please ask in our chat instead.");
    output = result.results?.first;
  }
  if (!output) {
    const got = await navigator.credentials.get({ publicKey: { challenge, userVerification: "required", extensions: { prf } } });
    output = got.getClientExtensionResults().prf?.results?.first;
  }
  if (!output) throw new Error("This passkey cannot encrypt. Please ask in our chat instead.");
  const identity = await core.identityFromPrf(output);
  const key = await core.publicKey(identity);
  if (showOpened(await core.unlock(card, [identity]), "This passkey has no access yet. Send me the request below, once."))
    return;
  const shown = await core.shortCode(key);
  $("passkey-key").textContent = key;
  $("passkey-code").textContent = shown;
  const mail = Object.values(card.emails ?? {}).find((e) => !e[core.SEALED])?.address;
  $("mail").hidden = !mail;
  if (mail) $("mail").href = `mailto:${encodeURIComponent(mail)}?subject=${encodeURIComponent("reachme access")}` +
    `&body=${encodeURIComponent(`${core.requestText(key)}\n\nCode: ${shown}\n\nMy name: `)}`;
  $("request").hidden = false;
}

function button(id, run) {
  $(id).addEventListener("click", async () => {
    $(id).disabled = true;
    try {
      await run();
    } catch (error) {
      say(error?.name === "NotAllowedError" ? "No passkey was used." : String(error?.message ?? error));
    } finally {
      $(id).disabled = false;
    }
  });
}

async function start() {
  const response = await fetch("contact.yaml", { cache: "no-cache" });
  if (!response.ok) return say(`contact.yaml cannot be read (${response.status}).`);
  card = parse(await response.text());
  document.title = `How to reach ${card.name?.full ?? "me"}`;
  $("title").textContent = document.title;
  const url = card[P + "protocol"];
  if (/^https:/.test(url)) $("protocol").append("Format: ", el("a", url, { href: url }));
  render();
  button("passkey", () => withPasskey(false));
  button("new-passkey", () => withPasskey(true));
  button("ask", askInChat);
  button("copy", () => navigator.clipboard.writeText($("message").textContent));
  button("open", () => openLink($("pasted").value));
  const follow = async () => {
    if (!location.hash) return;
    const text = location.hash;
    history.replaceState(null, "", location.pathname + location.search);
    await openLink(text);
  };
  addEventListener("hashchange", follow);
  await follow();
  document.body.dataset.ready = "yes";
}

start().catch((error) => say(String(error?.message ?? error)));
