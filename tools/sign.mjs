// Ed25519 for flow indexes and holds documents. Python has no Ed25519 in its standard library; Node does.
//
//   node sign.mjs sign [holds]               stdin: payload → stdout: JSON signatures, one per private key in
//                                            FLOWS_SIGNING_KEY ("<key id>:<base64url 32-byte seed>", comma separated)
//   node sign.mjs verify <keys.json> [holds] stdin: signed document → stdout: the payload, or exit 1
//
// Each kind signs under its own domain, so an index signature never passes as a holds signature, or the other way.
import { createPrivateKey, createPublicKey, sign, verify } from "node:crypto";
import { readFileSync } from "node:fs";

const KINDS = {
  index: { domain: "tamma-flow-index.v1\n", schema: "tamma.signed-flow-index.v1" },
  holds: { domain: "tamma-flow-holds.v1\n", schema: "tamma.signed-flow-holds.v1" },
};
const [cmd, ...rest] = process.argv.slice(2);
const keysFile = cmd === "verify" ? rest.shift() : undefined;
const kind = rest[0] ?? "index";
const input = readFileSync(0);
const fail = (why) => { console.error(`flow ${kind in KINDS ? kind : "index"}: ${why}`); process.exit(1); };
if (!(kind in KINDS) || rest.length > 1) fail("usage: sign.mjs sign [holds] | verify <keys.json> [holds]");
const DOMAIN = Buffer.from(KINDS[kind].domain);

if (cmd === "sign") {
  const out = (process.env.FLOWS_SIGNING_KEY ?? "").split(",").filter(Boolean).map((entry) => {
    const [key_id, seed] = entry.trim().split(":");
    const raw = Buffer.from(seed ?? "", "base64url");
    if (raw.length !== 32) fail("FLOWS_SIGNING_KEY is malformed");
    const key = createPrivateKey({
      key: Buffer.concat([Buffer.from("302e020100300506032b657004220420", "hex"), raw]), format: "der", type: "pkcs8",
    });
    return { key_id, sig: sign(null, Buffer.concat([DOMAIN, input]), key).toString("base64url") };
  });
  if (!out.length) fail("FLOWS_SIGNING_KEY is not set");
  process.stdout.write(JSON.stringify(out));
} else if (cmd === "verify") {
  const trusted = new Map(JSON.parse(readFileSync(keysFile, "utf8")).keys.map((k) => [k.key_id, k.public_key]));
  let doc;
  try { doc = JSON.parse(input); } catch { fail("not JSON"); }
  if (doc.schema !== KINDS[kind].schema || typeof doc.payload !== "string" || !Array.isArray(doc.signatures)) fail(`not a ${KINDS[kind].schema} document`);
  const payload = Buffer.from(doc.payload, "base64url");
  const ok = doc.signatures.some(({ key_id, sig }) => trusted.has(key_id) && verify(null, Buffer.concat([DOMAIN, payload]),
    createPublicKey({ key: { kty: "OKP", crv: "Ed25519", x: trusted.get(key_id) }, format: "jwk" }), Buffer.from(String(sig), "base64url")));
  if (!ok) fail("no signature by a trusted key");
  process.stdout.write(payload);
} else fail("usage: sign.mjs sign [holds] | verify <keys.json> [holds]");
