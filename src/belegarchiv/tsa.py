"""RFC 3161 time-stamp protocol: request, HTTP transport and full response validation.

GeBüV Art. 9 requires that for changeable storage media "der Zeitpunkt der
Speicherung unverfälschbar nachweisbar" is. A token from an independent time
stamping authority (TSA) proves that a given hash existed at the TSA's time
(``genTime``). This module talks to one TSA at a time and decides whether a
response is acceptable; ``timestamps.py`` decides *what* to stamp and stores
and logs the result.

Library choice: requests and responses are encoded/decoded with ``asn1crypto``
(lenient BER parser) and all cryptography (signatures, certificate checks) is
done with ``cryptography``. ``rfc3161-client`` was evaluated first but its
strict DER parser rejects the real responses of DigiCert and Sectigo (their
``SignedData.certificates`` SET is not in DER sort order), so it cannot be used.

Acceptance checks of ``verify_response`` (all must pass):

1. PKIStatus is ``granted`` and a token is present;
2. the token is CMS SignedData with eContentType id-ct-TSTInfo;
3. the message imprint equals the hash of our data (SHA-256/384/512);
4. the nonce equals the request nonce (when verifying a fresh response);
5. exactly one SignerInfo; signed attributes contain the right content type,
   a message digest equal to the hash of the TSTInfo, and an ESS
   signing-certificate(-v2) attribute that names the signer certificate;
6. the signature over the signed attributes verifies with the signer's key;
7. the signer certificate has a critical EKU with id-kp-timeStamping;
8. the certificate path signer -> ... -> one of the *pinned* anchors verifies
   signature by signature, every issuer is a CA, and every certificate is
   valid at ``genTime``.

Revocation (CRL/OCSP) is not checked; see docs/Architektur.md.
"""

from __future__ import annotations

import hashlib
import secrets
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from asn1crypto import cms, core, tsp
from asn1crypto import x509 as asn1_x509
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID

from . import __version__, config
from .errors import TokenInvalidError, TsaUnreachableError
from .tsa_roots import fingerprint

# A real response is a few KB (DigiCert ~6 KB); anything huge is refused.
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_CHAIN_DEPTH = 8
TSQ_CONTENT_TYPE = "application/timestamp-query"

_HASHES: dict[str, Callable[[], hashes.HashAlgorithm]] = {
    "sha256": hashes.SHA256,
    "sha384": hashes.SHA384,
    "sha512": hashes.SHA512,
}

# post(url, body, timeout_s) -> response body. Injectable for tests.
Transport = Callable[[str, bytes, float], bytes]


@dataclass(frozen=True)
class TimestampRequest:
    """A DER-encoded TimeStampReq plus what we need to check the answer."""

    der: bytes
    nonce: int
    digest: bytes  # SHA-256 of the stamped data


@dataclass(frozen=True)
class VerifiedToken:
    """Facts from a response that passed every check of ``verify_response``."""

    gen_time: datetime
    serial: int
    policy: str
    nonce: int | None
    hash_algorithm: str
    chain: tuple[x509.Certificate, ...]  # signer, intermediates..., pinned anchor
    tsr: bytes

    @property
    def signer(self) -> x509.Certificate:
        return self.chain[0]

    @property
    def anchor(self) -> x509.Certificate:
        return self.chain[-1]

    @property
    def gen_time_str(self) -> str:
        """genTime as ISO-8601 UTC with ``Z`` (microseconds only if present)."""
        text = self.gen_time.astimezone(UTC).isoformat()
        return text.replace("+00:00", "Z")


def build_request(data: bytes, nonce: int | None = None) -> TimestampRequest:
    """TimeStampReq for SHA-256(data) with a random 64-bit nonce and certReq=true.

    The nonce ties the answer to this request (no replay of an old token);
    certReq makes the TSA embed its certificates so the token can be verified
    later without contacting anyone.
    """
    digest = hashlib.sha256(data).digest()
    if nonce is None:
        nonce = secrets.randbits(64) | 1  # positive, never 0
    req = tsp.TimeStampReq(
        {
            "version": "v1",
            "message_imprint": {
                "hash_algorithm": {"algorithm": "sha256"},
                "hashed_message": digest,
            },
            "nonce": nonce,
            "cert_req": True,
        }
    )
    return TimestampRequest(der=req.dump(), nonce=nonce, digest=digest)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # A redirect would turn our POST into a GET; a TSA that redirects is
    # misconfigured, so fail clearly instead of following it.
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def http_post(url: str, body: bytes, timeout: float) -> bytes:
    """POST a TimeStampReq; raise ``TsaUnreachableError`` on any network/HTTP problem."""
    if config.network_disabled():
        raise TsaUnreachableError("Offline-Modus aktiv (BELEGARCHIV_OFFLINE); keine Netzwerkanfrage gesendet.")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": TSQ_CONTENT_TYPE,
            "Accept": "application/timestamp-reply",
            # Generic client name only; no user or company data is sent.
            "User-Agent": f"Belegarchiv/{__version__}",
        },
    )
    try:
        with _opener.open(request, timeout=timeout) as resp:
            if resp.status != 200:
                raise TsaUnreachableError(f"HTTP-Status {resp.status} von {url}.")
            data = resp.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise TsaUnreachableError(f"HTTP-Fehler {exc.code} von {url}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise TsaUnreachableError(f"{url} nicht erreichbar: {reason}") from None
    if len(data) > MAX_RESPONSE_BYTES:
        raise TokenInvalidError(f"Antwort von {url} ist unplausibel gross.")
    return data


class _TimeStampResp(core.Sequence):
    # RFC 3161 TimeStampResp. asn1crypto's own class declares the token as
    # mandatory, so a rejection (status only, no token) would be reported as
    # a parse error instead of with the TSA's status text.
    _fields = [
        ("status", tsp.PKIStatusInfo),
        ("time_stamp_token", cms.ContentInfo, {"optional": True}),
    ]


def _fail(message: str) -> TokenInvalidError:
    return TokenInvalidError(message)


def _load_der_certs(sd: cms.SignedData) -> list[x509.Certificate]:
    certs = []
    for choice in sd["certificates"] or []:
        if choice.name != "certificate":
            continue  # attribute/other certificate formats are irrelevant here
        certs.append(x509.load_der_x509_certificate(choice.chosen.dump()))
    return certs


def _octets(value: core.OctetString) -> bytes:
    # Works for primitive and (BER) constructed OCTET STRINGs.
    return bytes(value)


def _find_signer(sid: cms.SignerIdentifier, certs: Iterable[x509.Certificate]) -> x509.Certificate | None:
    for cert in certs:
        parsed = asn1_x509.Certificate.load(cert.public_bytes(serialization.Encoding.DER))
        if sid.name == "issuer_and_serial_number":
            ias = sid.chosen
            if parsed.issuer == ias["issuer"] and parsed.serial_number == ias["serial_number"].native:
                return cert
        elif sid.name == "subject_key_identifier":
            if parsed.key_identifier == sid.chosen.native:
                return cert
    return None


def _signed_attrs(si: cms.SignerInfo) -> dict[str, core.Asn1Value]:
    attrs: dict[str, core.Asn1Value] = {}
    for attr in si["signed_attrs"]:
        name = attr["type"].native
        if name in attrs or len(attr["values"]) != 1:
            raise _fail(f"Signiertes Attribut {name} ist mehrfach vorhanden.")
        attrs[name] = attr["values"][0]
    return attrs


def _check_ess(attrs: dict[str, core.Asn1Value], signer: x509.Certificate) -> None:
    # RFC 3161 / RFC 5035: the signing-certificate attribute binds the
    # signature to one specific certificate (no substitution of another cert
    # with the same key or name).
    der = signer.public_bytes(serialization.Encoding.DER)
    if "signing_certificate_v2" in attrs:
        first = attrs["signing_certificate_v2"]["certs"][0]
        alg = first["hash_algorithm"]["algorithm"].native
        if alg not in _HASHES:
            raise _fail(f"Nicht unterstützter Hash im ESS-Attribut: {alg}.")
        if hashlib.new(alg, der).digest() != first["cert_hash"].native:
            raise _fail("ESS-Attribut (signing-certificate-v2) verweist nicht auf das Signaturzertifikat.")
    elif "signing_certificate" in attrs:
        first = attrs["signing_certificate"]["certs"][0]
        if hashlib.sha1(der).digest() != first["cert_hash"].native:
            raise _fail("ESS-Attribut (signing-certificate) verweist nicht auf das Signaturzertifikat.")
    else:
        raise _fail("Signaturzertifikat ist nicht per ESS-Attribut gebunden (RFC 3161 verlangt es).")


def _verify_signature(si: cms.SignerInfo, signer: x509.Certificate, digest_alg: str) -> None:
    # The signature covers the DER encoding of the signed attributes as a
    # SET OF (tag 0x31) instead of the [0] IMPLICIT tag used on the wire.
    raw = si["signed_attrs"].dump()
    signed = b"\x31" + raw[1:]
    signature = si["signature"].native
    hash_alg = _HASHES[digest_alg]()
    sig_algo = si["signature_algorithm"].signature_algo
    key = signer.public_key()
    try:
        if isinstance(key, rsa.RSAPublicKey) and sig_algo == "rsassa_pkcs1v15":
            key.verify(signature, signed, padding.PKCS1v15(), hash_alg)
        elif isinstance(key, rsa.RSAPublicKey) and sig_algo == "rsassa_pss":
            params = si["signature_algorithm"]["parameters"]
            pss_hash = _HASHES[params["hash_algorithm"]["algorithm"].native]()
            mgf_hash = _HASHES[params["mask_gen_algorithm"]["parameters"]["algorithm"].native]()
            pad = padding.PSS(mgf=padding.MGF1(mgf_hash), salt_length=params["salt_length"].native)
            key.verify(signature, signed, pad, pss_hash)
        elif isinstance(key, ec.EllipticCurvePublicKey) and sig_algo == "ecdsa":
            key.verify(signature, signed, ec.ECDSA(hash_alg))
        else:
            raise _fail(f"Nicht unterstütztes Signaturverfahren: {sig_algo}.")
    except InvalidSignature:
        raise _fail("Signatur des Zeitstempels ist ungültig.") from None
    except (KeyError, ValueError, UnsupportedAlgorithm) as exc:
        raise _fail(f"Signatur des Zeitstempels kann nicht geprüft werden: {exc}") from None


def _check_validity(cert: x509.Certificate, at: datetime) -> None:
    if not (cert.not_valid_before_utc <= at <= cert.not_valid_after_utc):
        raise _fail(
            f"Zertifikat '{cert.subject.rfc4514_string()}' war zum Zeitpunkt {at.isoformat()} nicht gültig."
        )


def _check_issuer_is_ca(cert: x509.Certificate) -> None:
    try:
        bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    except x509.ExtensionNotFound:
        raise _fail(f"Zertifikat '{cert.subject.rfc4514_string()}' ist keine Zertifizierungsstelle.") from None
    if not bc.ca:
        raise _fail(f"Zertifikat '{cert.subject.rfc4514_string()}' ist keine Zertifizierungsstelle.")
    try:
        ku = cert.extensions.get_extension_for_class(x509.KeyUsage).value
    except x509.ExtensionNotFound:
        return
    if not ku.key_cert_sign:
        raise _fail(f"Zertifikat '{cert.subject.rfc4514_string()}' darf keine Zertifikate signieren.")


def _check_tsa_leaf(cert: x509.Certificate) -> None:
    # RFC 3161 2.3: the TSA certificate MUST have a critical extended key usage
    # extension with id-kp-timeStamping.
    try:
        eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage)
    except x509.ExtensionNotFound:
        raise _fail("Signaturzertifikat ist kein Zeitstempel-Zertifikat (EKU fehlt).") from None
    if not eku.critical or ExtendedKeyUsageOID.TIME_STAMPING not in eku.value:
        raise _fail("Signaturzertifikat ist kein Zeitstempel-Zertifikat (EKU timeStamping fehlt oder nicht kritisch).")


def build_chain(
    signer: x509.Certificate,
    pool: Sequence[x509.Certificate],
    anchors: Sequence[x509.Certificate],
    at: datetime,
) -> tuple[x509.Certificate, ...]:
    """Certificate path from ``signer`` to one of ``anchors``, checked at time ``at``.

    ``pool`` are untrusted helper certificates (embedded in the token or stored
    under ``tsa-certs``). Only the anchors are trusted; every link is verified
    cryptographically, so a forged intermediate in the pool cannot help.
    """
    if not anchors:
        raise _fail("Für diese TSA ist kein Stammzertifikat (Vertrauensanker) hinterlegt.")
    anchor_fps = {fingerprint(a) for a in anchors}
    chain = [signer]
    current = signer
    for _ in range(MAX_CHAIN_DEPTH):
        if fingerprint(current) in anchor_fps:
            break
        # Anchors first: a cross-signed copy of the root in the pool must not
        # lead the path away from the pinned self-signed root.
        candidates = [c for c in anchors if c.subject == current.issuer]
        candidates += [c for c in pool if c.subject == current.issuer and fingerprint(c) != fingerprint(current)]
        issuer = None
        for cand in candidates:
            try:
                current.verify_directly_issued_by(cand)
            except (InvalidSignature, ValueError, TypeError, UnsupportedAlgorithm):
                continue
            issuer = cand
            break
        if issuer is None:
            raise _fail(
                "Zertifikatskette endet nicht bei einem hinterlegten Stammzertifikat "
                f"(kein gültiger Aussteller für '{current.subject.rfc4514_string()}')."
            )
        if any(fingerprint(issuer) == fingerprint(c) for c in chain):
            raise _fail("Zertifikatskette enthält eine Schleife.")
        _check_issuer_is_ca(issuer)
        chain.append(issuer)
        current = issuer
    else:
        raise _fail("Zertifikatskette ist zu lang.")
    for cert in chain:
        _check_validity(cert, at)
    return tuple(chain)


def verify_response(
    tsr: bytes,
    data: bytes,
    anchors: Sequence[x509.Certificate],
    *,
    nonce: int | None = None,
    extra_certs: Sequence[x509.Certificate] = (),
) -> VerifiedToken:
    """Fully validate a DER TimeStampResp for ``data``; raise ``TokenInvalidError`` otherwise.

    ``nonce`` is checked when given (fresh responses); stored tokens are
    re-verified without it. ``extra_certs`` supplements the certificates
    embedded in the token (e.g. from ``tsa-certs/<key>/chain.pem``).
    """
    try:
        resp = _TimeStampResp.load(tsr)
        status = resp["status"]["status"].native
        if status != "granted":
            texts = resp["status"]["status_string"].native or []
            fail_info = resp["status"]["fail_info"].native
            detail = "; ".join(str(t) for t in texts) or (", ".join(sorted(fail_info)) if fail_info else "")
            raise _fail(f"TSA hat die Anfrage nicht gewährt (Status '{status}'{': ' + detail if detail else ''}).")
        token = resp["time_stamp_token"]
        if not isinstance(token, cms.ContentInfo) or not token.contents or token["content_type"].native != "signed_data":
            raise _fail("Antwort enthält keinen signierten Zeitstempel.")
        sd = token["content"]
        encap = sd["encap_content_info"]
        if encap["content_type"].native != "tst_info":
            raise _fail("Zeitstempel enthält keine TSTInfo-Struktur.")
        econtent = _octets(encap["content"])
        tst = tsp.TSTInfo.load(econtent)
        imprint = tst["message_imprint"]
        imprint_alg = imprint["hash_algorithm"]["algorithm"].native
        imprint_value = imprint["hashed_message"].native
        gen_time = tst["gen_time"].native
        serial = tst["serial_number"].native
        token_nonce = tst["nonce"].native
        policy = tst["policy"].dotted
        embedded = _load_der_certs(sd)
        signer_infos = list(sd["signer_infos"])
    except TokenInvalidError:
        raise
    except Exception as exc:  # asn1crypto raises ValueError/TypeError/KeyError...
        raise _fail(f"Antwort ist kein gültiger RFC-3161-Zeitstempel ({type(exc).__name__}: {exc}).") from None

    # 3. message imprint = hash of exactly our data
    if imprint_alg not in _HASHES:
        raise _fail(f"Nicht unterstützter Hash-Algorithmus im Zeitstempel: {imprint_alg}.")
    if hashlib.new(imprint_alg, data).digest() != imprint_value:
        raise _fail("Zeitstempel gehört nicht zu diesen Daten (Hash/Message-Imprint stimmt nicht).")
    # 4. nonce (replay protection for fresh responses)
    if nonce is not None and token_nonce != nonce:
        raise _fail("Nonce der Antwort stimmt nicht mit der Anfrage überein (mögliche Wiederholung).")
    if not isinstance(gen_time, datetime) or gen_time.tzinfo is None:
        raise _fail("genTime des Zeitstempels ist ungültig.")
    gen_time = gen_time.astimezone(UTC)

    # 5. exactly one signer and its signed attributes
    if len(signer_infos) != 1:
        raise _fail(f"Zeitstempel hat {len(signer_infos)} Signaturen statt genau einer.")
    si = signer_infos[0]
    if not si["signed_attrs"]:
        raise _fail("Zeitstempel hat keine signierten Attribute.")
    digest_alg = si["digest_algorithm"]["algorithm"].native
    if digest_alg not in _HASHES:
        raise _fail(f"Veralteter oder unbekannter Hash-Algorithmus der Signatur: {digest_alg}.")
    signer = _find_signer(si["sid"], [*embedded, *extra_certs])
    if signer is None:
        raise _fail("Signaturzertifikat der TSA ist weder im Zeitstempel noch lokal vorhanden.")
    attrs = _signed_attrs(si)
    if attrs.get("content_type") is None or attrs["content_type"].native != "tst_info":
        raise _fail("Signiertes Attribut content-type fehlt oder ist falsch.")
    if attrs.get("message_digest") is None or attrs["message_digest"].native != hashlib.new(digest_alg, econtent).digest():
        raise _fail("Signiertes Attribut message-digest passt nicht zum Zeitstempelinhalt (verändert).")
    _check_ess(attrs, signer)

    # 6. signature, 7. TSA certificate, 8. path to a pinned anchor at genTime
    _verify_signature(si, signer, digest_alg)
    _check_tsa_leaf(signer)
    chain = build_chain(signer, [*embedded, *extra_certs], anchors, gen_time)
    return VerifiedToken(
        gen_time=gen_time,
        serial=serial,
        policy=policy,
        nonce=token_nonce,
        hash_algorithm=imprint_alg,
        chain=chain,
        tsr=tsr,
    )


def request_timestamp(
    url: str,
    data: bytes,
    anchors: Sequence[x509.Certificate],
    *,
    timeout: float,
    transport: Transport = http_post,
    extra_certs: Sequence[x509.Certificate] = (),
) -> VerifiedToken:
    """Send one request to ``url`` and return the validated token (or raise)."""
    req = build_request(data)
    tsr = transport(url, req.der, timeout)
    return verify_response(tsr, data, anchors, nonce=req.nonce, extra_certs=extra_certs)


def load_pem_certs(data: bytes) -> list[x509.Certificate]:
    """All certificates of a PEM bundle (empty list for empty input)."""
    if not data.strip():
        return []
    return x509.load_pem_x509_certificates(data)


def to_pem(certs: Iterable[x509.Certificate]) -> bytes:
    """PEM bundle of ``certs`` in the given order."""
    return b"".join(c.public_bytes(serialization.Encoding.PEM) for c in certs)
