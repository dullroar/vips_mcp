"""Validate filesystem access, limit jobs, and publish completed images."""

import errno
import fnmatch
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .contracts import EXTENSIONS, ImageOutput, ToolError

MIB = 1024 * 1024
MAX_SOURCE_BYTES = 64 * MIB
MAX_OUTPUT_BYTES = 128 * MIB
MAX_BATCH_BYTES = 256 * MIB
MAX_BATCH_PIXELS = 160_000_000
MAX_BATCH_FILES = 32
MAX_DIRECTORY_ENTRIES = 4096
FILE_SECONDS = 30
JOB_SECONDS = 120
JOBS = threading.BoundedSemaphore(2)
SERVER_DIR = Path(__file__).resolve().parents[1]


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise ToolError("native_failure", "The image job reached its deadline.")
    return seconds


def local_path(value, *, pattern=False):
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError as exc:
        raise ToolError("invalid_input", "Use a UTF-8 local path.") from exc
    parts = value.split("/")
    forbidden = '[]:\\"<>|' if pattern else '[]:\\"<>|*?'
    if (
        size > 512
        or any(part in {"", ".", ".."} or part.endswith((" ", ".")) for part in parts)
        or any(char in forbidden or ord(char) < 32 or ord(char) == 127 for char in value)
        or any(Path(part).is_reserved() for part in parts)
        or (pattern and any("*" in part or "?" in part for part in parts[:-1]))
    ):
        raise ToolError("invalid_input", "Use a relative local path without native options.")
    return Path(*parts)


def inside(root, path):
    try:
        resolved = (root / path).resolve()
    except (OSError, RuntimeError) as exc:
        raise ToolError("invalid_input", "The local path cannot be resolved.") from exc
    if not resolved.is_relative_to(root):
        raise ToolError("invalid_input", "The local path escapes its configured root.")
    return resolved


@contextmanager
def directory(path, *, create=False):
    """Open canonical directories without following replacement symlinks on POSIX."""
    if os.name != "posix":
        if create:
            path.mkdir(parents=True, exist_ok=True)
        yield None
        return

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            if create:
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def entry(path, fd):
    return path.name if fd is not None else path


def discover(root, path, deadline):
    if not any(char in path.name for char in "*?"):
        return [path], False
    parent = inside(root, path.parent)
    matches = []
    try:
        with directory(parent) as fd, os.scandir(fd if fd is not None else parent) as entries:
            for count, item in enumerate(entries, 1):
                remaining(deadline)
                if count > MAX_DIRECTORY_ENTRIES:
                    raise ToolError("invalid_input", "The batch directory exceeds the scan limit.")
                if fnmatch.fnmatchcase(item.name, path.name):
                    matches.append(path.parent / item.name)
                    if len(matches) > MAX_BATCH_FILES:
                        raise ToolError("invalid_input", "A batch can contain at most 32 files.")
    except OSError as exc:
        raise ToolError("invalid_input", "The batch directory cannot be read.") from exc
    if not matches:
        raise ToolError("invalid_input", "The input pattern did not match any files.")
    return sorted(matches, key=Path.as_posix), True


def identify(prefix):
    if prefix.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if prefix.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if prefix.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if prefix.startswith((b"II*\0", b"MM\0*")):
        return "tiff"
    if prefix.startswith(b"RIFF") and prefix[8:12] == b"WEBP":
        return "webp"
    raise ToolError("unsupported_capability", "The input format is not supported.")


def copy_bounded(source, target, limit, deadline):
    total = 0
    while chunk := source.read(MIB):
        remaining(deadline)
        total += len(chunk)
        if total > limit:
            raise ToolError("invalid_input", "A file exceeded its byte limit.")
        target.write(chunk)
    remaining(deadline)


def snapshot(root, path, scratch, page, deadline):
    local_path(path.as_posix())
    source = inside(root, path)
    try:
        with directory(source.parent) as fd:
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
            flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            if not stat.S_ISREG(os.stat(entry(source, fd), dir_fd=fd, follow_symlinks=False).st_mode):
                raise ToolError("invalid_input", "The input must be a regular file.")
            with os.fdopen(os.open(entry(source, fd), flags, dir_fd=fd), "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_SOURCE_BYTES:
                    raise ToolError("invalid_input", "Use a regular input file up to 64 MiB.")
                codec = identify(stream.read(12))
                if page and codec in {"jpeg", "png"}:
                    raise ToolError("invalid_input", "This format supports only page 0.")
                stream.seek(0)
                with (scratch / f"source.{codec}").open("xb") as target:
                    copy_bounded(stream, target, MAX_SOURCE_BYTES, deadline)
    except OSError as exc:
        raise ToolError("invalid_input", "The input file cannot be read.") from exc
    return codec


def output_path(root, relative):
    local_path(relative.as_posix())
    path = inside(root, relative.parent) / relative.name
    if os.path.lexists(path):
        raise ToolError("conflict", "The output already exists.")
    for parent in path.parents:
        if os.path.lexists(parent) and not parent.is_dir():
            raise ToolError("invalid_input", "The output directory is invalid.")
        if parent == root:
            break
    return path


def publish(staged, path, limit, deadline):
    try:
        with directory(path.parent, create=True) as fd:
            temporary = path.with_name(f".vips-{uuid.uuid4().hex}")
            temp_entry = entry(temporary, fd)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            descriptor = os.open(temp_entry, flags, 0o600, dir_fd=fd)
            try:
                with os.fdopen(descriptor, "wb") as target, staged.open("rb") as source:
                    copy_bounded(source, target, limit, deadline)
                os.link(
                    temp_entry, entry(path, fd), src_dir_fd=fd, dst_dir_fd=fd,
                    follow_symlinks=False,
                )
            finally:
                os.unlink(temp_entry, dir_fd=fd)
    except FileExistsError as exc:
        raise ToolError("conflict", "The output already exists.") from exc
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise ToolError("invalid_input", "The output directory is invalid.") from exc
        raise ToolError("native_failure", "The output could not be published.") from exc


def invoke_worker(scratch, payload, deadline):
    # Use fixed limits even when the server has other libvips settings.
    env = {key: value for key, value in os.environ.items() if not key.startswith("VIPS_")}
    env.update(
        VIPS_CONCURRENCY="2", VIPS_DISC_THRESHOLD="1099511627776",
        TMPDIR=str(scratch), TMP=str(scratch), TEMP=str(scratch),
        PYTHONDONTWRITEBYTECODE="1",
    )
    try:
        subprocess.run(
            [sys.executable, "-m", "mcp_tools.worker", str(scratch)],
            input=json.dumps(payload).encode(), stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, cwd=SERVER_DIR, env=env,
            timeout=remaining(deadline), check=True,
        )
        with (scratch / "result.json").open("rb") as reply:
            data = reply.read(65537)
        if len(data) > 65536:
            raise ValueError("Oversized result")
        return json.loads(data)
    except subprocess.TimeoutExpired as exc:
        raise ToolError("native_failure", "The image job reached its deadline.") from exc
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise ToolError("native_failure", "The image worker did not complete.") from exc


def run_file(name, request, roots, source, destination, deadline, pixels_left, bytes_left):
    input_root, output_root = roots
    path = output_path(output_root, destination) if destination is not None else None
    with tempfile.TemporaryDirectory(prefix="vips-mcp-") as work:
        scratch = Path(work).resolve()
        codec = snapshot(input_root, source, scratch, request.page_index, deadline)
        result = invoke_worker(
            scratch,
            {
                "operation": name,
                "request": request.model_dump(exclude={"input_path", "output_file"}),
                "codec": codec,
                "pixel_limit": pixels_left,
                "byte_limit": min(bytes_left, MAX_OUTPUT_BYTES),
            },
            deadline,
        )
        pixels = result.pop("input_pixels", 0)
        if result["status"] == "error" or path is None:
            return result, pixels, 0
        staged = scratch / "output"
        size = staged.stat().st_size
        if not 0 < size <= min(bytes_left, MAX_OUTPUT_BYTES):
            raise ToolError("invalid_input", "The output exceeded its byte limit.")
        try:
            publish(staged, path, min(bytes_left, MAX_OUTPUT_BYTES), deadline)
        except ToolError as exc:
            return exc.response(), pixels, 0
        result["output_file"] = destination.as_posix()
        return result, pixels, size


def destinations(request, inputs, batch):
    if not isinstance(request, ImageOutput):
        return [None] * len(inputs)
    relative = local_path(request.output_file)
    codec = getattr(request, "output_format", "png")
    extensions = EXTENSIONS[codec]
    if not batch:
        if relative.suffix.lower() not in extensions:
            raise ToolError("invalid_input", "The output extension does not match the output format.")
        return [relative]
    outputs = [relative / (source.stem + extensions[0]) for source in inputs]
    names = {os.path.normcase(os.fspath(path)) for path in outputs}
    if len(names) != len(outputs):
        raise ToolError("conflict", "Multiple inputs have the same output name.")
    return outputs


def run_job(name, request):
    if not JOBS.acquire(blocking=False):
        raise ToolError("native_failure", "The server already has two active jobs.")
    deadline = time.monotonic() + JOB_SECONDS
    try:
        try:
            roots = tuple(
                Path(os.environ.get(key, ".")).resolve()
                for key in ("VIPS_MCP_INPUT_ROOT", "VIPS_MCP_OUTPUT_ROOT")
            )
        except (OSError, RuntimeError) as exc:
            raise ToolError("native_failure", "The configured roots cannot be resolved.") from exc
        path = local_path(request.input_path, pattern=True)
        inputs, batch = discover(roots[0], path, deadline)
        outputs = destinations(request, inputs, batch)
        results = []
        pixels_left, bytes_left = MAX_BATCH_PIXELS, MAX_BATCH_BYTES
        for source, destination in zip(inputs, outputs):
            try:
                remaining(deadline)
                result, pixels, size = run_file(
                    name, request, roots, source, destination,
                    min(deadline, time.monotonic() + FILE_SECONDS), pixels_left, bytes_left,
                )
                pixels_left -= pixels
                bytes_left -= size
            except ToolError as exc:
                result = exc.response()
            except OSError:
                result = ToolError("native_failure", "The image job could not access its files.").response()
            if not batch:
                return result
            results.append({"input_path": source.as_posix(), **result})
        status = "ok" if all(result["status"] == "ok" for result in results) else "partial"
        return {"status": status, "results": results}
    finally:
        JOBS.release()
