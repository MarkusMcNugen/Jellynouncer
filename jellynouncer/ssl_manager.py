#!/usr/bin/env python3
"""
SSL/TLS for the Jellynouncer web interface: the port and certificate files uvicorn serves it with, certificate
signing requests, and finding the private key an uploaded certificate was issued for.

The web interface serves HTTPS when config.json enables the ssl section (a PEM pair with an optional chain, or a
PFX bundle) or, when that is off, web_interface.ssl_enabled with its PEM certificate and key paths, which the
web interface's SSL settings write.

Author: Mark Newton
Project: Jellynouncer
Version: 1.0.0
License: MIT
"""

import ipaddress
import os
import ssl
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import aiosqlite
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

from .config_models import AppConfig
from .utils import get_logger

logger = get_logger("ssl_manager")

# TLS 1.2 cipher suites the web interface offers; TLS 1.3 uses OpenSSL's suites
TLS12_CIPHERS = "ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:DHE+CHACHA20:!aNULL:!MD5:!DSS"


def write_private(path: Path, data: bytes) -> None:
    """Writes a file that only its owner can read, as a private key needs."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as file:
        file.write(data)


def certificate_files(cert_type: str, cert_path: Optional[str], key_path: Optional[str],
                      chain_path: Optional[str], pfx_password: Optional[str],
                      work_dir: Optional[Path]) -> Tuple[str, str]:
    """
    The certificate file (followed by its chain) and the private key file uvicorn loads. A PEM pair without a
    chain is used where it is; a chain is joined to its certificate and a PFX bundle is unpacked into new files
    in work_dir, or in a new private directory when work_dir is None.

    Raises OSError for a file that cannot be read and ValueError for missing paths or an unreadable bundle.
    """
    if not cert_path:
        raise ValueError("no certificate path is set")
    if cert_type == "pfx":
        key, certificate, chain = pkcs12.load_key_and_certificates(
            Path(cert_path).read_bytes(), pfx_password.encode("utf-8") if pfx_password else None)
        if key is None or certificate is None:
            raise ValueError(f"{cert_path} does not hold both a certificate and its private key")
        directory = work_dir or Path(tempfile.mkdtemp(prefix="jellynouncer-tls-"))
        certfile, keyfile = directory / "certificate.pem", directory / "key.pem"
        certfile.write_bytes(b"".join(part.public_bytes(serialization.Encoding.PEM)
                                      for part in [certificate, *(chain or [])]))
        write_private(keyfile, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                 serialization.NoEncryption()))
        return str(certfile), str(keyfile)
    if not key_path:
        raise ValueError("no private key path is set")
    if not chain_path:
        return cert_path, key_path
    directory = work_dir or Path(tempfile.mkdtemp(prefix="jellynouncer-tls-"))
    certfile = directory / "fullchain.pem"
    certfile.write_bytes(Path(cert_path).read_bytes().rstrip() + b"\n" + Path(chain_path).read_bytes())
    return str(certfile), key_path


def web_listener(config: AppConfig, work_dir: Optional[Path] = None) -> Dict[str, Any]:
    """
    The uvicorn.run arguments for the web interface's listener: the HTTPS port with the certificate and key files
    when HTTPS is configured, else the HTTP port. The ssl section applies when enabled, otherwise web_interface's
    ssl_* fields. When the certificate and key cannot be loaded together the error is logged and the web interface
    listens over HTTP, so it stays reachable to correct them.
    """
    http = {"port": config.web_interface.port}
    if config.ssl.enabled:
        source = config.ssl
        files = (source.cert_type, source.cert_path, source.key_path, source.chain_path, source.pfx_password)
        port = source.port
    elif config.web_interface.ssl_enabled:
        files = ("pem", config.web_interface.ssl_cert_path, config.web_interface.ssl_key_path, None, None)
        port = config.web_interface.ssl_port
    else:
        return http
    try:
        certfile, keyfile = certificate_files(*files, work_dir=work_dir)
        ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(certfile, keyfile)
    except (OSError, ValueError) as error:
        logger.error(f"HTTPS is on but its certificate and key could not be loaded ({error}); the web interface "
                     f"listens over HTTP on port {http['port']}")
        return http
    return {"port": port, "ssl_certfile": certfile, "ssl_keyfile": keyfile, "ssl_ciphers": TLS12_CIPHERS}


def public_key_bytes(key) -> bytes:
    return key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def key_for_certificate(certificate_pem: bytes, key_paths: Iterable[str]) -> Optional[str]:
    """The first of key_paths holding the unencrypted PEM private key a certificate was issued for, or None. Paths
    that cannot be read or hold no such key are passed over."""
    wanted = public_key_bytes(x509.load_pem_x509_certificate(certificate_pem).public_key())
    for key_path in key_paths:
        try:
            key = serialization.load_pem_private_key(Path(key_path).read_bytes(), password=None)
        except (OSError, ValueError, TypeError):
            continue
        if public_key_bytes(key.public_key()) == wanted:
            return key_path
    return None


class SSLManager:
    """
    Certificate signing requests for the web interface. Each request's private key is kept, readable only by its
    owner, in cert_dir and listed in the csr_requests table, so the certificate a CA signs for it can be matched
    to it when uploaded.
    """

    def __init__(self, db_path: str = "data/web_interface.db", cert_dir: Path = Path("data/ssl")):
        self.db_path = db_path
        self.cert_dir = cert_dir

    async def initialize(self):
        """Creates the csr_requests table and the certificate directory."""
        self.cert_dir.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS csr_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    common_name TEXT NOT NULL,
                    organization TEXT,
                    organizational_unit TEXT,
                    locality TEXT,
                    state TEXT,
                    country TEXT,
                    email TEXT,
                    key_size INTEGER DEFAULT 2048,
                    csr_path TEXT,
                    key_path TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.commit()

    @staticmethod
    def generate_private_key(key_size: int = 2048) -> rsa.RSAPrivateKey:
        """Generate a new RSA private key"""
        return rsa.generate_private_key(public_exponent=65537, key_size=key_size)

    @staticmethod
    def generate_csr(
        private_key: rsa.RSAPrivateKey,
        common_name: str,
        organization: Optional[str] = None,
        organizational_unit: Optional[str] = None,
        locality: Optional[str] = None,
        state: Optional[str] = None,
        country: Optional[str] = None,
        email: Optional[str] = None,
        san_list: Optional[List[str]] = None
    ) -> x509.CertificateSigningRequest:
        """
        Generate a Certificate Signing Request (CSR)

        Args:
            private_key: The private key to use
            common_name: The domain name (CN)
            organization: Organization name (O)
            organizational_unit: Department (OU)
            locality: City (L)
            state: State or Province (ST)
            country: Country code (C) - must be 2 letters
            email: Email address
            san_list: List of Subject Alternative Names

        Returns:
            The generated CSR
        """
        subject_components = [x509.NameAttribute(NameOID.COMMON_NAME, common_name)]
        if organization:
            subject_components.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, organization))
        if organizational_unit:
            subject_components.append(x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, organizational_unit))
        if locality:
            subject_components.append(x509.NameAttribute(NameOID.LOCALITY_NAME, locality))
        if state:
            subject_components.append(x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, state))
        if country and len(country) == 2:
            subject_components.append(x509.NameAttribute(NameOID.COUNTRY_NAME, country.upper()))
        if email:
            subject_components.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, email))

        builder = x509.CertificateSigningRequestBuilder().subject_name(x509.Name(subject_components))

        if san_list:
            san_names = []
            for san in san_list:
                if san.startswith("*."):
                    san_names.append(x509.DNSName(san))
                elif "@" in san:
                    san_names.append(x509.RFC822Name(san))
                elif san.replace(".", "").isdigit():
                    san_names.append(x509.IPAddress(ipaddress.ip_address(san)))
                else:
                    san_names.append(x509.DNSName(san))
            if san_names:
                builder = builder.add_extension(x509.SubjectAlternativeName(san_names), critical=False)

        return builder.sign(private_key, hashes.SHA256())

    async def create_csr_request(
        self,
        common_name: str,
        organization: Optional[str] = None,
        organizational_unit: Optional[str] = None,
        locality: Optional[str] = None,
        state: Optional[str] = None,
        country: Optional[str] = None,
        email: Optional[str] = None,
        key_size: int = 2048,
        san_list: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Creates a CSR with a new private key, saves both in cert_dir (the key readable only by its owner) and
        records the request.

        Returns:
            csr_id, csr_path, key_path and csr_content (the CSR in PEM)
        """
        private_key = self.generate_private_key(key_size)
        csr = self.generate_csr(private_key, common_name, organization, organizational_unit, locality, state,
                                country, email, san_list)

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        safe_cn = common_name.replace("*", "wildcard").replace(".", "_")
        csr_path = self.cert_dir / f"csr_{safe_cn}_{timestamp}.pem"
        key_path = self.cert_dir / f"key_{safe_cn}_{timestamp}.pem"

        csr_pem = csr.public_bytes(serialization.Encoding.PEM)
        csr_path.write_bytes(csr_pem)
        write_private(key_path, private_key.private_bytes(serialization.Encoding.PEM,
                                                          serialization.PrivateFormat.PKCS8,
                                                          serialization.NoEncryption()))

        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("""
                INSERT INTO csr_requests
                (common_name, organization, organizational_unit, locality,
                 state, country, email, key_size, csr_path, key_path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (common_name, organization, organizational_unit, locality,
                  state, country, email, key_size, str(csr_path), str(key_path)))
            await db.commit()
            csr_id = cursor.lastrowid

        logger.info(f"Created CSR for {common_name}")
        return {"csr_id": csr_id, "csr_path": str(csr_path), "key_path": str(key_path),
                "csr_content": csr_pem.decode("ascii")}

    async def csr_key_paths(self) -> List[str]:
        """The private key paths of the recorded signing requests, newest first."""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("SELECT key_path FROM csr_requests WHERE key_path IS NOT NULL ORDER BY id DESC")
            return [row[0] for row in await cursor.fetchall()]
