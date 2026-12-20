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
const r = spawnSync("gh", ["secret", "set", secret, "--repo", "Tam-ma/flows", "--env", "flows-deploy"],
  { input: `${keyId}:${d}`, stdio: ["pipe", "ignore", "inherit"] });
if (r.status !== 0) process.exit(1);
console.log(JSON.stringify({ key_id: keyId, public_key: x }));
