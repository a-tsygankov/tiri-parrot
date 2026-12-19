"""Check Cloudflare Access sign-in tokens on the control server (stdlib only).

When the console is reached through a Cloudflare Tunnel, Cloudflare Access signs
the owner in and adds a JWT to every request in the `Cf-Access-Jwt-Assertion`
header (browsers also carry it in the `CF_Authorization` cookie). Checking that
token here means a request that reaches port 8765 without passing Access (a
misconfigured tunnel, another process on the box) is refused.

Checks, per Cloudflare's "Validate JWTs" guide:
- header `alg` is RS256 and `kid` is one of the team's current public keys,
  fetched from https://<team>.cloudflareaccess.com/cdn-cgi/access/certs
  (keys rotate; the previous key stays valid for a while, so keys are cached
  and refreshed on an unknown `kid`, at most every MIN_REFRESH_S);
- RSASSA-PKCS1-v1_5 SHA-256 signature;
- `iss` is the team domain, `aud` contains the application's AUD tag;
- `exp` / `nbf` with LEEWAY_S of clock skew;
- optionally, `email` is in an allowlist (Access policy is the main gate).

Fails closed: with no keys (Cloudflare unreachable since start), every token is
refused. Nothing here can arm or move anything; it only decides who may talk
to the server at all.
"""
import base64
import hashlib
import hmac
import json
import threading
import time
import urllib.request

LEEWAY_S = 60
KEY_TTL_S = 3600
MIN_REFRESH_S = 10
HEADER = "Cf-Access-Jwt-Assertion"
COOKIE = "CF_Authorization"

# DER prefix of DigestInfo for SHA-256 (RFC 8017, section 9.2, note 1)
_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


class AccessDenied(Exception):
    """The request did not carry a valid Access token. str() is a short reason code."""


def b64url_decode(text):
    if isinstance(text, str):
        text = text.encode("ascii")
    return base64.urlsafe_b64decode(text + b"=" * (-len(text) % 4))


def _b64url_int(text):
    return int.from_bytes(b64url_decode(text), "big")


def rs256_verify(n, e, signing_input, signature):
    """RSASSA-PKCS1-v1_5 verification with SHA-256. True if valid."""
    k = (n.bit_length() + 7) // 8
    if len(signature) != k or k < 256:  # Access uses 2048-bit keys or larger
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = _SHA256_PREFIX + hashlib.sha256(signing_input).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def team_domain(team):
    """Accept 'myteam' or 'myteam.cloudflareaccess.com' (with or without https://)."""
    team = team.strip().removeprefix("https://").rstrip("/")
    if not team or "/" in team:
        raise ValueError(f"bad Access team name: {team!r}")
    return team if "." in team else f"{team}.cloudflareaccess.com"


def _fetch_json(url, timeout=5.0):
    req = urllib.request.Request(url, headers={"User-Agent": "tiri-control"})
    with urllib.request.urlopen(req, timeout=timeout) as res:  # noqa: S310 (fixed https URL)
        return json.loads(res.read(1_000_000))


class AccessVerifier:
    def __init__(self, team, aud, emails=None, fetch=_fetch_json, clock=time.time):
        self.domain = team_domain(team)
        self.issuer = f"https://{self.domain}"
        self.certs_url = f"{self.issuer}/cdn-cgi/access/certs"
        self.aud = aud.strip()
        if not self.aud:
            raise ValueError("Access AUD tag is empty")
        self.emails = {e.strip().lower() for e in (emails or []) if e.strip()} or None
        self._fetch = fetch
        self._clock = clock
        self._lock = threading.Lock()
        self._keys = {}
        self._fetched_at = None
        self._last_attempt = None
        self.last_error = None

    # -- keys
    def refresh(self, force=False):
        """Fetch the team's public keys. Returns True if keys are available."""
        now = self._clock()
        with self._lock:
            if not force and self._last_attempt is not None and now - self._last_attempt < MIN_REFRESH_S:
                return bool(self._keys)
            self._last_attempt = now
        try:
            data = self._fetch(self.certs_url)
            keys = {}
            for jwk in data.get("keys", []):
                if jwk.get("kty") == "RSA" and jwk.get("kid") and jwk.get("n") and jwk.get("e"):
                    keys[jwk["kid"]] = (_b64url_int(jwk["n"]), _b64url_int(jwk["e"]))
            if not keys:
                raise ValueError("no RSA keys in certs response")
        except Exception as exc:  # network, JSON, shape: keep the old keys
            with self._lock:
                self.last_error = f"{type(exc).__name__}: {exc}"
                return bool(self._keys)
        with self._lock:
            self._keys, self._fetched_at, self.last_error = keys, now, None
        return True

    def _key(self, kid):
        now = self._clock()
        with self._lock:
            stale = self._fetched_at is None or now - self._fetched_at > KEY_TTL_S
            key = self._keys.get(kid)
        if key is None or stale:
            self.refresh()
            with self._lock:
                key = self._keys.get(kid)
        return key

    # -- tokens
    def verify(self, token):
        """Return the claims of a valid token or raise AccessDenied."""
        if not token or not isinstance(token, str):
            raise AccessDenied("missing")
        parts = token.split(".")
        if len(parts) != 3:
            raise AccessDenied("malformed")
        try:
            header = json.loads(b64url_decode(parts[0]))
            claims = json.loads(b64url_decode(parts[1]))
            signature = b64url_decode(parts[2])
        except (ValueError, UnicodeDecodeError):
            raise AccessDenied("malformed") from None
        if not isinstance(header, dict) or not isinstance(claims, dict):
            raise AccessDenied("malformed")
        if header.get("alg") != "RS256":
            raise AccessDenied("bad-alg")
        key = self._key(header.get("kid"))
        if key is None:
            raise AccessDenied("unknown-key")
        if not rs256_verify(key[0], key[1], f"{parts[0]}.{parts[1]}".encode("ascii"), signature):
            raise AccessDenied("bad-signature")
        if claims.get("iss") != self.issuer:
            raise AccessDenied("bad-issuer")
        aud = claims.get("aud")
        auds = aud if isinstance(aud, list) else [aud]
        if self.aud not in auds:
            raise AccessDenied("bad-audience")
        now = self._clock()
        exp, nbf = claims.get("exp"), claims.get("nbf", claims.get("iat"))
        if not isinstance(exp, (int, float)) or now > exp + LEEWAY_S:
            raise AccessDenied("expired")
        if isinstance(nbf, (int, float)) and now < nbf - LEEWAY_S:
            raise AccessDenied("not-yet-valid")
        if self.emails is not None and str(claims.get("email", "")).lower() not in self.emails:
            raise AccessDenied("email-not-allowed")
        return claims

    def token_from(self, headers):
        """The Access token from request headers: the header first, else the cookie."""
        token = headers.get(HEADER)
        if token:
            return token.strip()
        for part in (headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE and value:
                return value
        return None
