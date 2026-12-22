// Make an Ed25519 signing key. The private half goes straight to `gh secret set` on stdin: it is never
// printed, written to disk or passed as an argument. Prints the public half for keys.json.
//
//   node new-key.mjs <key id> <secret name>
import { generateKeyPairSync } from "node:crypto";
import { spawnSync } from "node:child_process";

const [keyId, secret] = process.argv.slice(2);
if (!/^[a-z0-9-]+$/.test(keyId ?? "") || !/^[A-Z_]+$/.test(secret ?? "")) {
  console.error("usage: new-key.mjs <key id> <secret name>");
  process.exit(2);
}
const { d, x } = generateKeyPairSync("ed25519").privateKey.export({ format: "jwk" });
// gh gets no GIT_* variable but those that ask for a password (tools/layout.py: clean_env): one set by a hook or a
// harness would point any git it runs at another repository.
const KEEP = new Set(["GIT_TERMINAL_PROMPT", "GIT_ASKPASS", "GIT_SSH_COMMAND"]);
const cleanEnv = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith("GIT_") || KEEP.has(k)));
// For tests only: FLOWS_TEST_GH names a script node runs in gh's place, so a test never reaches the real gh.
const [cmd, ...pre] = process.env.FLOWS_TEST_GH ? [process.execPath, process.env.FLOWS_TEST_GH] : ["gh"];
const r = spawnSync(cmd, [...pre, "secret", "set", secret, "--repo", "Tam-ma/flows", "--env", "flows-deploy"],
  { input: `${keyId}:${d}`, stdio: ["pipe", "ignore", "inherit"], env: cleanEnv });
if (r.status !== 0) process.exit(1);
console.log(JSON.stringify({ key_id: keyId, public_key: x }));
