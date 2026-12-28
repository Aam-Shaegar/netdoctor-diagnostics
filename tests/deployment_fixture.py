from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from common.files import private
from deploy.company.plan import Deployment


def plan(port=5432):
    return {
        "format": "deployment.v1",
        "environment": "staging",
        "site": {
            "format": "site.v1",
            "organization": "north",
            "service": "https://care.example.org",
            "alpha": "https://a.example.org",
            "beta": "https://b.example.org",
        },
        "database": {"host": "db.example.org", "port": port},
        "administrator": "owner",
        "east": "2001:db8::1",
        "west": "2001:db8::2",
        "application": "registry.example.org/application@sha256:"
        + sha256(b"application").hexdigest(),
        "point": "registry.example.org/point@sha256:" + sha256(b"points").hexdigest(),
    }


def issuer():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "NetDoctor Test CA")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=90))
        .public_key(key.public_key())
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert, key


def pair(authority, host, days=40):
    ca, issuer_key = authority
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    now = datetime.now(UTC)
    leaf = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(ca.subject)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=3))
        .not_valid_after(now + timedelta(days=days))
        .public_key(key.public_key())
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(issuer_key, hashes.SHA256())
    )
    return (
        leaf.public_bytes(serialization.Encoding.PEM),
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )


def fixture(root: Path, port=5432):
    value = Deployment.model_validate(plan(port))
    config = root / "plan.json"
    private(config, value.model_dump_json(indent=2).encode())
    materials = root / "materials"
    ca = issuer()
    private(materials / "db-ca.pem", ca[0].public_bytes(serialization.Encoding.PEM))
    for node in ("cabinet", "alpha", "beta", "db"):
        cert, key = pair(ca, value.database.host if node == "db" else value.host(node))
        private(materials / (node + ".crt"), cert)
        private(materials / (node + ".key"), key)
    return config, materials, root / "kit"


def catalog(root: Path, channel="stable", *, pair=False):
    import json

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    directory = root / "catalog"
    public = root / "trust.hex"
    key = Ed25519PrivateKey.generate()
    private(public, key.public_key().public_bytes_raw().hex().encode())
    data = b"isolated test content"
    filename = "NetDoctor-0.2.0-windows-x86_64.exe"
    private(directory / filename, data)
    document = {
        "schema": "installer.v1",
        "publisher": "Test",
        "channel": channel,
        "version": "0.2.0",
        "artifacts": [
            {
                "file": filename,
                "target": "windows-x86_64",
                "size": len(data),
                "sha256": sha256(data).hexdigest(),
            }
        ],
    }
    if pair:
        other = b"isolated test content for second platform"
        filename = "NetDoctor-0.2.0-macos-aarch64.dmg"
        private(directory / filename, other)
        document["artifacts"].append(
            {
                "file": filename,
                "target": "macos-aarch64",
                "size": len(other),
                "sha256": sha256(other).hexdigest(),
            }
        )
    content = json.dumps(document).encode()
    private(directory / "catalog.json", content)
    private(directory / "catalog.sig", key.sign(content))
    return directory, public
