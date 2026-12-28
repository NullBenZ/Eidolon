"""A detached one-transaction writer. Only the private pipes can arm it."""

import json
import math
import os
import re
import select
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from . import storage, visual
from ._sandbox import verify
from .adapters.hyprland import machine
from .adapters.hyprland.loader import load_config


def eligible(analysis):
    """Check both complete graphs. Reload can replay even unchanged commands."""
    cfg = analysis.cfg
    if cfg.inactive or any(f.severity == "ERROR" for f in analysis.raw):
        raise ValueError("Fix errors and remove conditional branches before trying")
    lua = cfg.root.endswith(".lua")
    generated = []
    for item in cfg.settings:
        key = item.setting
        if item.reason or item.problem or item.dependencies or item.unresolved:
            raise ValueError("Only resolved literal settings can be tried")
        if key == "source" and re.fullmatch(r"[\w./-]+\.conf", item.value):
            continue
        if key not in visual.NESTED or key not in cfg.options:
            raise ValueError(
                f"Temporary reload refused for {key or item.category}. Use isolated preview."
            )
        generated.append(visual.assignment(key, item.value))
    if lua:
        if len(cfg.files) != 1 or cfg.source_text[cfg.root].strip() != "\n".join(
            generated
        ):
            raise ValueError("Only canonical, literal hl.config lines can be tried")
    elif any(
        not name.endswith(".conf")
        or any(c in text for c in "\v\f\x1c\x1d\x1e\x85\u2028\u2029")
        or re.search(r"(?im)^\s*#\s*hyprlang|\\\s*$|\$|\r(?!\n)", text)
        for name, text in cfg.source_text.items()
    ):
        raise ValueError("Pragmas, escapes and variables are not eligible")


def clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def process(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    if fields[0] == "Z":
        return None
    return [Path("/proc/sys/kernel/random/boot_id").read_text().strip(), fields[19]]


def compositor(root):
    sig = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return None
    runtime = Path(os.getenv("XDG_RUNTIME_DIR", ""))
    pid = machine.pid()
    if (
        not pid
        or not runtime.is_absolute()
        or not re.fullmatch(r"[\w-]+", sig)
        or machine.watched([Path(root)]) != Path(root)
    ):
        raise ValueError("Cannot verify active compositor and watched root")
    sock = runtime / "hypr" / sig / ".socket.sock"
    verify(sock, pid)
    return [str(sock), pid, process(pid), storage.identity(sock)]


def check_peer(tx):
    sock, pid, start, inode = tx["compositor"]
    if process(pid) != start or storage.identity(Path(sock)) != inode:
        raise ValueError("Original compositor changed")
    return sock, pid


def reload_checked(tx):
    if tx["compositor"] is None:
        return "Files only · no verified compositor reload"
    sock, pid = check_peer(tx)
    if verify(sock, pid, b"/reload").strip() != b"ok" or any(
        json.loads(verify(sock, pid, b"j/configerrors"))
    ):
        raise ValueError("Compositor rejected reload")
    return "Reload requested on original compositor"


def record():
    try:
        data = json.loads(storage.read_journal())
    except FileNotFoundError:
        return None
    if isinstance(data, list):
        storage.validate_entries(data)
        return {"state": "Interrupted save", "entries": data}
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("entries"), list)
        or not data.get("id")
    ):
        raise ValueError("Invalid transaction record")
    try:
        if (
            data["state"]
            not in {
                "prepared",
                "applying",
                "pending",
                "confirmed",
                "rolled back",
                "recovery required",
            }
            or not re.fullmatch("[0-9a-f]{32}", data["id"])
            or not isinstance(data["files"], dict)
            or not data["entries"]
            or type(data["pid"]) is not int
            or not 0 < data["pid"] < 2**31
            or data["state"] == "pending"
            and (
                type(data["deadline"]) not in (int, float)
                or not 0 < data["deadline"] < math.inf
            )
        ):
            raise ValueError("Invalid recovery state")
        storage.validate_entries(data["entries"])
        targets = {}
        for name, (real, old, inode) in data["files"].items():
            if (
                not Path(name).is_absolute()
                or not Path(real).is_absolute()
                or not isinstance(old, str)
                or not re.fullmatch("[0-9a-f]{64}", old)
                or real in targets
                and targets[real] != old
                or not isinstance(inode, list)
                or len(inode) != 2
                or any(type(i) is not int for i in inode)
            ):
                raise ValueError("Invalid transaction file")
            targets[real] = old
        if any(targets.get(row["target"]) != row["old"] for row in data["entries"]):
            raise ValueError("Invalid transaction target")
        if any(
            type(row.get(key)) is not int
            for row in data["entries"]
            for key in ("mode", "gid")
        ):
            raise ValueError("Invalid transaction permissions")
        for key in ("start", "compositor"):
            if key not in data:
                raise ValueError("Incomplete transaction")
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("Invalid recovery record") from exc
    return data


def active(tx):
    if tx["state"] != "pending" or clock() >= tx["deadline"]:
        return False
    try:
        return process(tx["pid"]) == tx["start"]
    except OSError:
        return False


def unchanged(tx, applied):
    entries = {r["target"]: r for r in tx.get("entries", [])}
    for name, (real, old, inode) in tx["files"].items():
        path = Path(real)
        row = entries.get(real) if applied else None
        if row:
            info = storage.check_writable(path)
            if info.st_mode != row["mode"] or info.st_gid != row["gid"]:
                raise ValueError(f"Configuration permissions changed · {name}")
            backup = Path(row["backup"])
            if (
                backup not in storage.backups(path)
                or backup.lstat().st_nlink != 1
                or storage.get_file_hash(backup) != row["old"]
            ):
                raise ValueError(f"Trial backup changed · {name}")
        if (
            Path(name).resolve() != path
            or storage.identity(path) != (row["staged"] if row else inode)
            or storage.get_file_hash(path) != (row["new"] if row else old)
        ):
            raise ValueError(f"Configuration changed · {name}")


def history():
    path = storage.journal().with_name("history.json")
    return (
        json.loads(storage.read_config(path))
        if path.is_file() and not path.is_symlink()
        else []
    )


def finish(token, keep=False):
    with storage._transaction(recovery=True) as path:
        tx = record()
        if not tx or not token or token != tx.get("id"):
            raise ValueError("Stale transaction · check subaru status")
        if keep:
            unchanged(tx, True)
            if tx["compositor"]:
                verify(*check_peer(tx))
            if not active(tx):
                raise ValueError("Expired or interrupted transaction")
            tx["state"] = "confirmed"
            storage.save_record(path, tx)
            lines = ["Confirmed"]
        elif tx["state"] == "confirmed":
            lines = ["Already confirmed"]
        else:
            lines = storage._recover(path, tx["entries"], remove=False)
            tx["state"] = (
                "recovery required"
                if any(s.startswith("Unresolved") for s in lines)
                else "rolled back"
            )
            storage.save_record(path, tx)
            if tx["state"] == "rolled back":
                lines.append(Watchdog(tx).restored())
        event = {
            "id": token,
            "state": tx["state"],
            "time": int(time.time()),
            "results": lines,
        }
        storage.save_record(path.with_name("history.json"), [event, *history()][:30])
        if tx["state"] == "confirmed":
            from . import checkpoints

            checkpoints.confirmed(tx)
        if tx["state"] != "recovery required":
            path.unlink()
            storage._sync(path.parent)
        return lines


def recover(command):
    if command == "history":
        return [json.dumps(row, ensure_ascii=False) for row in history()] or [
            "No trial history"
        ]
    tx = record()
    if not tx:
        return [] if command == "startup" else ["No pending transaction"]
    if "id" not in tx:
        if command == "recover":
            reviewed = storage.read_journal()
            if json.loads(reviewed) != tx["entries"]:
                raise ValueError("Record changed")
            return storage.recover(reviewed)
        return [] if command == "startup" else ["Interrupted save · use subaru recover"]
    if command == "startup":
        if active(tx) or tx["state"] == "recovery required":
            return []
        try:
            return finish(tx["id"])
        except BlockingIOError:
            return []
    if command == "rollback" or command == "recover" and not active(tx):
        return finish(tx["id"])
    return [
        f"{tx['id']} · {tx['state']} · {remaining(tx)}s",
        *(r["target"] for r in tx["entries"]),
    ]


def remaining(tx):
    return max(0, int(tx.get("deadline", 0) - clock() + 0.999))


class Watchdog:
    def __init__(self, tx):
        self.tx = tx

    def prepare(self, path, rows):
        self.tx.update(
            entries=rows, state="prepared", pid=os.getpid(), start=process(os.getpid())
        )
        storage.save_record(path, self.tx, create=True)

    def arm(self, path):
        print(self.tx["id"], flush=True)
        if (
            not select.select([sys.stdin], [], [], 5)[0]
            or sys.stdin.readline() != "apply\n"
        ):
            raise RuntimeError("Controller disconnected")
        unchanged(self.tx, False)
        self.tx.update(state="applying", deadline=clock() + self.tx["timeout"])
        storage.save_record(path, self.tx)

    def restored(self):
        try:
            for name, (real, old, _) in self.tx["files"].items():
                if (
                    str(Path(name).resolve()) != real
                    or storage.get_file_hash(Path(real)) != old
                ):
                    raise ValueError("Changed dependency")
            return reload_checked(self.tx)
        except (OSError, ValueError, RuntimeError, TypeError, OverflowError):
            return "Check dependencies and reload original compositor manually"

    def pending(self, path):
        unchanged(self.tx, True)
        self.tx["notice"] = reload_checked(self.tx)
        unchanged(self.tx, True)
        self.tx["state"] = "pending"
        if not active(self.tx):
            raise RuntimeError("Trial expired during application")
        storage.save_record(path, self.tx)

    def run(self, writes):
        tx = self.tx

        def validate():
            unchanged(tx, False)
            cfg = load_config(tx["root"], tx["root"])
            if set(cfg.files) != set(tx["files"]):
                raise ValueError("Dependency graph changed")

        storage.replace_many(writes, validate, self)
        try:
            print("pending", flush=True)
        except BrokenPipeError:
            pass
        while True:
            try:
                current = record()
                if (
                    not current
                    or current.get("id") != tx["id"]
                    or current["state"] != "pending"
                ):
                    return
                if not active(tx):
                    finish(tx["id"])
                    return
                time.sleep(min(0.5, max(0, tx["deadline"] - clock())))
            except BlockingIOError:
                time.sleep(0.1)


def worker():
    try:
        tx = json.loads(sys.stdin.readline())
        writes = {
            Path(p): (storage.read_config(Path(p)), data.encode())
            for p, data in tx.pop("writes").items()
        }
        Watchdog(tx).run(writes)
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc).replace("\n", " ")[:500], flush=True)


def start(base, draft, timeout=15):
    if not isinstance(timeout, int) or not 5 <= timeout <= 120:
        raise ValueError("Timeout must be 5–120 seconds")
    if os.geteuid() == 0 or os.getuid() != os.geteuid():
        raise PermissionError("Temporary application requires an unprivileged user")
    old, new = base.cfg, draft.cfg
    eligible(base)
    eligible(draft)
    if old.files != new.files or old.graph != new.graph:
        raise ValueError("Source graph must remain unchanged")
    files = {
        name: [real, h, storage.identity(Path(real))]
        for name, (real, h) in old.files.items()
    }
    writes = {
        real: new.source_text[name]
        for name, (real, h) in old.files.items()
        if old.source_text[name] != new.source_text[name]
    }
    if not writes:
        raise ValueError("No changes")
    token = uuid.uuid4().hex
    tx = {
        "id": token,
        "root": old.root,
        "files": files,
        "writes": writes,
        "timeout": timeout,
        "compositor": compositor(old.root),
    }
    code = "import sys;sys.path.insert(0,sys.argv[1]);from subaru.trial import worker;worker()"
    child = subprocess.Popen(
        [sys.executable, "-I", "-c", code, str(Path(__file__).resolve().parent.parent)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    threading.Thread(target=child.wait, daemon=True).start()

    def expect(reply):
        if not select.select([child.stdout], [], [], 10)[0]:
            raise RuntimeError("Watchdog unavailable · check subaru status")
        line = child.stdout.readline().decode().strip()
        if line != reply:
            raise RuntimeError(line or "Watchdog disconnected · check subaru status")

    with child.stdin, child.stdout:
        child.stdin.write(json.dumps(tx).encode() + b"\n")
        child.stdin.flush()
        expect(token)
        child.stdin.write(b"apply\n")
        child.stdin.flush()
        expect("pending")
    current = record()
    if not current or current.get("id") != token:
        raise RuntimeError("Trial no longer pending")
    return current


def interactive(args):
    from .report import say
    from .tui.session import Draft, analyze, editor_bytes

    if not 5 <= args.timeout <= 120:
        raise ValueError("Timeout must be 5–120 seconds")
    link = Path(args.path).expanduser().absolute()
    base = analyze(link, args.root)
    draft = Draft(
        base,
        link,
        editor_bytes(args.editor, link, None, base.cfg.source_text[str(link)].encode()),
    )
    say(draft.diff)
    for f in draft.fresh:
        say(f.evidence)
    if input("Type TRY to apply temporarily: ") != "TRY":
        return 1
    tx = start(base, draft.analysis, args.timeout)
    say(tx["notice"])
    while remaining(tx):
        print(
            f"\rTemporary configuration · {remaining(tx)}s · K + Enter keep / R + Enter restore   ",
            end="",
            flush=True,
        )
        if select.select([sys.stdin], [], [], 1)[0]:
            answer = sys.stdin.readline()
            if answer and answer.strip().lower() not in ("k", "r"):
                continue
            print()
            for result in finish(tx["id"], answer.strip().lower() == "k"):
                say(result)
            return 0
    print("\nExpired · watchdog restoring. Check subaru history.")
    return 1
