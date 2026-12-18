# shared/e2ee.py
"""
End-to-End Encryption (E2EE) primitives using Python's standard library:
- Key Exchange: RFC 3526 Group 14 (2048-bit MODP Diffie-Hellman)
- Key Derivation: HKDF-SHA256
- Authenticated Cipher: SHA-256 CTR stream cipher + Encrypt-then-MAC (HMAC-SHA256)

Only public keys are uploaded to the VibeChat server. Private keys stay local
on the user's machine so the server and database never see plaintext private DMs.
"""

import hashlib
import hmac
import json
import os
import secrets
import struct

# RFC 3526 Section 3 — 2048-bit MODP Group (Group 14) safe prime
DH_PRIME_HEX = (
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD1"
    "29024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245"
    "E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3D"
    "C2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
    "83655D23DCA3AD961C62F356208552BB9ED529077096966D"
    "670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9"
    "DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
    "15728E5A8AACAA68FFFFFFFFFFFFFFFF"
)
DH_P = int(DH_PRIME_HEX, 16)
DH_G = 2
TOKEN_PREFIX = "e2ee$v1$"


def generate_keypair():
    """Generate a 256-bit DH private key and corresponding 2048-bit public key (hex)."""
    private_int = secrets.randbits(256) | (1 << 255) | 1
    public_int = pow(DH_G, private_int, DH_P)
    return f"{private_int:064x}", f"{public_int:0512x}"


def key_fingerprint(public_key_hex):
    """Short human-readable SHA-256 fingerprint for verifying a peer's public key."""
    if not public_key_hex:
        return "N/A"
    digest = hashlib.sha256(public_key_hex.encode("ascii")).hexdigest()[:16].upper()
    return ":".join(digest[i : i + 4] for i in range(0, 16, 4))


def compute_shared_secret(my_private_hex, peer_public_hex):
    priv = int(my_private_hex, 16)
    pub = int(peer_public_hex, 16)
    if not (2 <= pub <= DH_P - 2):
        raise ValueError("Invalid peer Diffie-Hellman public key.")
    shared_int = pow(pub, priv, DH_P)
    return shared_int.to_bytes(256, "big")


def _hkdf_sha256(ikm, salt, info, length=64):
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    out = bytearray()
    prev = b""
    counter = 1
    while len(out) < length:
        prev = hmac.new(prk, prev + info + bytes([counter]), hashlib.sha256).digest()
        out.extend(prev)
        counter += 1
    return bytes(out[:length])


def _keystream(enc_key, nonce, length):
    stream = bytearray()
    counter = 0
    while len(stream) < length:
        block = hmac.new(
            enc_key,
            nonce + struct.pack(">I", counter),
            hashlib.sha256,
        ).digest()
        stream.extend(block)
        counter += 1
    return bytes(stream[:length])


def is_encrypted_token(text):
    return isinstance(text, str) and text.startswith(TOKEN_PREFIX)


def encrypt_message(plaintext, my_private_hex, peer_public_hex):
    """Encrypt UTF-8 plaintext into an authenticated e2ee$v1$ token."""
    shared = compute_shared_secret(my_private_hex, peer_public_hex)
    nonce = secrets.token_bytes(16)
    key_material = _hkdf_sha256(shared, nonce, b"VibeChat-E2EE-v1", 64)
    enc_key, mac_key = key_material[:32], key_material[32:]

    pt_bytes = plaintext.encode("utf-8")
    ks = _keystream(enc_key, nonce, len(pt_bytes))
    ct_bytes = bytes(a ^ b for a, b in zip(pt_bytes, ks))
    tag = hmac.new(mac_key, b"v1|" + nonce + ct_bytes, hashlib.sha256).digest()
    return f"{TOKEN_PREFIX}{nonce.hex()}${ct_bytes.hex()}${tag.hex()}"


def decrypt_message(token, my_private_hex, peer_public_hex):
    """Verify HMAC tag and decrypt an e2ee$v1$ token back to UTF-8 plaintext."""
    if not is_encrypted_token(token):
        return token

    parts = token.split("$")
    if len(parts) != 5 or parts[0] != "e2ee" or parts[1] != "v1":
        raise ValueError("Malformed E2EE token.")

    nonce = bytes.fromhex(parts[2])
    ct_bytes = bytes.fromhex(parts[3])
    expected_tag = bytes.fromhex(parts[4])

    shared = compute_shared_secret(my_private_hex, peer_public_hex)
    key_material = _hkdf_sha256(shared, nonce, b"VibeChat-E2EE-v1", 64)
    enc_key, mac_key = key_material[:32], key_material[32:]

    actual_tag = hmac.new(mac_key, b"v1|" + nonce + ct_bytes, hashlib.sha256).digest()
    if not hmac.compare_digest(actual_tag, expected_tag):
        raise ValueError("E2EE integrity check failed (invalid MAC or key mismatch).")

    ks = _keystream(enc_key, nonce, len(ct_bytes))
    pt_bytes = bytes(a ^ b for a, b in zip(ct_bytes, ks))
    return pt_bytes.decode("utf-8")


class LocalKeyStore:
    """Stores per-user E2EE keypairs locally on the client device."""

    def __init__(self, base_dir=None):
        self.base_dir = base_dir or os.path.join(
            os.path.expanduser("~"), ".vibechat_keys"
        )
        os.makedirs(self.base_dir, exist_ok=True)

    def _path_for(self, username):
        safe = "".join(ch for ch in username.lower() if ch.isalnum() or ch in ("_", "-"))
        return os.path.join(self.base_dir, f"{safe or 'user'}.json")

    def get_or_create_keypair(self, username):
        path = self._path_for(username)
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                if data.get("private_key") and data.get("public_key"):
                    return data["private_key"], data["public_key"]
            except Exception:
                pass

        priv, pub = generate_keypair()
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"username": username, "private_key": priv, "public_key": pub}, handle)
        except OSError:
            pass
        return priv, pub
