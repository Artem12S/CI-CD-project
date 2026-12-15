# CI-DI-Project
# Copyright 2026 team-orangeBlue. All rights reserved.
# Copyright 2026 CI-DI contributors. All rights reserved.

# Code to create artifact archives for CI workflows

from pathlib import Path
from errors import ProjectToolError
import shutil # file management
from tempfile import NamedTemporaryFile # Temporary directories
import tarfile
import zipfile
from project_files import project_entries
import logging

# TODO OBG: catch absence of these utilities
tar_bin = shutil.which("tar")
gzip_bin = shutil.which("gzip")
xz_bin = shutil.which("xz")
bzip2_bin = shutil.which("bzip2")
zip_bin = shutil.which("zip")
lz4_bin = shutil.which("lz4")
zstd_bin = shutil.which("zstd")

logger = logging.getLogger(__name__)

# Error to raise
class ArchiveError(ProjectToolError):
    """Archive creation was unsuccessful"""

# Files to drop by default
DEFAULT_PATTERNS = (
    "id_rsa", "id_dsa", "id_ed25519", "id_ecdsa", ".env",
    "*.key", "*.pem", "*.log", ".git", ".ci-archive-*.part",
)

def _archive_entries(project, excluded_paths, patterns):
    """Selectively choose paths to be provided as part of the artifact (combine dropped files + folders)
    :param project: Root directory
    :param excluded_paths: Folders to drop
    :param patterns: File names (in glob) to drop
    Returns archive path
    """
    masks = DEFAULT_PATTERNS + patterns
    for path in project_entries(project, excluded_paths, masks):
        if path.name.startswith(".env.") and path.name != ".env.example":
            continue
        yield path, path.relative_to(project).as_posix()

# Archiving low-level wrappers

def _write_tar(stream, mode, entries):
    """Write tarball with compression
    
    :param stream: File stream to write
    :param mode: Write mode (incl. compression)
    :param entries: Files to put in
    raise tarfile.TarError: tar format error
    raise OSError: no access
    """
    # QoL: it would be more interesting to call tar with z/J/j/Z
    # Pack everything into .tar and compress that instead
    
    # Alternate implementation
    '''if subprocess.run([tar_bin, "--help"], stdout=subprocess.DEVNULL).returncode != 0:
            logger.error("You do not have functional tar - install tar or try using zip instead")
            raise ArchiveError
    if subprocess.run(f"{tar_bin} cf /tmp/CI-artifact/artifact.tar -C {str(tempPath)} .".split()).returncode != 0:
            logger.error("tar has failed")
            raise ArchiveError
    shutil.rmtree(str(tempPath))'''
    # there is a bug with gzip for some reason and idk why
    if "gz" not in mode:
        with tarfile.open(fileobj=stream, mode=mode) as archive:
            for path, name in entries:
                # cannot use recursion to avoid putting in blacklisted files
                # CHECK: aren't they already removed..?
                archive.add(path, arcname=name, recursive=False)
    else:
        with tarfile.open(fileobj=stream, name='artifact.tar', mode=mode) as archive:
            for path, name in entries:
                # cannot use recursion to avoid putting in blacklisted files
                # CHECK: aren't they already removed..?
                archive.add(path, arcname=name, recursive=False)

def _write_archive(stream, archive_format, entries):
    """Pack archive
    :param stream: File stream
    :param archive_format: Archive format as defined, see create_archive()
    :param entries: Paths to pack
    raise ArchiveError: unknown archive
    raise OSError: no access
    """
    match archive_format:
        case "gz" | "xz" | "bz2" | "zst":
            _write_tar(stream, "w:" + archive_format, entries)
        case "zip":
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
                for path, name in entries:
                    archive.write(path, name)
        case "lz4":
            import lz4.frame
            with lz4.frame.open(stream, "wb") as compressed:
                _write_tar(compressed, "w|", entries)
        case _:
            raise ArchiveError("Unknown archive format") # This should NEVER happen since the check for the archive format resets it back to gz!

def create_archive(
    artifactInput: Path,
    artifactOutput: Path,
    archiveFormat: str="gz",
    excludedPaths: tuple[Path, ...] = (),
    excludedFilesByPattern: tuple[str, ...] = (),
) -> Path:
    '''
    Create output artifact archive from provided path in requested format with requested files and other miscellaneous changes
    :param artifactInput: Root path (directory) of all the files that are supposed to be put into the archive
    :param artifactOutput: Output path for the archive
    :param archiveFormat: Archive format - one of "gz"/"xz"/"bz2"/"zip"/"lz4"/"zst"
    :param excludedPaths: Directories to omit from the archive starting from the root in artifactInput
    :param excludedFilesByPattern: Files to omit from the archive by regex
    '''
    # Preliminary checks
    if not artifactOutput.is_absolute():
        raise ArchiveError("The artifact output must be an absolute path")
    if not artifactInput.is_absolute() or not artifactInput.is_dir():
        raise ArchiveError("The archive input must be an absolute path")
    if artifactOutput.exists(follow_symlinks=False): # TODO OBG: Add -001, -002, -999 to avoid overwriting existing artifacts
        raise ArchiveError(f"Artifact already exists: {artifactOutput}")
    if archiveFormat not in ("gz", "xz", "bz2", "zip", "lz4", "zst"):
        logger.warning("Unknown archive format %s - defaulting to gzip", archiveFormat)
        archiveFormat = "gz"
    # Create archive
    logger.info("Creating archive")

    try:
        with NamedTemporaryFile(dir='/tmp', prefix=".ci-archive-", suffix=".part") as temp:
            excluded = excludedPaths + (artifactOutput, Path(temp.name)) # unify dropped files,
            entries = _archive_entries(artifactInput, excluded, excludedFilesByPattern) # drop them
            _write_archive(temp, archiveFormat, entries) # and put into an archive
            temp.flush()
            shutil.copy2(temp.name, artifactOutput)
    except FileExistsError as exc:
        raise ArchiveError(f"Temporary path already exists: {exc.filename}") from exc
    except (OSError, ValueError, tarfile.TarError, zipfile.LargeZipFile,
            RuntimeError, ImportError) as exc:
        raise ArchiveError(f"Archive {artifactOutput} could not be created because: {exc}") from exc
    logger.info("Result: %s", artifactOutput)
    return artifactOutput

create_archive(Path('/storage/Users/currentUser/IDEProjects/CI-DI-project/example/'), Path('/storage/Users/currentUser/IDEProjects/CI-DI-project/test.tar.gz'), 'gz', (), ('*.HEIF',))