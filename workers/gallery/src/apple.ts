/**
 * Apple-signed data (Dec 21 2026): verifying what StoreKit 2 and App Store
 * Server Notifications V2 hand us, with no key and no call to Apple.
 *
 * A StoreKit transaction, a renewal record and a server notification are
 * each a JWS (ES256) whose header carries its own certificate chain
 * (`x5c`: leaf, Apple's Worldwide Developer Relations intermediate, Apple
 * Root CA - G3). Trust comes from the chain, not from the caller:
 *
 *   1. the third certificate must BE Apple Root CA - G3, pinned by the
 *      SHA-256 of its bytes (the fingerprint Apple publishes at
 *      https://www.apple.com/certificateauthority/);
 *   2. the root's key must have signed the intermediate, the intermediate
 *      must be a CA carrying Apple's WWDR marker, and its key must have
 *      signed the leaf, which must carry Apple's App Store signing marker;
 *   3. both must be inside their validity dates on the day the payload
 *      says it was signed;
 *   4. the leaf's key must have signed the JWS.
 *
 * Nothing here knows about members or products: iap.ts decides what a
 * verified payload means. Revocation (OCSP) is not checked: Apple's own
 * server library makes it optional, and a Worker cannot keep that cache.
 *
 * Guards: test/iap_2026_12_21.test.ts.
 */

/** SHA-256 of Apple Root CA - G3 (DER), lowercase hex. */
export const APPLE_ROOT_CA_G3_SHA256 =
  "63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179";

/** A signed payload can nest two more (a notification): cap the whole. */
export const APPLE_JWS_MAX_CHARS = 64 * 1024;

const OID_ECDSA_SHA256 = "2a8648ce3d040302";
const OID_ECDSA_SHA384 = "2a8648ce3d040303";
const OID_CURVE_P256 = "2a8648ce3d030107";
const OID_CURVE_P384 = "2b81040022";
const OID_BASIC_CONSTRAINTS = "551d13";
/** 1.2.840.113635.100.6.2.1: Apple Worldwide Developer Relations CA. */
const OID_APPLE_WWDR = "2a864886f76364060201";
/** 1.2.840.113635.100.6.11.1: App Store receipt / StoreKit signing leaf. */
const OID_APPLE_STORE_SIGNING = "2a864886f76364060b01";

type Curve = "P-256" | "P-384";

interface Tlv {
  tag: number;
  /** Offset of the tag byte. */
  at: number;
  /** Offset of the first content byte. */
  body: number;
  /** Offset one past the last content byte. */
  end: number;
}

function readTlv(buf: Uint8Array, at: number): Tlv {
  if (at + 2 > buf.length) throw new Error("der: truncated");
  const tag = buf[at];
  let len = buf[at + 1];
  let body = at + 2;
  if (len & 0x80) {
    const n = len & 0x7f;
    if (n === 0 || n > 4 || body + n > buf.length) throw new Error("der: bad length");
    len = 0;
    for (let i = 0; i < n; i++) len = (len << 8) | buf[body + i];
    body += n;
  }
  const end = body + len;
  if (len < 0 || end > buf.length) throw new Error("der: overrun");
  return { tag, at, body, end };
}

function children(buf: Uint8Array, parent: Tlv): Tlv[] {
  const out: Tlv[] = [];
  let at = parent.body;
  while (at < parent.end) {
    const t = readTlv(buf, at);
    if (t.end > parent.end) throw new Error("der: child overruns parent");
    out.push(t);
    at = t.end;
  }
  return out;
}

function hex(bytes: Uint8Array): string {
  let s = "";
  for (const b of bytes) s += b.toString(16).padStart(2, "0");
  return s;
}

function parseTime(buf: Uint8Array, t: Tlv): number {
  const s = new TextDecoder().decode(buf.subarray(t.body, t.end));
  let m: RegExpMatchArray | null;
  let year: number;
  if (t.tag === 0x17 && (m = s.match(/^(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})Z$/))) {
    year = Number(m[1]) + (Number(m[1]) < 50 ? 2000 : 1900);
  } else if (t.tag === 0x18 && (m = s.match(/^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})Z$/))) {
    year = Number(m[1]);
  } else {
    throw new Error("der: bad time");
  }
  return Date.UTC(year, Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]), Number(m[6]));
}

export interface ParsedCert {
  /** The signed part, header included: what the issuer's signature covers. */
  tbs: Uint8Array;
  sigAlg: string;
  /** DER ECDSA-Sig-Value. */
  signature: Uint8Array;
  issuer: string;
  subject: string;
  notBefore: number;
  notAfter: number;
  /** SubjectPublicKeyInfo, header included (what WebCrypto imports). */
  spki: Uint8Array;
  curve: Curve;
  isCa: boolean;
  extensions: Set<string>;
}

/** Just enough X.509 for an ECDSA chain. Throws on anything unexpected. */
export function parseCert(der: Uint8Array): ParsedCert {
  const outer = readTlv(der, 0);
  if (outer.tag !== 0x30 || outer.end !== der.length) throw new Error("cert: not a certificate");
  const [tbs, alg, sig] = children(der, outer);
  if (!tbs || !alg || !sig || tbs.tag !== 0x30 || alg.tag !== 0x30 || sig.tag !== 0x03) {
    throw new Error("cert: bad structure");
  }
  const algOid = children(der, alg)[0];
  if (!algOid || algOid.tag !== 0x06) throw new Error("cert: bad signature algorithm");
  if (der[sig.body] !== 0) throw new Error("cert: bad signature bits");

  let fields = children(der, tbs);
  if (fields[0]?.tag === 0xa0) fields = fields.slice(1); // [0] version
  const [serial, , issuer, validity, subject, spki, ...rest] = fields;
  if (!serial || !issuer || !validity || !subject || !spki ||
      serial.tag !== 0x02 || issuer.tag !== 0x30 || validity.tag !== 0x30 ||
      subject.tag !== 0x30 || spki.tag !== 0x30) {
    throw new Error("cert: bad tbs");
  }
  const [nb, na] = children(der, validity);
  if (!nb || !na) throw new Error("cert: bad validity");

  const [keyAlg] = children(der, spki);
  const keyOids = keyAlg && keyAlg.tag === 0x30 ? children(der, keyAlg) : [];
  const curveOid = keyOids[1] && keyOids[1].tag === 0x06
    ? hex(der.subarray(keyOids[1].body, keyOids[1].end)) : "";
  let curve: Curve;
  if (curveOid === OID_CURVE_P256) curve = "P-256";
  else if (curveOid === OID_CURVE_P384) curve = "P-384";
  else throw new Error("cert: unsupported key");

  const extensions = new Set<string>();
  let isCa = false;
  const extWrap = rest.find((t) => t.tag === 0xa3);
  if (extWrap) {
    const [list] = children(der, extWrap);
    for (const ext of list && list.tag === 0x30 ? children(der, list) : []) {
      const parts = children(der, ext);
      const oid = parts[0];
      const value = parts[parts.length - 1];
      if (!oid || oid.tag !== 0x06 || !value || value.tag !== 0x04) continue;
      const id = hex(der.subarray(oid.body, oid.end));
      extensions.add(id);
      if (id === OID_BASIC_CONSTRAINTS) {
        // OCTET STRING { SEQUENCE { BOOLEAN cA DEFAULT FALSE, ... } }
        const seq = readTlv(der, value.body);
        const first = seq.tag === 0x30 ? children(der, seq)[0] : undefined;
        isCa = !!first && first.tag === 0x01 && der[first.body] !== 0;
      }
    }
  }
  return {
    tbs: der.subarray(tbs.at, tbs.end),
    sigAlg: hex(der.subarray(algOid.body, algOid.end)),
    signature: der.subarray(sig.body + 1, sig.end),
    issuer: hex(der.subarray(issuer.at, issuer.end)),
    subject: hex(der.subarray(subject.at, subject.end)),
    notBefore: parseTime(der, nb),
    notAfter: parseTime(der, na),
    spki: der.subarray(spki.at, spki.end),
    curve,
    isCa,
    extensions,
  };
}

/** DER ECDSA-Sig-Value -> the fixed-width r||s WebCrypto wants. */
function rawSignature(der: Uint8Array, size: number): Uint8Array {
  const seq = readTlv(der, 0);
  const [r, s] = seq.tag === 0x30 ? children(der, seq) : [];
  if (!r || !s || r.tag !== 0x02 || s.tag !== 0x02) throw new Error("sig: bad encoding");
  const out = new Uint8Array(size * 2);
  for (const [i, t] of [r, s].entries()) {
    let v = der.subarray(t.body, t.end);
    while (v.length > 1 && v[0] === 0) v = v.subarray(1);
    if (v.length > size) throw new Error("sig: integer too large");
    out.set(v, size * (i + 1) - v.length);
  }
  return out;
}

async function signedBy(child: ParsedCert, parent: ParsedCert): Promise<boolean> {
  if (child.issuer !== parent.subject) return false;
  let hash: "SHA-256" | "SHA-384";
  if (child.sigAlg === OID_ECDSA_SHA256) hash = "SHA-256";
  else if (child.sigAlg === OID_ECDSA_SHA384) hash = "SHA-384";
  else return false;
  const key = await crypto.subtle.importKey(
    "spki", parent.spki, { name: "ECDSA", namedCurve: parent.curve }, false, ["verify"]);
  const sig = rawSignature(child.signature, parent.curve === "P-384" ? 48 : 32);
  return crypto.subtle.verify({ name: "ECDSA", hash }, key, sig, child.tbs);
}

function b64(s: string): Uint8Array {
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function b64url(s: string): Uint8Array {
  const pad = s.length % 4 === 0 ? "" : "=".repeat(4 - (s.length % 4));
  return b64(s.replace(/-/g, "+").replace(/_/g, "/") + pad);
}

export type AppleJwsResult =
  | { ok: true; payload: Record<string, any> }
  | { ok: false; reason: string };

export interface AppleJwsOptions {
  /** Trusted root fingerprints (lowercase hex SHA-256 of the DER). Tests
   *  pass their own; production never does. */
  roots?: string[];
  now?: number;
}

/**
 * Verify one Apple JWS and return its payload. Never throws: any parse or
 * signature problem is `{ok: false}` with a reason for the log (the reason
 * never contains payload data).
 */
export async function verifyAppleJws(
  jws: unknown,
  opts: AppleJwsOptions = {},
): Promise<AppleJwsResult> {
  try {
    if (typeof jws !== "string" || !jws || jws.length > APPLE_JWS_MAX_CHARS) {
      return { ok: false, reason: "not a jws" };
    }
    const parts = jws.split(".");
    if (parts.length !== 3 || parts.some((p) => !/^[A-Za-z0-9_-]+$/.test(p))) {
      return { ok: false, reason: "not a jws" };
    }
    const header = JSON.parse(new TextDecoder().decode(b64url(parts[0])));
    if (header?.alg !== "ES256") return { ok: false, reason: "alg" };
    const x5c = header.x5c;
    if (!Array.isArray(x5c) || x5c.length !== 3 || x5c.some((c) => typeof c !== "string")) {
      return { ok: false, reason: "chain shape" };
    }
    const [leafDer, midDer, rootDer] = x5c.map((c: string) => b64(c));

    const roots = opts.roots ?? [APPLE_ROOT_CA_G3_SHA256];
    const rootPrint = hex(new Uint8Array(await crypto.subtle.digest("SHA-256", rootDer)));
    if (!roots.includes(rootPrint)) return { ok: false, reason: "root not trusted" };

    const root = parseCert(rootDer);
    const mid = parseCert(midDer);
    const leaf = parseCert(leafDer);
    if (!mid.isCa || !mid.extensions.has(OID_APPLE_WWDR)) {
      return { ok: false, reason: "intermediate is not Apple WWDR" };
    }
    if (leaf.isCa || !leaf.extensions.has(OID_APPLE_STORE_SIGNING)) {
      return { ok: false, reason: "leaf is not an App Store signer" };
    }
    if (leaf.curve !== "P-256") return { ok: false, reason: "leaf key" };
    if (!(await signedBy(mid, root))) return { ok: false, reason: "intermediate signature" };
    if (!(await signedBy(leaf, mid))) return { ok: false, reason: "leaf signature" };

    const leafKey = await crypto.subtle.importKey(
      "spki", leaf.spki, { name: "ECDSA", namedCurve: "P-256" }, false, ["verify"]);
    const sig = b64url(parts[2]);
    if (sig.length !== 64) return { ok: false, reason: "signature size" };
    const signedOk = await crypto.subtle.verify(
      { name: "ECDSA", hash: "SHA-256" }, leafKey, sig,
      new TextEncoder().encode(`${parts[0]}.${parts[1]}`));
    if (!signedOk) return { ok: false, reason: "signature" };

    const payload = JSON.parse(new TextDecoder().decode(b64url(parts[1])));
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
      return { ok: false, reason: "payload" };
    }
    // The certificates are judged on the day Apple signed, so a renewal
    // signed last year still verifies after its leaf has been rotated. A
    // signing date in the future is not believed.
    const now = opts.now ?? Date.now();
    const signed = Number(payload.signedDate);
    const when = Number.isFinite(signed) && signed > 0 && signed <= now + 5 * 60_000
      ? signed : now;
    for (const c of [leaf, mid]) {
      if (when < c.notBefore || when > c.notAfter) {
        return { ok: false, reason: "certificate dates" };
      }
    }
    return { ok: true, payload };
  } catch (e) {
    return { ok: false, reason: `unreadable: ${(e as Error).message}`.slice(0, 80) };
  }
}
