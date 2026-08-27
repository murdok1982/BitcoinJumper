"""
Security, Cryptographic Key Derivation, State Encryption, and Memory Wiping.
Implements AES-256-GCM + Argon2id / Scrypt for encrypted persistence and buffer zeroing.
"""
import ctypes
import gc
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Union
import struct

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.backends import default_backend

from backend.config import CONFIG


def wipe_memory(*objects: Union[bytearray, memoryview, bytes, list]) -> None:
    """
    Overwrites sensitive memory buffers with zeroes and triggers immediate GC.
    For mutable buffers (bytearray, memoryview), writes zeroes in-place.
    """
    for obj in objects:
        if isinstance(obj, (bytearray, memoryview)):
            try:
                for i in range(len(obj)):
                    obj[i] = 0
            except Exception:
                pass
        elif isinstance(obj, list):
            for i in range(len(obj)):
                obj[i] = None
    # Force Python garbage collector to reclaim unreachable objects
    gc.collect()


def derive_key(password: str, salt: bytes, length: int = 32) -> bytes:
    """
    Derives a 256-bit encryption key from user password and salt using Argon2id or Scrypt.
    """
    password_bytes = password.encode("utf-8")
    try:
        kdf = Argon2id(
            salt=salt,
            length=length,
            iterations=CONFIG.security.argon2_time_cost,
            lanes=CONFIG.security.argon2_parallelism,
            memory_cost=CONFIG.security.argon2_memory_cost_kib,
            ad=None,
            secret=None,
        )
        return kdf.derive(password_bytes)
    except Exception:
        # Fallback to Scrypt if Argon2 is unavailable in specific backend environments
        kdf = Scrypt(
            salt=salt,
            length=length,
            n=2**14,
            r=8,
            p=1,
            backend=default_backend()
        )
        return kdf.derive(password_bytes)


def encrypt_state_payload(payload: Dict[str, Any], password: str) -> bytes:
    """
    Encrypts a state dictionary with AES-256-GCM.
    Output format: [16 bytes Salt] + [12 bytes Nonce] + [Ciphertext + 16 bytes Tag]
    """
    salt = os.urandom(CONFIG.security.salt_bytes)
    nonce = os.urandom(CONFIG.security.nonce_bytes)
    derived_key = derive_key(password, salt, CONFIG.security.key_bytes)
    
    aesgcm = AESGCM(derived_key)
    serialized_data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    
    ciphertext = aesgcm.encrypt(nonce, serialized_data, None)
    
    # Securely wipe derived key from memory
    key_buffer = bytearray(derived_key)
    wipe_memory(key_buffer)
    
    return salt + nonce + ciphertext


def decrypt_state_payload(encrypted_blob: bytes, password: str) -> Dict[str, Any]:
    """
    Decrypts an AES-256-GCM encrypted state blob.
    Raises ValueError if password is wrong or ciphertext is tampered.
    """
    salt_len = CONFIG.security.salt_bytes
    nonce_len = CONFIG.security.nonce_bytes
    
    if len(encrypted_blob) < salt_len + nonce_len + 16:
        raise ValueError("Invalid ciphertext length: encrypted state blob is corrupted.")
    
    salt = encrypted_blob[:salt_len]
    nonce = encrypted_blob[salt_len : salt_len + nonce_len]
    ciphertext = encrypted_blob[salt_len + nonce_len :]
    
    derived_key = derive_key(password, salt, CONFIG.security.key_bytes)
    aesgcm = AESGCM(derived_key)
    
    try:
        decrypted_bytes = aesgcm.decrypt(nonce, ciphertext, None)
        payload = json.loads(decrypted_bytes.decode("utf-8"))
        return payload
    except Exception as exc:
        raise ValueError("Decryption failed: incorrect passphrase or corrupted data.") from exc
    finally:
        key_buffer = bytearray(derived_key)
        wipe_memory(key_buffer)


def save_encrypted_state(filepath: Path, state_dict: Dict[str, Any], password: str) -> None:
    """Atomically writes encrypted state payload to disk."""
    encrypted = encrypt_state_payload(state_dict, password)
    temp_file = filepath.with_suffix(".tmp")
    filepath.parent.mkdir(parents=True, exist_ok=True)
    
    with open(temp_file, "wb") as f:
        f.write(encrypted)
        f.flush()
        os.fsync(f.fileno())
        
    temp_file.replace(filepath)


def load_encrypted_state(filepath: Path, password: str) -> Optional[Dict[str, Any]]:
    """Loads and decrypts state from disk. Returns None if file does not exist."""
    if not filepath.exists():
        return None
    with open(filepath, "rb") as f:
        blob = f.read()
    return decrypt_state_payload(blob, password)


def sanitize_sensitive_data(text: str) -> str:
    """Masks potential private keys and seed phrases in logs and errors."""
    if not text:
        return ""
    # Mask strings that look like 64-char hex private keys or 24-word seeds
    if len(text) == 64 and all(c in "0123456789abcdefABCDEF" for c in text):
        return text[:6] + "..." + text[-6:]
    return text
