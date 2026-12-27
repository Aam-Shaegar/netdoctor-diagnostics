import itertools
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID

from common.files import protected

from . import SetupError


def chain(raw: bytes) -> list[x509.Certificate]:
    if len(raw) > 1_048_576 or b"PRIVATE KEY" in raw:
        raise SetupError("Нужна открытая цепочка PEM")
    certs = x509.load_pem_x509_certificates(raw)
    now = datetime.now(UTC)
    if (
        not certs
        or len(certs) > 16
        or any(not cert.not_valid_before_utc <= now < cert.not_valid_after_utc for cert in certs)
    ):
        raise SetupError("Проверьте время действия сертификатов")
    return certs


def anchor(raw: bytes) -> None:
    for cert in chain(raw):
        try:
            if cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                continue
        except x509.ExtensionNotFound:
            pass
        raise SetupError("Для PostgreSQL требуется сертификат центра сертификации")


def endpoint(host: str, raw: bytes, key: bytes) -> tuple[int, bytes]:
    certificates = chain(raw)
    leaf = certificates[0]
    for child, issuer in itertools.pairwise(certificates):
        child.verify_directly_issued_by(issuer)
    try:
        hosts = leaf.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        raise SetupError("Нет имени сервера в SAN") from None
    names = {host}
    if host.count(".") >= 2:
        names.add("*." + host.split(".", 1)[1])
    if not names.intersection(name.lower() for name in hosts):
        raise SetupError("Имя сервера отсутствует в сертификате")
    for item in leaf.extensions:
        if isinstance(item.value, x509.BasicConstraints) and item.value.ca:
            raise SetupError("Нужен конечный сертификат площадки")
        if (
            isinstance(item.value, x509.ExtendedKeyUsage)
            and ExtendedKeyUsageOID.SERVER_AUTH not in item.value
        ):
            raise SetupError("Сертификат не предназначен для веб-сервера")
    private = serialization.load_pem_private_key(key, password=None)
    if not (
        (isinstance(private, rsa.RSAPrivateKey) and private.key_size >= 2048)
        or (isinstance(private, ec.EllipticCurvePrivateKey) and private.key_size >= 256)
    ):
        raise SetupError("Требуется ключ сервера RSA или EC")
    if private.public_key() != leaf.public_key():
        raise SetupError("Проверьте соответствие сертификата и ключа сервера")
    days = (min(c.not_valid_after_utc for c in certificates) - datetime.now(UTC)) // timedelta(
        days=1
    )
    return days, leaf.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def public_file(source: Path) -> bytes:
    if source.is_symlink() or not source.is_file() or source.stat().st_size > 1_048_576:
        raise SetupError("Нужен небольшой обычный файл сертификата")
    return source.read_bytes()


def materials(folder: Path) -> dict[str, bytes]:
    result = {"db-ca": public_file(folder / "db-ca.pem")}
    for label in ("cabinet", "alpha", "beta"):
        result[label + ".crt"] = public_file(folder / (label + ".crt"))
        result[label + ".key"] = protected(folder / (label + ".key"), 65536)
    return result
