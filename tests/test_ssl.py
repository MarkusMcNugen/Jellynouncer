"""The web interface serves HTTPS from the certificate config.json names: uvicorn gets certificate and key files for
a PEM pair, a PEM pair with a chain, or a PFX bundle, and the web interface stays on HTTP when they cannot be
loaded. A signing request keeps a usable key, and an uploaded certificate selects the key it was issued for."""
import io
import os
import ssl
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from fastapi import HTTPException, UploadFile

from jellynouncer import web_api
from jellynouncer.config_models import SSLConfig, WebInterfaceConfig
from jellynouncer.ssl_manager import SSLManager, web_listener


def name(common_name):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def issue(public_key, subject, issuer_key, issuer):
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(public_key)
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30)).sign(issuer_key, hashes.SHA256()))


def pem(certificate):
    return certificate.public_bytes(serialization.Encoding.PEM)


def key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def new_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def chain():
    """A CA, and a server certificate the CA issued, with their keys."""
    ca_key, server_key = new_key(), new_key()
    ca = issue(ca_key.public_key(), name("Test CA"), ca_key, name("Test CA"))
    server = issue(server_key.public_key(), name("jellynouncer.test"), ca_key, name("Test CA"))
    return SimpleNamespace(ca=ca, ca_key=ca_key, server=server, server_key=server_key)


@pytest.fixture
def pem_files(tmp_path, chain):
    cert, key, ca = tmp_path / "cert.pem", tmp_path / "key.pem", tmp_path / "chain.pem"
    cert.write_bytes(pem(chain.server))
    key.write_bytes(key_pem(chain.server_key))
    ca.write_bytes(pem(chain.ca))
    return SimpleNamespace(cert=str(cert), key=str(key), chain=str(ca))


@pytest.fixture
def work_dir(tmp_path):
    directory = tmp_path / "work"
    directory.mkdir()
    return directory


def settings(ssl_section=None, **web_interface):
    return SimpleNamespace(ssl=ssl_section or SSLConfig(), web_interface=WebInterfaceConfig(**web_interface))


def served_certificates(listener):
    with open(listener["ssl_certfile"], "rb") as served:
        return x509.load_pem_x509_certificates(served.read())


def test_the_web_interface_pem_pair_serves_https_on_its_port(pem_files):
    listener = web_listener(settings(ssl_enabled=True, ssl_cert_path=pem_files.cert, ssl_key_path=pem_files.key,
                                     ssl_port=9443))

    assert (listener["port"], listener["ssl_certfile"], listener["ssl_keyfile"]) == (
        9443, pem_files.cert, pem_files.key)


def test_uvicorn_loads_the_listener_files_into_a_tls_context(pem_files):
    async def app(scope, receive, send):
        raise AssertionError("not called")

    listener = web_listener(settings(ssl_enabled=True, ssl_cert_path=pem_files.cert, ssl_key_path=pem_files.key))
    config = uvicorn.Config(app, log_config=None, ws="none", **listener)
    config.load()

    assert isinstance(config.ssl, ssl.SSLContext)


def test_the_ssl_section_serves_its_certificate_followed_by_its_chain(pem_files, work_dir, chain):
    section = SSLConfig(enabled=True, cert_type="pem", cert_path=pem_files.cert, key_path=pem_files.key,
                        chain_path=pem_files.chain, port=9444)

    listener = web_listener(settings(section), work_dir=work_dir)

    assert listener["port"] == 9444
    assert served_certificates(listener) == [chain.server, chain.ca]


def test_a_pfx_bundle_is_unpacked_for_uvicorn(tmp_path, work_dir, chain):
    bundle = tmp_path / "bundle.pfx"
    bundle.write_bytes(pkcs12.serialize_key_and_certificates(
        b"server", chain.server_key, chain.server, [chain.ca], serialization.BestAvailableEncryption(b"bundle-pass")))
    section = SSLConfig(enabled=True, cert_type="pfx", cert_path=str(bundle), pfx_password="bundle-pass")

    listener = web_listener(settings(section), work_dir=work_dir)

    with open(listener["ssl_keyfile"], "rb") as served_key:
        key = serialization.load_pem_private_key(served_key.read(), password=None)
    assert served_certificates(listener) == [chain.server, chain.ca]
    assert key.private_numbers() == chain.server_key.private_numbers()


@pytest.mark.parametrize("fault", ["missing certificate", "key of another certificate", "no key path"])
def test_https_that_cannot_be_loaded_leaves_the_web_interface_on_http(tmp_path, pem_files, fault):
    other_key = tmp_path / "other.key"
    other_key.write_bytes(key_pem(new_key()))
    cert_path, key_path = {
        "missing certificate": (str(tmp_path / "missing.pem"), pem_files.key),
        "key of another certificate": (pem_files.cert, str(other_key)),
        "no key path": (pem_files.cert, None),
    }[fault]

    listener = web_listener(settings(ssl_enabled=True, ssl_cert_path=cert_path, ssl_key_path=key_path, port=1985))

    assert listener == {"port": 1985}


@pytest.fixture
async def manager(tmp_path):
    ssl_manager = SSLManager(str(tmp_path / "web.db"), cert_dir=tmp_path / "ssl")
    await ssl_manager.initialize()
    return ssl_manager


async def test_the_csr_endpoint_returns_the_request_and_an_unencrypted_key(manager, monkeypatch):
    monkeypatch.setattr(web_api, "web_service", SimpleNamespace(ssl_manager=manager))

    response = await web_api.generate_csr_endpoint({"commonName": "jellynouncer.test"}, current_user=None)

    request = x509.load_pem_x509_csr(response["csr"].encode())
    with open(response["private_key_path"], "rb") as stored:
        key = serialization.load_pem_private_key(stored.read(), password=None)
    assert request.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value == "jellynouncer.test"
    assert key.public_key().public_numbers() == request.public_key().public_numbers()
    if os.name == "posix":
        assert os.stat(response["private_key_path"]).st_mode & 0o777 == 0o600


async def test_an_uploaded_certificate_selects_the_key_of_its_signing_request(manager, monkeypatch, tmp_path, chain):
    request = await manager.create_csr_request("jellynouncer.test")
    csr = x509.load_pem_x509_csr(request["csr_content"].encode())
    signed = pem(issue(csr.public_key(), csr.subject, chain.ca_key, chain.ca.subject))
    updates = []

    async def update_config(section, key, value):
        updates.append((section, key, value))

    monkeypatch.setattr(web_api, "web_service", SimpleNamespace(
        config=SimpleNamespace(server=SimpleNamespace(data_dir=str(tmp_path)),
                               web_interface=SimpleNamespace(ssl_key_path=None)),
        ssl_manager=manager, update_config=update_config))

    response = await web_api.upload_ssl_file(file=UploadFile(io.BytesIO(signed), filename="signed.crt"),
                                             type="cert", current_user=None)

    assert response["key_path"] == request["key_path"]
    assert updates == [("web_interface", "ssl_cert_path", response["path"]),
                       ("web_interface", "ssl_key_path", request["key_path"])]


@pytest.mark.parametrize("kind", ["cert", "key"])
async def test_an_upload_that_is_not_pem_is_refused(monkeypatch, tmp_path, kind):
    monkeypatch.setattr(web_api, "web_service", SimpleNamespace(
        config=SimpleNamespace(server=SimpleNamespace(data_dir=str(tmp_path)))))

    with pytest.raises(HTTPException) as refused:
        await web_api.upload_ssl_file(file=UploadFile(io.BytesIO(b"not pem"), filename="upload"), type=kind,
                                      current_user=None)

    assert refused.value.status_code == 400
