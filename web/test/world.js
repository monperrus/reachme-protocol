// A card made by the real `reachme` command, for the tests of the page.
import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parse, stringify } from "yaml";
import { generateX25519Identity, identityToRecipient } from "age-encryption";

export const NUMBER = "+46700000042";
export const USERNAME = "ada.secret.77";
const venv = new URL("../../.venv/bin/reachme", import.meta.url).pathname;
const REACHME = process.env.REACHME ?? (existsSync(venv) ? venv : "reachme");

export async function makeWorld() {
  const dir = mkdtempSync(join(tmpdir(), "reachme-"));
  const file = join(dir, "contact.yaml");
  const routes = join(dir, "routes.json");
  const owner = await generateX25519Identity();
  copyFileSync(new URL("../../examples/contact.yaml", import.meta.url), file);
  const card = parse(readFileSync(file, "utf8"));
  card["reachme:ownerKey"] = await identityToRecipient(owner);
  writeFileSync(file, stringify(card));
  const run = (args, input = owner) => execFileSync(REACHME, args, { input, encoding: "utf8" }).trim();
  const seal = (path, value, circle) => run(["seal", file, path, "--circle", circle, "--unlock", "passkey",
    "--unlock", "telegram", "--hint", "Ask me in our chat", "--routes", routes], value);
  seal("phones/mobile/number", NUMBER, "family-friends");
  seal("onlineServices/signal/user", USERNAME, "colleagues");
  return {
    dir, file, run,
    read: () => parse(readFileSync(file, "utf8")),
    grant: (name, key, circle = "family-friends") => run(["grant", file, "--routes", routes, "--name", name,
      "--circle", circle, "--key", key, "--another-key", "--identity", "-"]),
    link: (key) => run(["link", file, "--routes", routes, "--key", key, "--via", "telegram", "--identity", "-"]),
  };
}
