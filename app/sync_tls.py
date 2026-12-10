"""Sync transport security (B4): a self-signed key made on main, pinned by the secondary device. Writer defaults, see docs/SYNC_DESIGN.md.

Instinct makes ONE key and certificate the first time the sync listener starts and never replaces them silently (a new key means every
device pairs again). The administrator reads the key fingerprint on main and types it once on the secondary device at pairing.
The device then accepts only a server whose certificate has that fingerprint. No host name or certificate authority is trusted.

Fingerprint = SHA-256 of the whole certificate (DER), lowercase hex. Shown as the first 128 bits in 8 groups of 4. A device accepts
a typed pin of 128 bits (32 hex digits) or the full 256 bits (64), separators ignored. Device side is standard library only.
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import ipaddress
import os
import re
import ssl

KEY_FILE = "sync_tls_key.pem"
CERT_FILE = "sync_tls_cert.pem"
VALID_YEARS = 10
_PIN = re.compile(r"^(?:[0-9a-f]{32}|[0-9a-f]{64})$")


def cert_fingerprint(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def normalize_pin(text) -> str | None:
    """The pin as 32 or 64 lowercase hex digits, or None when it is not one."""
    if not isinstance(text, str):
        return None
    cleaned = re.sub(r"[\s:.-]", "", text).lower()
    return cleaned if _PIN.match(cleaned) else None


def pin_matches(pin: str, der: bytes) -> bool:
    if not isinstance(pin, str) or not _PIN.match(pin) or not der:
        return False
    return hmac.compare_digest(cert_fingerprint(der)[:len(pin)], pin)


def display_fingerprint(der: bytes) -> str:
    fp = cert_fingerprint(der)[:32].upper()
    return "-".join(fp[i:i + 4] for i in range(0, 32, 4))


def cert_der(cert_path: str) -> bytes:
    with open(cert_path, encoding="ascii") as handle:
        return ssl.PEM_cert_to_DER_cert(handle.read())


def ensure_certificate(directory: str, host: str) -> tuple[str, str]:
    """(cert_path, key_path). Creates the pair when BOTH are missing. One missing file is an error: it is never repaired by
    making a new key, because that would silently end every pairing."""
    cert_path, key_path = os.path.join(directory, CERT_FILE), os.path.join(directory, KEY_FILE)
    have_cert, have_key = os.path.exists(cert_path), os.path.exists(key_path)
    if have_cert and have_key:
        return cert_path, key_path
    if have_cert or have_key:
        raise RuntimeError("sync TLS key and certificate must both exist or both be absent")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    os.makedirs(directory, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "hotel-hr-sync")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=365 * VALID_YEARS))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(host))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)      # owner only, never overwrites
    with os.fdopen(fd, "wb") as handle:
        handle.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    with open(cert_path, "wb") as handle:
        handle.write(cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path
