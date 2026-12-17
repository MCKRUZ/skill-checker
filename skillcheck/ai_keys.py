"""The API keys for skillcheck's AI checkers.

Each comes from the environment, or else from a Windows Credential Manager entry (the DevSecrets vault):
DevSecret:SKILLCHECK_ANTHROPIC_KEY for Anthropic, DevSecret:OPENROUTER_API_KEY for OpenRouter's embeddings.
skillcheck hands them only to the checker processes that use them and never puts them in its own environment:
Claude Code reads ANTHROPIC_API_KEY too, and would then bill the key instead of the user's sign-in.
"""
from __future__ import annotations

import os

VAULT_ENTRY = "DevSecret:SKILLCHECK_ANTHROPIC_KEY"
OPENROUTER_VAULT_ENTRY = "DevSecret:OPENROUTER_API_KEY"


def anthropic_key() -> str:
    return os.environ.get("ANTHROPIC_API_KEY") or read_vault(VAULT_ENTRY)


def openrouter_key() -> str:
    return os.environ.get("OPENROUTER_API_KEY") or read_vault(OPENROUTER_VAULT_ENTRY)


def read_vault(target: str) -> str:
    """A generic Credential Manager entry's secret (stored as UTF-16), or "" when there is none."""
    if os.name != "nt":
        return ""
    import ctypes
    from ctypes import wintypes

    class Credential(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                    ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                    ("UserName", wintypes.LPWSTR)]

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    found = ctypes.POINTER(Credential)()
    if not advapi32.CredReadW(target, 1, 0, ctypes.byref(found)):   # 1: a generic credential
        return ""
    try:
        cred = found.contents
        return ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize).decode("utf-16-le")
    finally:
        advapi32.CredFree(found)
