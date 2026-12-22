// Make an Ed25519 signing key. The private half goes straight to `gh secret set` on stdin: it is never
// printed, written to disk or passed as an argument. Prints the public half for keys.json.
//
//   node new-key.mjs <key id> <secret name>
//
// The command always runs `gh`: nothing in the environment can send the key to another program. Tests import
// setSecret and pass their own stand-in.
import { generateKeyPairSync } from "node:crypto";
import { spawnSync } from "node:child_process";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

// gh gets no GIT_* variable but those that ask for a password (tools/layout.py: clean_env): one set by a hook or a
// harness would point any git it runs at another repository.
const KEEP = new Set(["GIT_TERMINAL_PROMPT", "GIT_ASKPASS", "GIT_SSH_COMMAND"]);

export function cleanEnv(env) {
  return Object.fromEntries(Object.entries(env).filter(([k]) => !k.startsWith("GIT_") || KEEP.has(k)));
}

export function valid(keyId, secret) {
  return /^[a-z0-9-]+$/.test(keyId ?? "") && /^[A-Z_]+$/.test(secret ?? "");
}

// Make the key and hand its private half to `gh secret set` on stdin. `gh` is the command and any arguments before
// gh's own, e.g. ["gh"]. Returns {status, error, publicKey}; publicKey only when gh succeeded.
export function setSecret({ gh, keyId, secret, env = process.env }) {
  if (!valid(keyId, secret)) throw new Error("a key id is lowercase letters, digits and -, a secret name capitals and _");
  const { d, x } = generateKeyPairSync("ed25519").privateKey.export({ format: "jwk" });
  const [cmd, ...pre] = gh;
  const r = spawnSync(cmd, [...pre, "secret", "set", secret, "--repo", "Tam-ma/flows", "--env", "flows-deploy"],
    { input: `${keyId}:${d}`, stdio: ["pipe", "ignore", "inherit"], env: cleanEnv(env) });
  return { status: r.status, error: r.error, publicKey: r.status === 0 ? x : null };
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const [keyId, secret] = process.argv.slice(2);
  if (!valid(keyId, secret)) {
    console.error("usage: new-key.mjs <key id> <secret name>");
    process.exit(2);
  }
  const r = setSecret({ gh: ["gh"], keyId, secret });
  if (r.error?.code === "ENOENT") console.error("gh: not found");
  if (r.status !== 0) process.exit(1);
  console.log(JSON.stringify({ key_id: keyId, public_key: r.publicKey }));
}
