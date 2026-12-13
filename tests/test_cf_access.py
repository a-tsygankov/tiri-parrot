import base64
import hashlib
import json
import threading
import unittest
import http.client
from types import SimpleNamespace

from tiri_parrot import cf_access
from tiri_parrot import control_server as cs

# Test-only RSA key generated for these tests (openssl genrsa 2048). Not used anywhere else.
TEST_N = 23745494786174994763584244784516424906539273887055455625804227117373587714406207573008272119935969625156309928347394703875724262697895746208899768633400541290135336059893158223900137049013522693915765347844874634340892021566905833500739103669710126310208007842296688874097924305607497912136155398448315823745309151250394693059495948333781728963485356873099724128235992020423530319421247307469557661305405774546663469446006212450676494064687143793288684050916589293811651146225315365143807834630608372508379586082680585176054272925443041371804076318242383251470868902073405340403825322546212143169747119858134373123287
TEST_E = 65537
TEST_D = 3783909467925272102987504164168290942695620898720778351588971815925218781686699555803773286609873793129376119393564194118225221439575724026620759780321323114630336789012225123385279785027888433311095952060941883878406180130826572350961576348850537926982579762592512172614579130653095265962646122094312927129421385494383809985270003393310955286380227607602282913923565308312526126913374394591476050557379566136962816979841902624558479126241795481855155589126035890040747692874612848051441775376193389711520959387311632610018215223245662404599393097429617162537992108764031085611790435889692264966578541654648380687993

TEAM = "tiri-home"
AUD = "a" * 64
NOW = 1_800_000_000


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def int_b64(i):
    return b64(i.to_bytes((i.bit_length() + 7) // 8, "big"))


def sign(claims, kid="k1", alg="RS256", d=TEST_D, n=TEST_N):
    head = b64(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
    body = b64(json.dumps(claims).encode())
    signing_input = f"{head}.{body}".encode()
    k = (n.bit_length() + 7) // 8
    t = cf_access._SHA256_PREFIX + hashlib.sha256(signing_input).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    sig = pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")
    return f"{head}.{body}.{b64(sig)}"


def claims(**over):
    c = {"iss": f"https://{TEAM}.cloudflareaccess.com", "aud": [AUD], "exp": NOW + 600, "iat": NOW - 10,
         "nbf": NOW - 10, "email": "owner@example.com", "sub": "user-1"}
    c.update(over)
    return c


class FakeCerts:
    def __init__(self, kids=("k1",)):
        self.kids = list(kids)
        self.calls = []
        self.fail = False

    def __call__(self, url):
        self.calls.append(url)
        if self.fail:
            raise OSError("network down")
        return {"keys": [{"kty": "RSA", "alg": "RS256", "kid": kid, "n": int_b64(TEST_N), "e": int_b64(TEST_E)}
                         for kid in self.kids], "public_certs": []}


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


def verifier(fetch=None, clock=None, emails=None):
    return cf_access.AccessVerifier(TEAM, AUD, emails, fetch=fetch or FakeCerts(), clock=clock or Clock())


class VerifierTests(unittest.TestCase):
    def test_valid_token_returns_claims(self):
        fetch = FakeCerts()
        v = verifier(fetch)
        self.assertEqual(v.verify(sign(claims()))["email"], "owner@example.com")
        self.assertEqual(fetch.calls, ["https://tiri-home.cloudflareaccess.com/cdn-cgi/access/certs"])
        self.assertEqual(v.verify(sign(claims(aud=AUD)))["sub"], "user-1")  # string aud also allowed

    def test_team_name_forms(self):
        for team in ("tiri-home", "tiri-home.cloudflareaccess.com", "https://tiri-home.cloudflareaccess.com/"):
            self.assertEqual(cf_access.team_domain(team), "tiri-home.cloudflareaccess.com")
        with self.assertRaises(ValueError):
            cf_access.team_domain("a/b")

    def test_rejections(self):
        v = verifier()
        cases = {
            "missing": None,
            "malformed": "abc.def",
            "bad-alg": sign(claims(), alg="HS256"),
            "unknown-key": sign(claims(), kid="other"),
            "bad-issuer": sign(claims(iss="https://evil.cloudflareaccess.com")),
            "bad-audience": sign(claims(aud=["b" * 64])),
            "expired": sign(claims(exp=NOW - 61)),
            "not-yet-valid": sign(claims(nbf=NOW + 120)),
        }
        for reason, token in cases.items():
            with self.subTest(reason):
                with self.assertRaises(cf_access.AccessDenied) as ctx:
                    v.verify(token)
                self.assertEqual(str(ctx.exception), reason)

    def test_tampered_payload_or_signature_fails(self):
        v = verifier()
        head, body, sig = sign(claims()).split(".")
        forged_body = b64(json.dumps(claims(email="intruder@example.com")).encode())
        for token in (f"{head}.{forged_body}.{sig}", f"{head}.{body}.{sig[:-4]}AAAA", f"{head}.{body}.{b64(b'x' * 256)}"):
            with self.assertRaises(cf_access.AccessDenied) as ctx:
                v.verify(token)
            self.assertEqual(str(ctx.exception), "bad-signature")

    def test_other_key_signature_fails(self):
        # same kid, signed with a different private exponent: must not verify
        with self.assertRaises(cf_access.AccessDenied):
            verifier().verify(sign(claims(), d=TEST_D - 2))

    def test_clock_leeway(self):
        clock = Clock()
        v = verifier(clock=clock)
        token = sign(claims(exp=NOW))
        clock.t = NOW + 59
        v.verify(token)
        clock.t = NOW + 61
        with self.assertRaises(cf_access.AccessDenied):
            v.verify(token)

    def test_email_allowlist(self):
        v = verifier(emails=["Owner@Example.com"])
        v.verify(sign(claims()))
        with self.assertRaises(cf_access.AccessDenied) as ctx:
            v.verify(sign(claims(email="guest@example.com")))
        self.assertEqual(str(ctx.exception), "email-not-allowed")

    def test_key_rotation_refreshes_on_unknown_kid_with_rate_limit(self):
        fetch, clock = FakeCerts(["k1"]), Clock()
        v = verifier(fetch, clock)
        v.verify(sign(claims()))
        fetch.kids = ["k1", "k2"]
        clock.t += 1
        with self.assertRaises(cf_access.AccessDenied):  # refreshed less than 10 s ago
            v.verify(sign(claims(), kid="k2"))
        clock.t += 10
        v.verify(sign(claims(), kid="k2"))
        self.assertEqual(len(fetch.calls), 2)

    def test_fails_closed_without_keys_and_keeps_old_keys_on_errors(self):
        fetch, clock = FakeCerts(), Clock()
        fetch.fail = True
        v = verifier(fetch, clock)
        self.assertFalse(v.refresh(force=True))
        with self.assertRaises(cf_access.AccessDenied) as ctx:
            v.verify(sign(claims()))
        self.assertEqual(str(ctx.exception), "unknown-key")
        fetch.fail = False
        clock.t += 11
        v.verify(sign(claims()))
        fetch.fail = True
        clock.t += cf_access.KEY_TTL_S + 1  # stale keys: refresh fails, old keys still used
        v.verify(sign(claims(exp=clock.t + 600)))
        self.assertIn("network down", v.last_error)

    def test_token_from_header_or_cookie(self):
        v = verifier()
        self.assertEqual(v.token_from({"Cf-Access-Jwt-Assertion": " t1 "}), "t1")
        self.assertEqual(v.token_from({"Cookie": "a=1; CF_Authorization=t2; b=2"}), "t2")
        self.assertIsNone(v.token_from({"Cookie": "a=1"}))


class ServerAccessTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.v = verifier(clock=self.clock)
        self.server = cs.ControlServer(("127.0.0.1", 0), cs.Controller(), "t" * 16, access=self.v)
        self.server.start_loop()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def req(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(method, path, body=body, headers=headers or {})
        res = conn.getresponse()
        data = res.read()
        conn.close()
        return res.status, data

    def test_health_is_open_everything_else_needs_access(self):
        self.assertEqual(self.req("GET", "/api/v1/health")[0], 200)
        for method, path in (("GET", "/"), ("GET", "/api/v1/status"), ("GET", "/sw.js"), ("POST", "/api/v1/stop"),
                             ("POST", "/api/v1/session")):
            status, data = self.req(method, path, body=b"{}" if method == "POST" else None)
            self.assertEqual(status, 403, path)
            self.assertEqual(json.loads(data)["error"], "access-denied")

    def test_stop_with_access_needs_no_arming_token(self):
        token = sign(claims())
        status, data = self.req("POST", "/api/v1/stop", {"Cf-Access-Jwt-Assertion": token}, b"{}")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(data)["safety"]["latched"])
        status, _ = self.req("POST", "/api/v1/session", {"Cf-Access-Jwt-Assertion": token}, b"{}")
        self.assertEqual(status, 401, "Access alone does not arm; the token is still needed")
        status, _ = self.req("POST", "/api/v1/session",
                             {"Cookie": f"CF_Authorization={token}", "Authorization": "Bearer " + "t" * 16}, b"{}")
        self.assertEqual(status, 200)

    def test_websocket_upgrade_needs_access(self):
        key = base64.b64encode(b"0123456789abcdef").decode()
        ws = {"Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Key": key, "Sec-WebSocket-Version": "13"}
        self.assertEqual(self.req("GET", "/api/v1/ws", ws)[0], 403)
        sock = __import__("socket").create_connection(("127.0.0.1", self.port), timeout=5)
        lines = ["GET /api/v1/ws HTTP/1.1", f"Host: 127.0.0.1:{self.port}"] + [f"{k}: {v}" for k, v in ws.items()]
        lines.append(f"Cf-Access-Jwt-Assertion: {sign(claims())}")
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        self.assertIn(b"101", sock.recv(64))
        sock.close()

    def test_expired_token_refused(self):
        token = sign(claims())
        self.clock.t = NOW + 700
        self.assertEqual(self.req("GET", "/api/v1/status", {"Cf-Access-Jwt-Assertion": token})[0], 403)


class OptionTests(unittest.TestCase):
    def test_access_options_from_environment_and_pairing(self):
        import os
        old = dict(os.environ)
        try:
            os.environ.update({"TIRI_ACCESS_TEAM": "tiri-home", "TIRI_ACCESS_AUD": AUD, "TIRI_PUBLIC_URL": "https://tiri.example.com"})
            args = cs.build_parser().parse_args([])
            self.assertEqual((args.access_team, args.access_aud, args.public_url), ("tiri-home", AUD, "https://tiri.example.com"))
        finally:
            os.environ.clear()
            os.environ.update(old)
        with self.assertRaises(SystemExit):  # one without the other is a configuration mistake
            cs.build_access(SimpleNamespace(access_team="tiri-home", access_aud=None, access_emails=""))
        self.assertIsNone(cs.build_access(SimpleNamespace(access_team=None, access_aud=None, access_emails="")))


if __name__ == "__main__":
    unittest.main()
