// The browser code against files and links made by the Python command.
import assert from "node:assert/strict";
import { test } from "node:test";
import { generateX25519Identity } from "age-encryption";
import * as core from "../src/core.js";
import { makeWorld, NUMBER } from "./world.js";

const PHONE = "phones/mobile/number";

test("a granted key opens its circle only, a stranger's key nothing", async () => {
  const w = await makeWorld();
  const [friend, stranger] = [await generateX25519Identity(), await generateX25519Identity()];
  w.grant("friend", await core.publicKey(friend));
  assert.deepEqual(await core.unlock(w.read(), [friend]), { [PHONE]: NUMBER });
  assert.deepEqual(await core.unlock(w.read(), [stranger]), {});
});

test("a link opens in the browser that asked, in no other", async () => {
  const w = await makeWorld();
  const [mine, other] = [await core.newBrowserKey(), await core.newBrowserKey()];
  assert.equal(mine.extractable, false);
  w.grant("friend", await core.publicKey(mine));
  const part = core.linkPart(`see ${w.link(await core.publicKey(mine))} thanks`);
  assert.deepEqual(await core.openLink(w.read(), part, mine), { [PHONE]: NUMBER });
  await assert.rejects(core.openLink(w.read(), part, other));
});

test("the code is the one that the command prints", async () => {
  const w = await makeWorld();
  for (let i = 0; i < 5; i++) {
    const key = await core.publicKey(await generateX25519Identity());
    assert.equal(await core.shortCode(key), w.run(["code", key]));
  }
});

test("a passkey output always gives the same valid key", async () => {
  const [a, b] = [new Uint8Array(32).fill(1), new Uint8Array(32).fill(2)];
  const key = await core.identityFromPrf(a);
  assert.match(key, /^AGE-SECRET-KEY-1/);
  assert.equal(await core.identityFromPrf(a), key);
  assert.notEqual(await core.identityFromPrf(b), key);
  assert.match(await core.publicKey(key), /^age1/);
});
