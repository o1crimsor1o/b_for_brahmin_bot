"""
Which edition this John76 is, and the update-signing public key both editions share.

Two editions ship:
  Overseer     - the one you keep. It can PUSH an update to every other John (the "Push update to all Johns"
                 button), and it carries the private signing key (overseer_key.pem) that signs each push.
  VaultDweller - the ones your friends run. No push button. They APPLY a pushed update only when it is signed by
                 the Overseer key and its hash matches, so nobody who merely knows the public channel can send code.

The edition is read from edition.json next to this file:  {"edition": "overseer"}  /  {"edition": "vaultdweller"}
No file, or anything unexpected, means VaultDweller (the safe default: it can receive but never push).

UPDATE_PUBLIC_KEY is the same in both editions and never changes between versions, so a VaultDweller shipped today
still trusts an update the Overseer signs next year. It is filled in by launcher/make_editions.py from
launcher/overseer_key.pem (generated once, kept out of every VaultDweller package).
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OVERSEER, VAULTDWELLER = "overseer", "vaultdweller"

# Base64 (raw 32-byte Ed25519 public key). Empty = no key baked in yet (update push is then off everywhere).
UPDATE_PUBLIC_KEY = "3PQlT2BOfqdYrURB+aiqtpU6hG4B10GuIHEVCjeb5hM="


def _read():
    try:
        with open(os.path.join(HERE, "edition.json"), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


_cfg = _read()


def name():
    return OVERSEER if str(_cfg.get("edition", "")).strip().lower() == OVERSEER else VAULTDWELLER


def is_overseer():
    return name() == OVERSEER


def label():
    return "Overseer" if is_overseer() else "Vault Dweller"


def private_key_path():
    """The Overseer's signing key (only present in the Overseer edition)."""
    return os.path.join(HERE, "overseer_key.pem")


def can_push():
    """True only for an Overseer that actually has its signing key and a public key to verify against."""
    return is_overseer() and bool(UPDATE_PUBLIC_KEY) and os.path.isfile(private_key_path())


def updates_trusted():
    """A VaultDweller applies pushed updates only when a public key is baked in to check them against."""
    return bool(UPDATE_PUBLIC_KEY)
