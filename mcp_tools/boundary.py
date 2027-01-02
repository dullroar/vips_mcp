"""Validate filesystem access, limit jobs, and publish completed images."""

import ctypes
import errno
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import unicodedata
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import mcp_fs_policy as fs

from .contracts import (
    EXTENSIONS, ContactSheet, DirectoryOutput, ExtractPage, ImageOutput, Overlay,
    MAX_BATCH_FILES, MAX_BATCH_PIXELS, MAX_REVIEW_BYTES, PrepareBatch, ReviewImages,
    TiledTiff, ToolError,
)

MIB = 1024 * 1024
MAX_SOURCE_BYTES = 64 * MIB
MAX_OUTPUT_BYTES = 128 * MIB
MAX_BATCH_BYTES = 256 * MIB
MAX_SCRATCH_BYTES = 512 * MIB
MAX_DIRECTORY_ENTRIES = 4096
FILE_SECONDS = 30
JOB_SECONDS = 120
WEBP_VERIFY_SECONDS = 1800
JOBS = threading.BoundedSemaphore(2)
SERVER_DIR = Path(__file__).resolve().parents[1]


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise ToolError("native_failure", "The image job reached its deadline.")
    return seconds


def reserved_component(part):
    # A basename glob is syntax. Check device names on literal components
    # and again on each actual directory match before opening it.
    base = part.split(".")[0].rstrip()
    return bool(re.fullmatch(r"CON|PRN|AUX|NUL|CONIN[$]|CONOUT[$]|(?:COM|LPT)[0-9¹²³]", base, re.I))


def check_length(value):
    try:
        if len(value.encode("utf-8")) > 512:
            raise ToolError("invalid_input", "The local path exceeds 512 bytes.")
    except UnicodeError as exc:
        raise ToolError("invalid_input", "Use a UTF-8 local path.") from exc


def local_path(value, *, pattern=False):
    check_length(value)
    parts = value.split("/")
    forbidden = '[]:\\"<>|' if pattern else '[]:\\"<>|*?'
    if (
        any(part in {"", ".", ".."} or part.endswith((" ", ".")) for part in parts)
        or any(char in forbidden or ord(char) < 32 or ord(char) == 127 for char in value)
        or any(reserved_component(part) for part in parts)
        or (pattern and any("*" in part or "?" in part for part in parts[:-1]))
    ):
        raise ToolError("invalid_input", "Use a local path without native options.")
    return Path(*parts)


def configured(*, output=False):
    key = "VIPS_MCP_OUTPUT_ROOT" if output else "VIPS_MCP_INPUT_ROOT"
    return [Path(os.environ[key])] if key in os.environ else None


def locate(value, *, output=False, pattern=False, directory=False):
    check_length(value)
    if not directory and value.endswith(("/", "\\")):
        raise ToolError("invalid_input", "Supply a file name.")
    root, relative = fs.locate(value, output=output, roots=configured(output=output), glob=pattern)
    if not directory or relative != Path("."):
        local_path(relative.as_posix(), pattern=pattern)
    return root, relative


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


def scan(root, parent_path, deadline, matches_name):
    parent = inside(root, parent_path)
    matches = []
    try:
        with directory(parent) as fd, os.scandir(fd if fd is not None else parent) as entries:
            for count, item in enumerate(entries, 1):
                remaining(deadline)
                if count > MAX_DIRECTORY_ENTRIES:
                    raise ToolError("invalid_input", "The batch directory exceeds the scan limit.")
                try:
                    fs.check(parent / item.name, discover=True)
                except fs.Denied:
                    continue
                if matches_name(item):
                    matches.append(parent_path / item.name)
                    if len(matches) > MAX_BATCH_FILES:
                        raise ToolError("invalid_input", "A batch can contain at most 32 files.")
    except OSError as exc:
        raise ToolError("invalid_input", "The batch directory cannot be read.") from exc
    return sorted(matches, key=Path.as_posix)


def discover(root, path, deadline):
    if not any(char in path.name for char in "*?"):
        return [path], False
    matches = scan(root, path.parent, deadline, lambda item: fnmatch.fnmatchcase(item.name, path.name))
    if not matches:
        raise ToolError("invalid_input", "The input pattern did not match any files.")
    return matches, True


def identify(prefix):
    if prefix.startswith(b"BM"):
        return "bmp"
    if prefix[:2] in (b"P5", b"P6") and prefix[2:3].isspace():
        return "ppm"
    if prefix[4:8] == b"ftyp" and prefix[8:12] in (b"heic", b"heix", b"hevc", b"hevx"):
        return "heic"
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


@contextmanager
def open_input(root, path):
    local_path(path.as_posix())
    fs.check(root / path)
    source = inside(root, path)
    try:
        with directory(source.parent) as fd:
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
            flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            if not stat.S_ISREG(os.stat(entry(source, fd), dir_fd=fd, follow_symlinks=False).st_mode):
                raise ToolError("invalid_input", "The input must be a regular file.")
            with os.fdopen(os.open(entry(source, fd), flags, dir_fd=fd), "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ToolError("invalid_input", "The input must be a regular file.")
                yield stream
    except OSError as exc:
        raise ToolError("invalid_input", "The input file cannot be read.") from exc


def snapshot(root, path, scratch, page, deadline, *, stem="source", allowed=None, budget=MAX_SCRATCH_BYTES):
    with open_input(root, path) as stream:
        limit = min(MAX_SOURCE_BYTES, budget)
        if not 0 < os.fstat(stream.fileno()).st_size <= limit:
            raise ToolError("invalid_input", "Use a regular input file up to 64 MiB.")
        codec = identify(stream.read(12))
        if allowed is not None and codec not in allowed:
            raise ToolError("unsupported_capability", "This tool does not support the input format.")
        if page and codec in {"jpeg", "png"}:
            raise ToolError("invalid_input", "This format supports only page 0.")
        stream.seek(0)
        with (scratch / f"{stem}.{codec}").open("xb") as target:
            copy_bounded(stream, target, limit, deadline)
    return codec


def discover_recipe(root, path, deadline):
    def recognized(item):
        if not item.is_file(follow_symlinks=False) and not item.is_symlink():
            return False
        try:
            with open_input(root, path / item.name) as source:
                identify(source.read(12))
        except ToolError:
            # Known image names with unreadable or invalid content need a per-file error.
            return Path(item.name).suffix.lower() in {
                ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".gif", ".webp", ".bmp", ".pgm", ".ppm", ".heic",
            }
        return True

    return scan(root, path, deadline, recognized)


def output_path(root, relative):
    local_path(relative.as_posix())
    fs.check(root / relative, output=True)
    path = output_directory(root, relative.parent) / relative.name
    if os.path.lexists(path):
        raise ToolError("conflict", "The output already exists.")
    return path


def output_directory(root, relative):
    path = inside(root, relative)
    for parent in (path, *path.parents):
        if os.path.lexists(parent) and not parent.is_dir():
            raise ToolError("invalid_input", "The output directory is invalid.")
        if parent == root:
            break
    return path


def check_extension(relative, extensions):
    if relative.suffix.lower() not in extensions:
        raise ToolError("invalid_input", "Required output extension: " + " or ".join(extensions))


def preflight_publish(request):
    """Check the actual no-replace mechanism without creating the destination."""
    root, relative = locate(request.output_file, output=True)
    check_extension(relative, EXTENSIONS["png"])
    path = output_path(root, relative)
    try:
        with directory(path.parent) as fd:
            probes = [entry(path.with_name(f".vips-{uuid.uuid4().hex}"), fd) for _ in range(2)]
            handle = os.open(probes[0], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
            original = os.fstat(handle)
            os.close(handle)
            try:
                fs.publish(*probes, dir_fd=fd)
                if os.path.lexists(path):
                    raise ToolError("conflict", "The output already exists.")
            finally:
                for probe in reversed(probes):
                    try:
                        details = os.stat(probe, dir_fd=fd, follow_symlinks=False)
                        if os.path.samestat(details, original):
                            os.unlink(probe, dir_fd=fd)
                    except FileNotFoundError:
                        pass
    except FileNotFoundError as exc:
        raise ToolError("invalid_input", "Create the output directory before preflight.") from exc
    except OSError as exc:
        if exc.errno in {errno.EACCES, errno.EPERM, errno.EROFS}:
            raise ToolError("permission_denied", "Destination permissions prevent publication.") from exc
        raise ToolError("native_failure", "The publication probe failed.") from exc
    return {"status": "ok", "operation": request.operation, "extension": ".png", "publishable": True}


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
                fs.publish(temp_entry, entry(path, fd), dir_fd=fd)
            finally:
                try:
                    os.unlink(temp_entry, dir_fd=fd)
                except FileNotFoundError:
                    pass  # The filesystem required a no-replace rename.
    except FileExistsError as exc:
        raise ToolError("conflict", "The output already exists.") from exc
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise ToolError("invalid_input", "The output directory is invalid.") from exc
        if exc.errno in {errno.EACCES, errno.EPERM}:
            raise ToolError("native_failure", "Publication denied by destination permissions.") from exc
        raise ToolError("native_failure", "The output could not be published.") from exc


def rename_directory(source, target, fd):
    """Publish a directory without replacing even an empty destination."""
    if os.name == "nt":
        os.rename(source, target)
        return
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename = getattr(libc, "renameatx_np", None)
        flags = 4  # RENAME_EXCL
    else:
        rename = getattr(libc, "renameat2", None)
        flags = 1  # RENAME_NOREPLACE
    if rename is None:
        raise ToolError("unsupported_capability", "Atomic directory publication is unavailable.")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(fd, os.fsencode(source.name), fd, os.fsencode(target.name), flags):
        error = ctypes.get_errno()
        if error in {errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP}:
            raise ToolError("unsupported_capability", "Atomic directory publication is unavailable.")
        raise OSError(error, os.strerror(error))


def publish_directory(staged, path, limit, deadline):
    files = sorted(file for file in staged.rglob("*") if file.is_file())
    sizes = [file.stat().st_size for file in files]
    total = sum(sizes)
    if not files or any(not 0 < size <= MAX_OUTPUT_BYTES for size in sizes) or total > limit:
        raise ToolError("invalid_input", "The output exceeded its byte limit.")
    try:
        with directory(path.parent, create=True) as fd:
            temporary = path.with_name(f".vips-{uuid.uuid4().hex}")
            temp_entry = entry(temporary, fd)
            os.mkdir(temp_entry, 0o700, dir_fd=fd)
            created_files, created_dirs = [], []
            try:
                for file, size in zip(files, sizes):
                    relative = file.relative_to(staged)
                    target = Path(temp_entry) / relative
                    for parent in reversed(list(relative.parents)[:-1]):
                        parent_entry = Path(temp_entry) / parent
                        if parent_entry not in created_dirs:
                            os.mkdir(parent_entry, dir_fd=fd)
                            created_dirs.append(parent_entry)
                    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                    descriptor = os.open(target, flags, 0o600, dir_fd=fd)
                    created_files.append(target)
                    with os.fdopen(descriptor, "wb") as output, file.open("rb") as source:
                        copy_bounded(source, output, size, deadline)
                remaining(deadline)
                rename_directory(temporary, path, fd)
            except BaseException:
                for target in created_files:
                    os.unlink(target, dir_fd=fd)
                for target in reversed(created_dirs):
                    os.rmdir(target, dir_fd=fd)
                os.rmdir(temp_entry, dir_fd=fd)
                raise
    except FileExistsError as exc:
        raise ToolError("conflict", "The output already exists.") from exc
    except OSError as exc:
        raise ToolError("native_failure", "The output directory could not be published.") from exc
    return total


def invoke_worker(scratch, payload, deadline):
    # Use fixed limits even when the server has other libvips settings.
    env = {key: value for key, value in os.environ.items() if not key.startswith("VIPS_")}
    env.update(
        VIPS_CONCURRENCY="2", VIPS_DISC_THRESHOLD="1099511627776",
        TMPDIR=str(scratch), TMP=str(scratch), TEMP=str(scratch),
        PYTHONDONTWRITEBYTECODE="1",
    )
    try:
        payload.setdefault("heif_fallback", os.environ.get("VIPS_MCP_HEIF_FALLBACK", "pillow-heif") == "pillow-heif"
                           and importlib.util.find_spec("pillow_heif") is not None)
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
    except subprocess.CalledProcessError as exc:
        raise ToolError("native_failure", "The decoder worker exited unsuccessfully.") from exc
    except (OSError, ValueError) as exc:
        raise ToolError("native_failure", "The image worker did not complete.") from exc


def review_decoder(state, deadline):
    """Probe a synthetic primary once, after an authorized HEIC snapshot."""
    if "report" not in state:
        # A failed attempt leaves a null report. Do not retain the exception.
        state["report"] = None
        with tempfile.TemporaryDirectory(prefix="vips-probe-") as work:
            caps = invoke_worker(Path(work), {"operation": "capabilities"}, deadline)
        native = caps["formats"]["heic"] == "decoded"
        fallback = caps["heic_fallback"]
        selected = "pillow-heif" if fallback["decoded"] else "libvips" if native else None
        state["report"] = {
            "native": native, "fallback_configured": fallback["configured"],
            "fallback_decoded": fallback["decoded"], "selected": selected,
        }
    if state["report"] is None:
        raise ToolError("native_failure", "The HEIC decoder check failed.")
    return state["report"]["selected"]


def run_file(name, request, roots, source, destination, deadline, pixels_left, bytes_left,
             *, input_budget=MAX_SCRATCH_BYTES, heic=None):
    input_root, output_root = roots
    path = output_path(output_root, destination) if destination is not None else None
    dry_run = isinstance(request, (PrepareBatch, ReviewImages)) and request.dry_run
    if isinstance(request, PrepareBatch):
        options = request.recipe.model_dump()
    elif isinstance(request, ReviewImages):
        options = {"width": request.width, "height": None, "mode": "fit", "allow_upscale": False,
                   "max_input_pixels": request.max_input_pixels}
    else:
        options = request.model_dump(exclude={
            "input_path", "output_file", "input_paths", "overlay_path", "output_directory",
        })
    options.setdefault("page_index", 0)
    directory_result = isinstance(request, DirectoryOutput)
    with tempfile.TemporaryDirectory(prefix="vips-mcp-") as work:
        scratch = Path(work).resolve()
        sources = {}
        if isinstance(request, ContactSheet):
            # Reserve space for the encoded sheet and its worker response.
            budget = MAX_SCRATCH_BYTES - MAX_OUTPUT_BYTES - 65_536
            for index, member in enumerate(source):
                stem = f"tile-{index}"
                if member is None:
                    sources[stem] = None
                    continue
                codec = snapshot(*member, scratch, 0, deadline, stem=stem, budget=budget)
                if codec == "heic":
                    raise ToolError("unsupported_capability", "Create and verify a PNG thumbnail for HEIC first.")
                sources[stem] = codec
                budget -= (scratch / f"{stem}.{codec}").stat().st_size
        else:
            allowed = {"tiff", "gif", "webp"} if isinstance(request, ExtractPage) else None
            codec = snapshot(input_root, source, scratch, options["page_index"], deadline,
                             allowed=allowed, budget=input_budget)
            sources["source"] = codec
            if isinstance(request, Overlay):
                overlay_root, overlay = locate(request.overlay_path)
                sources["overlay"] = snapshot(overlay_root, overlay, scratch, 0, deadline,
                                              stem="overlay", allowed={"png"})
        decoder = {}
        evidence = {}
        if heic is not None and sources.get("source") == "heic":
            selected = review_decoder(heic, deadline)
            with (scratch / "source.heic").open("rb") as stream:
                sha = hashlib.sha256()
                while chunk := stream.read(MIB):
                    remaining(deadline)
                    sha.update(chunk)
            evidence = {"source_sha256": sha.hexdigest(), "decoder": selected}
            if not selected:
                problem = ToolError("unsupported_capability", "Enable a tested HEIC decoder or use a verified prior preview.")
                return {**problem.response(), **evidence, "reason": "decoder_unavailable"}, 0, 0
            decoder["heif_fallback"] = selected == "pillow-heif"
        result = invoke_worker(
            scratch,
            {
                **decoder,
                "operation": name,
                "request": options,
                "dry_run": dry_run,
                "codec": sources.get("source"),
                "assets": {stem: codec for stem, codec in sources.items() if stem != "source"},
                "pixel_limit": pixels_left,
                "byte_limit": min(bytes_left, MAX_BATCH_BYTES if directory_result else MAX_OUTPUT_BYTES),
                "file_byte_limit": MAX_OUTPUT_BYTES,
            },
            deadline,
        )
        result.update(evidence)
        pixels = result.pop("input_pixels", 0)
        if result["status"] != "ok" or path is None:
            return result, pixels, 0
        # The destination copy can be as large as the worker output. Release
        # the inputs and response before creating it.
        for stem, codec in sources.items():
            if codec is not None:
                (scratch / f"{stem}.{codec}").unlink()
        (scratch / "result.json").unlink()
        if directory_result:
            try:
                size = publish_directory(scratch / "output", path, bytes_left, deadline)
            except ToolError as exc:
                return exc.response(), pixels, 0
            result["output_directory"] = destination.as_posix()
            if "descriptor" in result:
                result["descriptor"] = (destination / result["descriptor"]).as_posix()
            for channel in result.get("channels", []):
                channel["output_file"] = (destination / channel["output_file"]).as_posix()
            return result, pixels, size
        result["output_file"] = destination.as_posix()
        if dry_run:
            return result, pixels, 0
        staged = scratch / "output"
        size = staged.stat().st_size
        if not 0 < size <= min(bytes_left, MAX_OUTPUT_BYTES):
            raise ToolError("invalid_input", "The output exceeded its byte limit.")
        try:
            publish(staged, path, min(bytes_left, MAX_OUTPUT_BYTES), deadline)
        except ToolError as exc:
            return exc.response(), pixels, 0
        return result, pixels, size


def destinations(request, inputs, batch):
    if isinstance(request, PrepareBatch):
        output_root, relative = locate(request.output_directory, output=True, directory=True)
        output_directory(output_root, relative)
        codec = request.recipe.output_format
    elif isinstance(request, DirectoryOutput):
        output_root, relative = locate(request.output_directory, output=True, directory=batch)
        if not batch:
            return output_root, [relative]
        output_directory(output_root, relative)
        codec = None
    elif isinstance(request, (ImageOutput, ContactSheet)):
        output_root, relative = locate(request.output_file, output=True, directory=batch)
        codec = "tiff" if isinstance(request, TiledTiff) else getattr(request, "output_format", "png")
    else:
        return None, [None] * len(inputs)
    extensions = EXTENSIONS[codec] if codec else ("",)
    if not batch:
        check_extension(relative, extensions)
        return output_root, [relative]
    outputs = [relative / (source.stem + extensions[0]) for source in inputs]
    names = {unicodedata.normalize("NFC", path.as_posix()).casefold() for path in outputs}
    if len(names) != len(outputs):
        raise ToolError("conflict", "Multiple inputs have the same output name.")
    return output_root, outputs


def policy_error(exc):
    code = exc.code if exc.code in {"hydration_required", "hydration_limit"} else "invalid_input"
    return ToolError(code, exc.code).response()


def review_images(request, deadline):
    """Preflight all paths before publication. Charge repeated sources independently."""
    out_root, folder = locate(request.output_directory, output=True, directory=True)
    output_directory(out_root, folder)
    rows = []
    pending = []
    heic = {}
    for index in range(request.start_index, len(request.input_paths)):
        destination = folder / f"review-{index + 1:04}.png"
        row = {"index": index, "status": "deferred"}
        rows.append(row)
        try:
            remaining(deadline)
            root, source = locate(request.input_paths[index])
            row.update(input_root=str(root), input_path=source.as_posix())
            details = inside(root, source).stat()
            if not stat.S_ISREG(details.st_mode) or not 0 < details.st_size <= min(
                MAX_SOURCE_BYTES, request.max_input_bytes
            ):
                raise ToolError("invalid_input", "The input is invalid or exceeds the input byte limit.")
            row["input_bytes"] = details.st_size
            output_path(out_root, destination)
            pending.append((row, root, source, destination))
        except fs.Denied as exc:
            row.update(policy_error(exc))
        except ToolError as exc:
            row.update(exc.response())
        except OSError:
            row.update(ToolError("invalid_input", "The input file cannot be read.").response())

    pixels_left = request.max_input_pixels
    input_left = request.max_input_bytes
    output_left = MAX_BATCH_BYTES
    next_index = None
    for row, root, source, destination in pending:
        if row["input_bytes"] > input_left:
            next_index = row["index"]
            break
        input_left -= row["input_bytes"]
        try:
            remaining(deadline)
            result, pixels, size = run_file(
                "review_images", request, (root, out_root), source, destination,
                min(deadline, time.monotonic() + FILE_SECONDS), pixels_left, output_left,
                input_budget=row["input_bytes"], heic=heic,
            )
            if result["status"] == "deferred":
                next_index = row["index"]
                break
            pixels_left -= pixels
            output_left -= size
            row.update(result)
        except fs.Denied as exc:
            row.update(policy_error(exc))
        except ToolError as exc:
            row.update(exc.response())
        except OSError:
            row.update(ToolError("native_failure", "The image job could not access its files.").response())
    return {
        "status": "ok" if all(row["status"] == "ok" for row in rows) else "partial",
        "dry_run": request.dry_run, "output_root": str(out_root), "results": rows,
        "heic_decoder": heic.get("report"),
        "next_index": next_index, "input_pixels": request.max_input_pixels - pixels_left,
        "reserved_input_bytes": request.max_input_bytes - input_left,
        "published_bytes": MAX_BATCH_BYTES - output_left,
    }


def compare_renderings(request, deadline):
    rows, state = [], {}
    for pair in request.pairs[request.offset:request.offset + request.limit]:
        ids = [pair.left.source_id, pair.right.source_id]
        uid = hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode()).hexdigest()
        row = dict(pair_id=uid, original="unknown", removal_authorized=False, reasons=[])
        rows.append(row)
        stop = min(deadline, time.monotonic() + FILE_SECONDS)
        with tempfile.TemporaryDirectory(prefix="vips-pair-") as work:
            scratch = Path(work)
            assets = {}
            for side, item in (("left", pair.left), ("right", pair.right)):
                facts = row[side] = dict(source_id=item.source_id)
                try:
                    root, path = locate(item.path)
                    codec = snapshot(root, path, scratch, 0, stop, stem=side, allowed={"jpeg", "heic", "png", "webp"})
                    source = scratch / f"{side}.{codec}"
                    with source.open("rb") as f:
                        digest = hashlib.file_digest(f, "sha256").hexdigest()
                    facts.update(format=codec, sha256=digest, bytes=source.stat().st_size)
                    if path.suffix.lower() not in {"jpeg": (".jpg", ".jpeg"), "heic": (".heic", ".heif"),
                                                   "png": (".png",), "webp": (".webp",)}[codec]:
                        row["reasons"].append(side + "_extension_mismatch")
                    assets[side] = codec
                except (ToolError, fs.Denied, OSError) as exc:
                    row["reasons"].append(side + "_" + getattr(exc, "code", "unreadable"))
            if len(assets) < 2:
                row["status"] = "error"
                continue
            try:
                decoder = review_decoder(state, stop) if "heic" in assets.values() else "libvips"
                if not decoder:
                    raise ToolError("unsupported_capability", "No HEIC decoder available.")
                result = invoke_worker(scratch, dict(operation="compare_renderings", assets=assets,
                                                     heif_fallback=decoder == "pillow-heif"), stop)
                if result["status"] != "ok":
                    raise ToolError(result["code"], "Comparison failed.")
                for side in assets:
                    row[side].update(result[side])
                row.update(status="ok", assessment=result["assessment"])
                row["reasons"].extend(result["reasons"])
            except ToolError as exc:
                row.update(status="error")
                row["reasons"].append(exc.code)
    end = request.offset + len(rows)
    return dict(status="ok" if all(r["status"] == "ok" for r in rows) else "partial",
                results=rows, total=len(request.pairs), next_offset=end if end < len(request.pairs) else None,
                heic_decoder=state.get("report"))


def pair_identity(path):
    # Discovery checks reject links even when a link stays inside the grant.
    fs.check(path, discover=True)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ToolError("invalid_input", "Use separate regular files without links.")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def pair_digest(stream, deadline):
    digest = hashlib.sha256()
    while chunk := stream.read(MIB):
        remaining(deadline)
        if stream.tell() > MAX_SOURCE_BYTES:
            raise ToolError("invalid_input", "A file exceeded its byte limit.")
        digest.update(chunk)
    return dict(size=stream.tell(), sha256=digest.hexdigest())


def verify_webp_pixels(request, deadline):
    # The server removes these options before request validation and enters scope.
    scope = fs._request.get() or {}
    if any(scope.get(key) for key in ("include_hidden", "allow_hydration", "allow_appdata_write")):
        raise ToolError("invalid_input", "Use standard read access for this pair.")
    for value in (request.source, request.final):
        if local_path(value).parts[0] == "~":
            raise ToolError("invalid_input", "Use exact relative paths.")
    root, source = locate(request.source)
    other, final = locate(request.final)
    if root != other or source == final:
        raise ToolError("invalid_input", "Use two files under one input root.")

    with tempfile.TemporaryDirectory(prefix="vips-pixels-") as work:
        scratch = Path(work).resolve()
        budget = MAX_SCRATCH_BYTES - 65_536
        identities = {path: pair_identity(root / path) for path in (source, final)}
        assets, files = {}, {}
        for stem, path, allowed, expected in (
            ("source", source, {"jpeg", "png"}, request.source_sha256),
            ("final", final, {"webp"}, request.final_sha256),
        ):
            codec = snapshot(root, path, scratch, 0, deadline, stem=stem, allowed=allowed, budget=budget)
            with (scratch / f"{stem}.{codec}").open("rb") as stream:
                files[path] = pair_digest(stream, deadline)
            if files[path]["sha256"] != expected or pair_identity(root / path) != identities[path]:
                raise ToolError("invalid_input", "The file does not match its pinned identity.")
            budget -= files[path]["size"]
            assets[stem] = codec

        result = invoke_worker(scratch, dict(operation="verify_webp_pixels", assets=assets,
                                             staged=request.preview_sha256 is None,
                                             pixel_limit=MAX_BATCH_PIXELS), deadline)
        if result["status"] == "error":
            return result
        proof = "encoder" if request.preview_sha256 is None else "pixels"
        if result["status"] != "ok" or not result.get("reader") or not result.get(proof):
            raise ToolError("native_failure", "The worker returned incomplete evidence.")
        # A successful decode of a snapshot cannot cover a later edit or replacement.
        for path, identity in identities.items():
            if pair_identity(root / path) != identity:
                raise ToolError("invalid_input", "A file changed during verification.")
            with open_input(root, path) as stream:
                if pair_digest(stream, deadline) != files[path]:
                    raise ToolError("invalid_input", "A file changed during verification.")
        if any(pair_identity(root / path) != identity for path, identity in identities.items()):
            raise ToolError("invalid_input", "A file changed during verification.")
        remaining(deadline)
        if request.preview_sha256 is None:
            return dict(status="ok", encoder=result["encoder"], pixel_reader=result["reader"],
                        staged=files[final])
        return dict(status="ok", pixels=dict(
            status="verified", preview_sha256=request.preview_sha256,
            source_sha256=files[source]["sha256"], final_sha256=files[final]["sha256"],
            reader=result["reader"], **result["pixels"],
        ))


def run_job(name, request):
    if not JOBS.acquire(blocking=False):
        raise ToolError("native_failure", "The server already has two active jobs.")
    deadline = time.monotonic() + (WEBP_VERIFY_SECONDS if name == "verify_webp_pixels" else JOB_SECONDS)
    try:
        if name == "verify_webp_pixels":
            try:
                return verify_webp_pixels(request, deadline)
            except OSError as exc:
                raise ToolError("native_failure", "Cannot read the WebP pair.") from exc
        if name == "list_roots":
            return {"status": "ok", **fs.list_roots(inputs=configured(), outputs=configured(output=True))}
        if name == "preflight_publish":
            return preflight_publish(request)
        if name == "compare_renderings":
            return compare_renderings(request, deadline)
        if isinstance(request, ReviewImages):
            return review_images(request, deadline)
        if name in {"capabilities", "list_image_formats"}:
            with tempfile.TemporaryDirectory(prefix="vips-probe-") as work:
                result = invoke_worker(Path(work), {"operation": "capabilities", "conversions": True},
                                       min(deadline, time.monotonic() + FILE_SECONDS))
                conversions = result.pop("conversions")
                limits = {"files": MAX_BATCH_FILES, "entries": MAX_DIRECTORY_ENTRIES,
                          "file_bytes": MAX_SOURCE_BYTES, "batch_pixels": MAX_BATCH_PIXELS,
                          "output_bytes": MAX_OUTPUT_BYTES, "batch_output_bytes": MAX_BATCH_BYTES}
                if name == "list_image_formats":
                    return dict(conversions, limits=limits)
                result.update(fs.list_roots(inputs=configured(), outputs=configured(output=True)))
                result["output_extensions"] = {
                    key: list(EXTENSIONS["png"]) for key in ("crop_image", "create_contact_sheet")
                }
                result["output_extensions"]["convert_image"] = [
                    ext for codec in conversions["outputs"] for ext in EXTENSIONS[codec]
                ]
                result["handoff"] = "Check output_file with metadata.read_metadata under its input root."
                result["limits"] = dict(limits, review_input_bytes=MAX_REVIEW_BYTES)
                result["conversions"] = conversions
                return result
        recipe = isinstance(request, PrepareBatch)
        if recipe:
            input_root, path = locate(request.input_directory, directory=True)
            inputs, batch = discover_recipe(input_root, path, deadline), True
        elif isinstance(request, ContactSheet):
            input_root = None  # Each tile can have a different authorized root.
            tiles = [locate(value) if value is not None else None for value in request.input_paths]
            if request.order == "path":
                tiles.sort(key=lambda pair: (pair[0] / pair[1]).as_posix())
            inputs = [tiles]
            batch = False
        else:
            input_root, path = locate(request.input_path, pattern=True)
            inputs, batch = discover(input_root, path, deadline)
        output_root, outputs = destinations(request, inputs, batch)
        roots = input_root, output_root
        heic = {} if name in {"convert_image", "prepare_image_batch"} else None
        results = []
        pixels_left, bytes_left = MAX_BATCH_PIXELS, MAX_BATCH_BYTES
        for source, destination in zip(inputs, outputs):
            try:
                remaining(deadline)
                result, pixels, size = run_file(
                    name, request, roots, source, destination,
                    min(deadline, time.monotonic() + FILE_SECONDS), pixels_left, bytes_left, heic=heic,
                )
                pixels_left -= pixels
                bytes_left -= size
            except ToolError as exc:
                result = exc.response()
            except OSError:
                result = ToolError("native_failure", "The image job could not access its files.").response()
            if name == "get_info":
                result.update(input_root=str(input_root), input_path=source.as_posix())
            if not batch:
                return result
            item = {"input_path": source.as_posix(), **result}
            if recipe:
                item["output_file"] = destination.as_posix()
            results.append(item)
        status = "ok" if all(result["status"] == "ok" for result in results) else "partial"
        response = {"status": status, "results": results}
        if recipe:
            response["dry_run"] = request.dry_run
        return response
    finally:
        JOBS.release()
