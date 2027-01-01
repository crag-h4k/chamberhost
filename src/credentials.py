"""Create an installation once, accepting an optional operator-owned seed."""
import json
import os
import re
import secrets
import stat

FIELDS = ("ui_password", "server_password", "gateway_key", "proxy_token")


def unique_keys(pairs):
    entries = dict(pairs)
    if len(entries) != len(pairs):
        raise ValueError("Duplicate field in secrets.json.")
    return entries


def read_seed(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r", encoding="utf-8") as source:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise ValueError("secrets.json must be a private, owned, regular file with mode 0600.")
        try:
            data = json.load(source, object_pairs_hook=unique_keys)
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            raise ValueError("Invalid JSON in secrets.json.") from None
    if not isinstance(data, dict) or set(data) != {"users"} or not isinstance(data["users"], dict):
        raise ValueError("secrets.json must contain a users object.")
    return data["users"]


def member_credentials(users, modules, seed):
    if set(seed) - set(users):
        raise ValueError("secrets.json contains an unconfigured user.")
    active = ["ui_password", "server_password"]
    if "gateway" in modules:
        active.append("gateway_key")
        if "caveman" in modules:
            active.append("proxy_token")
    credentials = {}
    used = set()
    for user in users:
        supplied = seed.get(user, {})
        if not isinstance(supplied, dict) or set(supplied) - set(FIELDS):
            raise ValueError("Invalid user entry or unknown field in secrets.json.")
        if any(value is not None and key not in active for key, value in supplied.items()):
            raise ValueError("secrets.json supplies a credential for a disabled module.")
        credentials[user] = {}
        for key in active:
            value = supplied.get(key)
            if value is None:
                value = secrets.token_urlsafe(32)
            if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{24,128}", value):
                raise ValueError("Use 24–128 URL-safe letters, digits, underscores or hyphens per credential.")
            if value in used:
                raise ValueError("Each user and credential must have a distinct value.")
            used.add(value)
            credentials[user][key] = value
    return credentials


def initialize(state, users, modules):
    path = state / "secrets.json"
    seeded = state.exists()
    if seeded:
        info = state.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700 or set(state.iterdir()) != {path}):
            raise ValueError("Use a new --state or a private 0700 directory containing only secrets.json.")
    credentials = member_credentials(users, modules, read_seed(path) if seeded else {})
    if not seeded:
        state.mkdir(mode=0o700, parents=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"users": credentials}, stream, indent=2)
            stream.write("\n")
    # Also claim pre-seeded directories exclusively before provisioning runtime files.
    (state / "users").mkdir(mode=0o700)
    return credentials
