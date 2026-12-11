"""The apps must cope with a server that leaves out its intermediate certificate (as browsers do),
without ever trusting a certificate that does not chain to a shipped root."""
import http.server
import shutil
import ssl
import subprocess
import threading

import pytest

from fm.lite import data

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs the openssl CLI")


def _sh(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def _pki(d, aia_url, self_signed_intermediate=False):
    """root -> intermediate -> leaf(localhost); the leaf points at aia_url for its issuer."""
    _sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "root.key", "-out", "root.pem",
        "-days", "2", "-subj", "/CN=Test Root", "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign", cwd=d)
    (d / "int.ext").write_text("basicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign,cRLSign\n"
                               "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n")
    _sh("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", "int.key", "-out", "int.csr",
        "-subj", "/CN=Test Intermediate", cwd=d)
    if self_signed_intermediate:   # an attacker's "intermediate": signs itself, not issued by the root
        _sh("openssl", "x509", "-req", "-in", "int.csr", "-signkey", "int.key", "-out", "int.pem", "-days", "2",
            "-extfile", "int.ext", cwd=d)
    else:
        _sh("openssl", "x509", "-req", "-in", "int.csr", "-CA", "root.pem", "-CAkey", "root.key",
            "-CAcreateserial", "-out", "int.pem", "-days", "2", "-extfile", "int.ext", cwd=d)
    (d / "leaf.ext").write_text(f"subjectAltName=DNS:localhost\nauthorityInfoAccess=caIssuers;URI:{aia_url}\n"
                                "extendedKeyUsage=serverAuth\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                                "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n")
    _sh("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", "leaf.key", "-out", "leaf.csr",
        "-subj", "/CN=localhost", cwd=d)
    _sh("openssl", "x509", "-req", "-in", "leaf.csr", "-CA", "int.pem", "-CAkey", "int.key", "-CAcreateserial",
        "-out", "leaf.pem", "-days", "2", "-extfile", "leaf.ext", cwd=d)
    _sh("openssl", "x509", "-in", "int.pem", "-outform", "der", "-out", "int.der", cwd=d)


def _serve(handler_cls, ssl_ctx=None):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    srv.handle_error = lambda *a: None   # refused handshakes are expected in these tests
    if ssl_ctx:
        srv.socket = ssl_ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def servers(tmp_path, monkeypatch):
    def make(self_signed_intermediate=False):
        d = tmp_path / ("bad" if self_signed_intermediate else "good")
        d.mkdir()
        int_der = {}

        class AIA(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(int_der["b"])

            def log_message(self, *a):
                pass

        aia = _serve(AIA)
        _pki(d, f"http://127.0.0.1:{aia.server_address[1]}/int.crt", self_signed_intermediate)
        int_der["b"] = (d / "int.der").read_bytes()

        class Data(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(b"Div,Date\n" * 50)

            def log_message(self, *a):
                pass

        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(d / "leaf.pem", d / "leaf.key")   # leaf only: the intermediate is left out
        https = _serve(Data, ctx)
        cache = d / "cache"; cache.mkdir()
        monkeypatch.setattr(data, "default_cache_dir", lambda: cache)
        monkeypatch.setattr(data.sys, "platform", "linux")      # skip truststore: test the in-app path
        import certifi
        monkeypatch.setattr(certifi, "where", lambda: str(d / "root.pem"))
        return f"https://localhost:{https.server_address[1]}/fixtures.csv", cache
    return make


def test_missing_intermediate_is_fetched_and_chain_still_verified(servers):
    url, cache = servers()
    assert data._download(url).startswith(b"Div,Date")
    assert "BEGIN CERTIFICATE" in (cache / "intermediates.pem").read_text()
    assert data._download(url).startswith(b"Div,Date")   # second time: learned intermediate, no refetch


def test_self_signed_download_is_never_trusted(servers):
    url, cache = servers(self_signed_intermediate=True)
    with pytest.raises(Exception) as e:
        data._download(url)
    assert data._is_cert_error(e.value)
    assert not (cache / "intermediates.pem").exists()
