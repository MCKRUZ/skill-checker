"""The sealed box: runs waza or SkillOpt in a throwaway Docker container.

The work container shares no folder with this machine, has no internet and no home network, and never holds the API
key. Its one connection is to the relay container (relay.py), which passes Claude requests on and enforces the
spending limit. Both containers, and the private network between them, are gone when a run ends."""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import queue
import secrets
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from ..runner import ProcResult, conversation, is_link, run, short_err, stream, which

FOLDER = Path(__file__).parent
RECIPE = ("Dockerfile", "relay.py", "entry.py")
LABEL = "skillcheck.box=1"
WORK = "/tmp/work"                           # where a job's files are inside the box
MAX_INPUT = 32 * 1024 * 1024
MAX_FILE = 8 * 1024 * 1024
MAX_PRINTED = 64 * 1024 * 1024
MAX_REFUSED = 50
_ONE = threading.Lock()                      # one run at a time, so the box never takes more than its 2 CPUs and 4 GB
OLDEST_DOCKER = 28                           # the first that can give a private network no address on this machine

# What both containers give up. /tmp is memory, not disk, so a run can't fill this machine's drive.
OWNER = "skillcheck.owner"                   # the process a container belongs to, so a dead one's can be ended
LOCKED = ["--rm", "-i", "--pull", "never", "--label", LABEL, "--label", f"{OWNER}={os.getpid()}",
          "--read-only", "--cap-drop", "ALL",
          "--security-opt", "no-new-privileges", "--user", "10001:10001", "--pids-limit", "512",
          "--log-driver", "none"]


def _bill(calls: int, spent: float, unsettled: float) -> str:
    if not calls and not unsettled:
        return ""
    rest = f", and up to ${unsettled:.2f} for a call that was cut off" if unsettled else ""
    return f" (it cost ${spent:.2f}{rest})"


NOT_BUILT = "The sealed box isn't built yet"


class BoxError(Exception):
    """The run couldn't be done, in words for the person reading the report, and what it cost if it got that far."""

    def __init__(self, why: str, cost_usd: float | None = None) -> None:
        super().__init__(why)
        self.cost_usd = cost_usd


@dataclass(frozen=True)
class BoxJob:
    command: list[str]
    files: dict[str, bytes]                  # path inside the box -> contents
    outputs: list[str]                       # result files to bring back; a pattern brings back its newest match
    env: dict[str, str] = field(default_factory=dict)
    timeout: int = 1800
    stall_timeout: int = 600


@dataclass
class BoxResult:
    rc: int
    files: dict[str, bytes]
    log: str
    duration: float
    spent_usd: float = 0.0
    unsettled_usd: float = 0.0               # the most that calls cut off in the middle may have cost on top
    calls: int = 0
    stopped: str = ""                        # why the relay ended the run early, if it did
    refused: list[str] = field(default_factory=list)
    # Which `prompts` the AI was given with the `watch` text, and which without it, noted outside the box.
    seen_with: frozenset[int] = frozenset()
    seen_without: frozenset[int] = frozenset()
    spent_with_usd: float = 0.0              # the AI's calls with the skill; the judge's are in neither half
    spent_without_usd: float = 0.0
    practice: bool = False

    def error(self, why: str) -> BoxError:
        """Bad news about this run: money already spent is always owned up to."""
        if self.practice:
            return BoxError(why)
        return BoxError(why + _bill(self.calls, self.spent_usd, self.unsettled_usd), self.spent_usd)


@dataclass
class _Meter:
    """The relay's own running account, kept on this side of the wall."""
    spent_usd: float = 0.0
    unsettled_usd: float = 0.0
    calls: int = 0
    seen_with: frozenset[int] = frozenset()
    seen_without: frozenset[int] = frozenset()
    spent_with_usd: float = 0.0
    spent_without_usd: float = 0.0
    stopped: str = ""
    refused: list[str] = field(default_factory=list)
    finished: bool = False                   # the run is over, so the relay is meant to stop
    heard_at: float = 0.0                    # when the relay last reported a call: the box at work

    def error(self, why: str) -> BoxError:
        return BoxError(why + _bill(self.calls, self.spent_usd, self.unsettled_usd), self.spent_usd)


def image_tag() -> str:
    """Names the image after the files it is built from, so a changed recipe is never run from an old build."""
    digest = hashlib.sha256()
    for name in RECIPE:
        digest.update((FOLDER / name).read_bytes().replace(b"\r\n", b"\n"))
    return f"skillcheck-box:{digest.hexdigest()[:16]}"


def _docker() -> str:
    docker = which("docker")
    if not docker:
        raise BoxError("Docker isn't installed")
    return docker


def available() -> tuple[bool, str]:
    try:
        docker = _docker()
    except BoxError as e:
        return False, str(e)
    version, _, system = run([docker, "version", "--format", "{{.Server.Version}} {{.Server.Os}}"],
                             timeout=20).stdout.strip().partition(" ")
    if system != "linux":
        return False, "Docker isn't running" if not system else "Docker is set to Windows containers, not Linux"
    major = version.split(".")[0]
    if not major.isdigit() or int(major) < OLDEST_DOCKER:
        return False, f"Docker {version} can't seal the box: version {OLDEST_DOCKER} or newer is needed"
    if run([docker, "image", "inspect", "--format", "ok", image_tag()], timeout=20).rc:
        return False, NOT_BUILT
    return True, ""


def build(on_line: Callable[[str], None] | None = None, cancel: threading.Event | None = None) -> None:
    """Build the image. Downloads the pinned tools into Docker; nothing is installed on this machine."""
    res = stream([_docker(), "build", "--platform", "linux/amd64", "--progress", "plain", "--label", LABEL,
                  "--tag", image_tag(), str(FOLDER)], timeout=3600, cancel=cancel,
                 on_line=on_line)
    if res.cancelled:
        raise BoxError("Cancelled")
    if res.rc:
        raise BoxError(f"The sealed box couldn't be built: {short_err(res)}")
    # An older build is never used again and takes up to 700 MB. Docker refuses to remove one a run still uses.
    listed = run([_docker(), "images", "--format", "{{.Repository}}:{{.Tag}}", "skillcheck-box"], timeout=30)
    for old in set(listed.stdout.split()) - {image_tag()}:
        run([_docker(), "image", "rm", old], timeout=60)


def sweep() -> None:
    """Clear what a crash left behind. A container still going is ended only if the skillcheck it belongs to is gone,
    and Docker's prune takes only stopped containers and unused networks, so a run in progress, here or in another
    window, is never touched."""
    if docker := which("docker"):
        going = run([docker, "ps", "--filter", f"label={LABEL}", "--format", f'{{{{.ID}}}} {{{{.Label "{OWNER}"}}}}'],
                    timeout=60).stdout
        for container, _, owner in (line.partition(" ") for line in going.splitlines()):
            if owner.strip().isdigit() and not _is_running(int(owner)):
                run([docker, "rm", "--force", container], timeout=60)
        for kind in ("container", "network"):
            run([docker, kind, "prune", "--force", "--filter", f"label={LABEL}"], timeout=60)


def _is_running(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        return True
    windows = ctypes.WinDLL("kernel32", use_last_error=True)
    windows.OpenProcess.restype = ctypes.c_void_p
    handle = windows.OpenProcess(0x1000, False, pid)                    # may ask about it, and nothing else
    if not handle:
        return ctypes.get_last_error() == 5                             # it exists, but isn't ours to look at
    try:
        code = ctypes.c_ulong()
        windows.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        return code.value == 259                                        # "still active"
    finally:
        windows.CloseHandle(ctypes.c_void_p(handle))


def folder_files(folder: Path, prefix: str) -> dict[str, bytes]:
    """A folder's files, keyed by where they go in the box. A link could bring in a file from anywhere on this
    machine, so one is refused rather than followed."""
    found: dict[str, bytes] = {}
    total, pending = 0, [folder]
    while pending:
        here = pending.pop()
        if is_link(here):
            raise BoxError(f"{here.name} is a link, so this skill can't go into the sealed box")
        if here.is_dir():
            if here.name != ".git":
                pending.extend(here.iterdir())
            continue
        total += here.stat().st_size
        if total > MAX_INPUT:
            raise BoxError("The skill is too large for the sealed box (over 32 MB)")
        found[f"{prefix}/{here.relative_to(folder).as_posix()}"] = here.read_bytes()
    return found


def run_job(job: BoxJob, *, key: str, limit_usd: float, cancel: threading.Event | None = None,
            on_call: Callable[[int, float], None] | None = None, practice: bool = False,
            watch: str = "", prompts: Sequence[str] = (), judge_model: str = "") -> BoxResult:
    """Run one job in the box. `on_call` hears the number of AI calls and the dollars spent after each one.
    `watch` is text to look for: the result says which of the `prompts` the AI was given with it, and which without.
    `judge_model` is the model a judge runs on: its calls count for neither half.
    `practice` answers from a script instead of Claude: free, and needs no key."""
    if not key and not practice:
        raise BoxError("An Anthropic API key is needed")
    ready, why = available()
    if not ready:
        raise BoxError(why)
    while not _ONE.acquire(timeout=0.25):
        if cancel is not None and cancel.is_set():
            raise BoxError("Cancelled before it started")
    try:
        return _run(job, {"key": key, "limit_usd": limit_usd, "replay": practice, "watch": watch,
                          "prompts": list(prompts), "judge_model": judge_model}, cancel, on_call)
    finally:
        _ONE.release()


def _run(job: BoxJob, rules: dict, cancel: threading.Event | None,
         on_call: Callable[[int, float], None] | None) -> BoxResult:
    """`rules` is what the relay is told, apart from the token that lets this run's box in."""
    docker, name, token = _docker(), f"skillcheck-{secrets.token_hex(6)}", secrets.token_urlsafe(32)
    over = threading.Event()                 # set when the person cancels or the relay stops the run
    with _network(docker, name), _relay(docker, name, {**rules, "token": token}, over, on_call) as meter:
        with _linked(cancel, over):
            res = _work(docker, name, token, job, over, lambda: meter.heard_at)
    if cancel is not None and cancel.is_set():
        raise meter.error("Cancelled")
    reply = _reply(res)
    late = res.timed_out or (reply is not None and reply.get("timed_out") is True)
    if (reply is None or late) and not meter.stopped:
        why = "it ran out of time" if late else "it went silent" if res.stalled else short_err(res)
        raise meter.error(f"The run in the sealed box failed: {why}")
    reply = reply or {}
    return BoxResult(rc=reply.get("rc", -1), files=_results(reply, job.outputs), log=res.stderr,
                     duration=res.duration, spent_usd=meter.spent_usd, unsettled_usd=meter.unsettled_usd,
                     calls=meter.calls, stopped=meter.stopped, refused=meter.refused,
                     seen_with=meter.seen_with, seen_without=meter.seen_without,
                     spent_with_usd=meter.spent_with_usd, spent_without_usd=meter.spent_without_usd,
                     practice=rules["replay"])


@contextmanager
def _network(docker: str, name: str) -> Iterator[None]:
    """A network with no way out, not even to this machine."""
    made = run([docker, "network", "create", "--internal", "--label", LABEL,
                "--opt", "com.docker.network.bridge.gateway_mode_ipv4=isolated", name], timeout=60)
    if made.rc:
        raise BoxError(f"Docker couldn't make the private network: {short_err(made)}")
    try:
        yield
    finally:
        run([docker, "network", "rm", "--force", name], timeout=60)


@contextmanager
def _relay(docker: str, name: str, config: dict, over: threading.Event,
           on_call: Callable[[int, float], None] | None) -> Iterator[_Meter]:
    box = f"{name}-relay"
    made = run([docker, "create", *LOCKED, "--name", box, "--network", name, "--network-alias", "relay",
                "--cpus", "1", "--memory", "512m", "--entrypoint", "python", image_tag(), "/box/relay.py"], timeout=60)
    try:
        # Only the relay of a real run is joined to a network that has internet.
        if not made.rc and not config["replay"]:
            made = run([docker, "network", "connect", "bridge", box], timeout=60)
        if made.rc:
            raise BoxError(f"Docker couldn't start the relay: {short_err(made)}")
        meter, ready = _Meter(), queue.Queue[bool]()
        with conversation([docker, "start", "--attach", "--interactive", box]) as child:
            listener = threading.Thread(target=_listen, args=(child, meter, ready, over, on_call), daemon=True)
            listener.start()
            assert child.stdin is not None
            child.stdin.write(json.dumps(config).encode() + b"\n")
            child.stdin.flush()
            try:
                started = ready.get(timeout=60)
            except queue.Empty:
                started = False
            if not started:
                raise BoxError("The relay didn't start")
            try:
                yield meter
            finally:
                # Letting go of its stdin asks the relay to finish the call it is on and give the final account.
                meter.finished = True
                child.stdin.close()
                listener.join(45)
    finally:
        run([docker, "rm", "--force", box], timeout=60)


def _listen(child: subprocess.Popen, meter: _Meter, ready: queue.Queue, over: threading.Event,
            on_call: Callable[[int, float], None] | None) -> None:
    assert child.stdout is not None
    try:
        for line in child.stdout:
            event = json.loads(line)
            if event.get("ready"):
                ready.put(True)
                continue
            meter.heard_at = time.time()
            if "refused" in event:
                if len(meter.refused) < MAX_REFUSED:
                    meter.refused.append(event["refused"])
            else:
                heard = meter.calls
                meter.calls, meter.spent_usd = event["calls"], event["spent_usd"]
                meter.unsettled_usd, meter.stopped = event["unsettled_usd"], event["stopped"]
                meter.seen_with = frozenset(event.get("with", ()))
                meter.seen_without = frozenset(event.get("without", ()))
                meter.spent_with_usd = float(event.get("spent_with") or 0.0)
                meter.spent_without_usd = float(event.get("spent_without") or 0.0)
                if meter.stopped:
                    over.set()
                if on_call and meter.calls > heard:
                    on_call(meter.calls, meter.spent_usd)
    except (ValueError, OSError):
        pass                                 # the pipe was closed, or the relay crashed
    if not meter.finished and not meter.stopped:
        meter.stopped = "the relay ended by itself, so spending was no longer watched"
        over.set()
    ready.put(False)


@contextmanager
def _linked(cancel: threading.Event | None, over: threading.Event) -> Iterator[None]:
    """While the block runs, `cancel` sets `over` too."""
    done = threading.Event()

    def watch() -> None:
        while cancel is not None and not done.wait(0.25):
            if cancel.is_set():
                over.set()
                return

    threading.Thread(target=watch, daemon=True).start()
    try:
        yield
    finally:
        done.set()


def _work(docker: str, name: str, token: str, job: BoxJob, over: threading.Event,
          alive: Callable[[], float]) -> ProcResult:
    box = f"{name}-work"
    relay = "http://relay:8080"
    env = {"ANTHROPIC_BASE_URL": relay, "ANTHROPIC_API_KEY": token, "COPILOT_BASE_URL": relay,
           "COPILOT_PROVIDER": "anthropic", "COPILOT_API_KEY": token, **job.env}
    cmd = [docker, "run", *LOCKED, "--name", box, "--network", name, "--cpus", "2", "--memory", "4g",
           "--memory-swap", "4g", "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=2g,mode=1777"]
    for key, value in env.items():
        cmd += ["--env", f"{key}={value}"]
    order = {"files": {path: base64.b64encode(data).decode() for path, data in job.files.items()},
             "command": job.command, "outputs": job.outputs, "timeout": job.timeout}
    try:
        return stream([*cmd, image_tag()], input_text=json.dumps(order) + "\n", timeout=job.timeout + 60,
                      cancel=over, stall_timeout=job.stall_timeout, max_output=MAX_PRINTED, alive=alive)
    finally:
        run([docker, "rm", "--force", box], timeout=60)


def _reply(res: ProcResult) -> dict | None:
    """The starter script's answer. One from a run that was killed or crashed isn't an answer, whatever it says."""
    if res.rc:
        return None
    try:
        reply = json.loads(res.stdout.rstrip().rsplit("\n", 1)[-1])
    except ValueError:
        return None
    return reply if isinstance(reply, dict) and isinstance(reply.get("rc"), int) else None


def _results(reply: dict, wanted: list[str]) -> dict[str, bytes]:
    """The result files. They come from the box, so only names that were asked for are taken, as plain data."""
    found: dict[str, bytes] = {}
    outputs = reply.get("outputs")
    for name in wanted:
        text = outputs.get(name) if isinstance(outputs, dict) else None
        if isinstance(text, str) and len(text) <= MAX_FILE * 4 // 3 + 4:
            try:
                found[name] = base64.b64decode(text, validate=True)
            except ValueError:
                continue
    return found
