// What the unlock page does, without the page: keys, codes, links, and opening fields.
import { Decrypter, armor, identityToRecipient } from "age-encryption";
import { bech32 } from "@scure/base";

export const SEALED = "monperrus.net:sealed";
export const GROUPS = ["emails", "onlineServices", "phones", "addresses"];
const PRF_INFO = new TextEncoder().encode("reachme-protocol/x25519/v1");

export function* channels(card) {
  for (const group of GROUPS)
    for (const [key, entry] of Object.entries(card[group] ?? {})) yield { group, key, entry };
}

export function* sealedFields(card) {
  for (const { group, key, entry } of channels(card))
    for (const [field, box] of Object.entries(entry[SEALED] ?? {}))
      yield { path: `${group}/${key}/${field}`, box };
}

async function open(armored, identity) {
  const d = new Decrypter();
  d.addIdentity(identity);
  try {
    return await d.decrypt(armor.decode(armored), "text");
  } catch {
    return null; // not for this key
  }
}

/** Every field that one of these keys opens, as {path: value}. */
export async function unlock(card, identities) {
  const found = {};
  for (const { path, box } of sealedFields(card))
    for (const identity of identities) {
      const value = await open(box.age, identity);
      if (value !== null) {
        found[path] = value;
        break;
      }
    }
  return found;
}

/** The part after `#r=` of a link, or of any text that holds one; null when there is none. */
export function linkPart(text) {
  return /#r=([A-Za-z0-9_-]+)/.exec(text)?.[1] ?? null;
}

/** What a link opens with the key of this browser. Throws when the link is for another key. */
export async function openLink(card, part, identity) {
  const d = new Decrypter();
  d.addIdentity(identity);
  const blob = Uint8Array.from(atob(part.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
  const keys = JSON.parse(await d.decrypt(blob, "text"));
  const found = {};
  for (const { path, box } of sealedFields(card)) {
    if (!Object.hasOwn(keys, path)) continue;
    const value = await open(box.age, keys[path]);
    if (value !== null) found[path] = value;
  }
  return found;
}

/** A key that this browser can use but that no script, this one included, can read. */
export async function newBrowserKey() {
  const pair = await crypto.subtle.generateKey({ name: "X25519" }, false, ["deriveBits"]);
  return pair.privateKey;
}

/** The secret age key that a passkey always gives back, from its PRF output. */
export async function identityFromPrf(output) {
  const key = await crypto.subtle.importKey("raw", output, "HKDF", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits(
    { name: "HKDF", hash: "SHA-256", salt: new Uint8Array(), info: PRF_INFO }, key, 256);
  return bech32.encodeFromBytes("AGE-SECRET-KEY-", new Uint8Array(bits)).toUpperCase();
}

export const publicKey = identityToRecipient;

/** Twenty digits that two people compare by voice; `reachme code` prints the same ones. */
export async function shortCode(key) {
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(key)));
  const n = hash.reduce((sum, byte) => sum * 256n + BigInt(byte), 0n) % 10n ** 20n;
  return n.toString().padStart(20, "0").match(/.{5}/g).join(" ");
}

export const requestText = (key) => `reachme unlock ${key}`;
