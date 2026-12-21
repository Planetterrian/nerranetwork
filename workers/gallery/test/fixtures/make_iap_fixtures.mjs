// Regenerates test/fixtures/iap_fixtures.json: an openssl-made certificate
// chain shaped like Apple's (P-384 root and intermediate, P-256 leaf, the
// two Apple marker extensions) and a set of JWS signed with it.
//
//   node test/fixtures/make_iap_fixtures.mjs
//
// The keys are made in a temp directory and thrown away: only certificates
// and already-signed strings are written, so no private key is ever in the
// repository. Every date hangs off NOW below, which the tests pass as the
// verifier's clock.
import { execFileSync } from "node:child_process";
import { createHash, createPrivateKey, sign } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const NOW = Date.UTC(2026, 11, 21, 20, 0, 0);
const DAY = 86_400_000;
const BUNDLE = "com.planetterrianventures.nerra";
const PERSONAL = `${BUNDLE}.personal.monthly`;
const PNN = `${BUNDLE}.personal_local.monthly`;
const ACCOUNT_TOKEN = "11111111-2222-4333-8444-555555555555";

const dir = mkdtempSync(join(tmpdir(), "iapfx-"));
const ssl = (...args) => execFileSync("openssl", args, { cwd: dir, stdio: ["ignore", "pipe", "pipe"] });
const der = (name) => readFileSync(join(dir, name));

function makeChain(prefix, { leafMarker = true, midMarker = true } = {}) {
  writeFileSync(join(dir, `${prefix}.cnf`), `
[req]
distinguished_name = dn
prompt = no
[dn]
CN = ${prefix} test
[root_ext]
basicConstraints = critical, CA:TRUE
keyUsage = critical, keyCertSign, cRLSign
[mid_ext]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
${midMarker ? "1.2.840.113635.100.6.2.1 = DER:0500" : ""}
[leaf_ext]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
${leafMarker ? "1.2.840.113635.100.6.11.1 = DER:0500" : ""}
`);
  const cnf = `${prefix}.cnf`;
  ssl("ecparam", "-name", "secp384r1", "-genkey", "-noout", "-out", `${prefix}-root.key`);
  ssl("req", "-new", "-x509", "-key", `${prefix}-root.key`, "-sha384", "-days", "3650",
    "-subj", `/CN=${prefix} Root CA - G3`, "-config", cnf, "-extensions", "root_ext",
    "-outform", "DER", "-out", `${prefix}-root.der`);
  ssl("x509", "-inform", "DER", "-in", `${prefix}-root.der`, "-out", `${prefix}-root.pem`);
  ssl("ecparam", "-name", "secp384r1", "-genkey", "-noout", "-out", `${prefix}-mid.key`);
  ssl("req", "-new", "-key", `${prefix}-mid.key`, "-subj", `/CN=${prefix} Worldwide Developer Relations`,
    "-config", cnf, "-out", `${prefix}-mid.csr`);
  ssl("x509", "-req", "-in", `${prefix}-mid.csr`, "-CA", `${prefix}-root.pem`, "-CAkey", `${prefix}-root.key`,
    "-CAcreateserial", "-sha384", "-days", "1825", "-extfile", cnf, "-extensions", "mid_ext",
    "-out", `${prefix}-mid.pem`);
  ssl("x509", "-in", `${prefix}-mid.pem`, "-outform", "DER", "-out", `${prefix}-mid.der`);
  ssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", `${prefix}-leaf.key`);
  ssl("req", "-new", "-key", `${prefix}-leaf.key`, "-subj", `/CN=${prefix} App Store Receipt Signing`,
    "-config", cnf, "-out", `${prefix}-leaf.csr`);
  ssl("x509", "-req", "-in", `${prefix}-leaf.csr`, "-CA", `${prefix}-mid.pem`, "-CAkey", `${prefix}-mid.key`,
    "-CAcreateserial", "-sha384", "-days", "700", "-extfile", cnf, "-extensions", "leaf_ext",
    "-out", `${prefix}-leaf.pem`);
  ssl("x509", "-in", `${prefix}-leaf.pem`, "-outform", "DER", "-out", `${prefix}-leaf.der`);
  const key = createPrivateKey(readFileSync(join(dir, `${prefix}-leaf.key`)));
  const x5c = ["leaf", "mid", "root"].map((n) => der(`${prefix}-${n}.der`).toString("base64"));
  return {
    key, x5c,
    rootSha256: createHash("sha256").update(der(`${prefix}-root.der`)).digest("hex"),
  };
}

const b64u = (buf) => Buffer.from(buf).toString("base64url");
function jws(chain, payload, { x5c = chain.x5c, alg = "ES256" } = {}) {
  const head = b64u(JSON.stringify({ alg, x5c }));
  const body = b64u(JSON.stringify(payload));
  const sig = sign("sha256", Buffer.from(`${head}.${body}`), { key: chain.key, dsaEncoding: "ieee-p1363" });
  return `${head}.${body}.${b64u(sig)}`;
}

const good = makeChain("fixture");
const other = makeChain("stranger");
const noLeafMarker = makeChain("plainleaf", { leafMarker: false });
const noMidMarker = makeChain("plainmid", { midMarker: false });

const tx = (over = {}) => ({
  transactionId: "2000000000000101",
  originalTransactionId: "2000000000000001",
  bundleId: BUNDLE,
  productId: PERSONAL,
  type: "Auto-Renewable Subscription",
  environment: "Production",
  purchaseDate: NOW - 60_000,
  expiresDate: NOW + 30 * DAY,
  signedDate: NOW - 60_000,
  ...over,
});
const renewal = (over = {}) => ({
  originalTransactionId: "2000000000000001",
  autoRenewProductId: PERSONAL,
  autoRenewStatus: 1,
  environment: "Production",
  signedDate: NOW - 60_000,
  ...over,
});
const T = {
  personal: jws(good, tx()),
  personal_named: jws(good, tx({ appAccountToken: ACCOUNT_TOKEN })),
  pnn: jws(good, tx({ productId: PNN, transactionId: "2000000000000102" })),
  renewed: jws(good, tx({ transactionId: "2000000000000103", expiresDate: NOW + 60 * DAY })),
  expired: jws(good, tx({ expiresDate: NOW - DAY })),
  revoked: jws(good, tx({ revocationDate: NOW - 3_600_000, revocationReason: 0 })),
  wrong_bundle: jws(good, tx({ bundleId: "com.example.other" })),
  unknown_product: jws(good, tx({ productId: `${BUNDLE}.gold.yearly` })),
  remove_ads: jws(good, tx({ productId: `${BUNDLE}.removeads`, type: "Non-Consumable",
    originalTransactionId: "2000000000000050", expiresDate: undefined })),
  sandbox: jws(good, tx({ environment: "Sandbox", originalTransactionId: "2000000000000002" })),
  other_sub: jws(good, tx({ originalTransactionId: "2000000000000003" })),
  trial: jws(good, tx({ originalTransactionId: "2000000000000004", offerType: 1,
    offerDiscountType: "FREE_TRIAL", expiresDate: NOW + 7 * DAY })),
  no_signed_date: jws(good, tx({ signedDate: undefined })),
  untrusted_root: jws(other, tx()),
  leaf_without_marker: jws(noLeafMarker, tx()),
  intermediate_without_marker: jws(noMidMarker, tx()),
  // A real chain from one root with a leaf key from another: the header
  // lies about who signed.
  borrowed_chain: jws(other, tx(), { x5c: good.x5c }),
  two_certs: jws(good, tx(), { x5c: good.x5c.slice(0, 2) }),
  wrong_alg: jws(good, tx(), { alg: "HS256" }),
};
const R = {
  on: jws(good, renewal()),
  off: jws(good, renewal({ autoRenewStatus: 0 })),
  other_sub_off: jws(good, renewal({ originalTransactionId: "2000000000000009", autoRenewStatus: 0 })),
};
const note = (type, subtype, transaction, renewalInfo, dataOver = {}) => jws(good, {
  notificationType: type,
  ...(subtype ? { subtype } : {}),
  notificationUUID: `0000-${type}-${subtype || "none"}`,
  version: "2.0",
  signedDate: NOW - 30_000,
  data: {
    bundleId: BUNDLE, environment: "Production",
    signedTransactionInfo: transaction,
    ...(renewalInfo ? { signedRenewalInfo: renewalInfo } : {}),
    ...dataOver,
  },
});
const N = {
  expired: note("EXPIRED", "VOLUNTARY", T.expired),
  renewed: note("DID_RENEW", "", T.renewed, R.on),
  refund: note("REFUND", "", T.revoked),
  renewal_off: note("DID_CHANGE_RENEWAL_STATUS", "AUTO_RENEW_DISABLED", T.personal, R.off),
  renewal_on: note("DID_CHANGE_RENEWAL_STATUS", "AUTO_RENEW_ENABLED", T.personal, R.on),
  fail_grace: note("DID_FAIL_TO_RENEW", "GRACE_PERIOD", T.personal),
  fail: note("DID_FAIL_TO_RENEW", "", T.expired),
  subscribed_named: note("SUBSCRIBED", "INITIAL_BUY", T.personal_named, R.on),
  upgraded: note("DID_CHANGE_RENEWAL_PREF", "UPGRADE", T.pnn, R.on),
  wrong_bundle: note("DID_RENEW", "", T.renewed, R.on, { bundleId: "com.example.other" }),
  unlinked: note("SUBSCRIBED", "INITIAL_BUY", T.other_sub, R.on),
  test: jws(good, { notificationType: "TEST", notificationUUID: "0000-test", version: "2.0",
    signedDate: NOW - 30_000, data: { bundleId: BUNDLE, environment: "Sandbox" } }),
  forged: jws(other, { notificationType: "EXPIRED", data: { bundleId: BUNDLE, environment: "Production",
    signedTransactionInfo: T.expired } }),
};

const out = {
  made_with: "node test/fixtures/make_iap_fixtures.mjs (openssl chain; keys discarded)",
  now: NOW,
  bundle: BUNDLE,
  account_token: ACCOUNT_TOKEN,
  root_sha256: good.rootSha256,
  x5c: good.x5c,
  transactions: T,
  renewals: R,
  notifications: N,
};
const here = dirname(fileURLToPath(import.meta.url));
writeFileSync(join(here, "iap_fixtures.json"), JSON.stringify(out, null, 1) + "\n");
rmSync(dir, { recursive: true, force: true });
console.log("wrote iap_fixtures.json", Object.keys(T).length, "transactions,", Object.keys(N).length, "notifications");
