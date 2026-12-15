# CI-DI-Project
# Copyright 2026 team-orangeBlue. All rights reserved.
# Copyright 2026 CI-DI contributors. All rights reserved.

# Code to create artifact archives for CI workflows

from pathlib import Path
from errors import ProjectToolError
import shutil # file management
import logging
import subprocess

# TODO OBG: catch absence of these utilities
tar_bin = shutil.which("tar")
gzip_bin = shutil.which("gzip")
xz_bin = shutil.which("xz")
bzip2_bin = shutil.which("bzip2")
zip_bin = shutil.which("zip")
lz4_bin = shutil.which("lz4")
zstd_bin = shutil.which("zstd")

def wait(): input("Press ENTER to continue. . .") # WARNING: remove in production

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
    logger = logging.getLogger(__name__)
    if archiveFormat not in ("gz", "xz", "bz2", "zip", "lz4", "zst"):
        logger.warning("Unknown archive format %s - defaulting to gzip", archiveFormat)
        archiveFormat = "gz"
    if archiveFormat != "zip": 
        tarball = True
    else:
        tarball = False

    # Copy everything we're currently using to tmp to try and declutter later
    logger.info("Preparing")

    try:
        tempPath = Path('/tmp/CI-artifact/' + str(artifactInput))
        shutil.copytree(str(artifactInput), str(tempPath))
    except FileExistsError: # TODO OBG: make randomized paths to not have this check be as annoying
        logger.error("Temporary directory for artifact output files already exists!")
        raise ProjectToolError # TODO global: assign unified definitions for raises
                               # TODO OBG:    sort out raised errors

    logger.info("Cleaning up")

    # Delete all bad folders
    # TODO OBG: optimize to drop files BEFORE they're copied (help for low-RAM systems)
    # CHECK OBG: folder drop
    excludedPaths = excludedPaths + ('.git', '.venv', 'venv', '__pycache__', '.pytest_cache')
    tempExcludedPaths = (Path('/tmp/CI-artifact/'+badPath) for badPath in excludedPaths)
    for badPath in tempExcludedPaths:
        shutil.rmtree(str(badPath))
    # Delete all bad files
    excludedFilesByPattern = excludedFilesByPattern + ('id_rsa', 'id_dsa', 'id_ed25519', 'id_ecdsa', '.env', '.env.*', '*.key', '*.pem')
    # CHECK OBG: drop files by regex and direct name
    # TODO OBG: do not drop .env.example
    for badFileReg in excludedFilesByPattern:
        for badFile in tempPath.rglob(badFileReg):        
            badFile.unlink()

    # Create archive
    logger.info("Creating archive")
    if tarball == True:
        # QoL: it would be more interesting to call tar with z/J/j/Z
        # Pack everything into .tar and compress that instead
        if subprocess.run([tar_bin, "--help"], stdout=subprocess.DEVNULL).returncode != 0:
                logger.error("You do not have functional tar - install tar or try using zip instead")
                raise ProjectToolError
        if subprocess.run(f"{tar_bin} cf /tmp/CI-artifact/artifact.tar -C {str(tempPath)} .".split()).returncode != 0:
                logger.error("tar has failed")
                raise ProjectToolError
        shutil.rmtree(str(tempPath))
    
    # The following needs Python 3.10+
    # Safest way to test is to run --help and see if we get a 0 returned
    # TODO OBG: Add -001, -002, -999 to avoid overwriting existing artifacts
    match archiveFormat:
        case "gz":
            if subprocess.run([gzip_bin, "--help"], stdout=subprocess.DEVNULL).returncode != 0:
                # QoL: Fall through to other archivers and try to use them instead (really needed..?)
                logger.error("You do not have functional gzip but are trying to use it - please install it, or select an archiving utility you have installed")
                raise ProjectToolError
            if subprocess.run([gzip_bin, "/tmp/CI-artifact/artifact.tar"], stdout=subprocess.DEVNULL).returncode != 0:
                logger.error("gzip has failed")
                raise ProjectToolError
            shutil.move("/tmp/CI-artifact/artifact.tar.gz", str(artifactOutput))
        case "xz":
            if subprocess.run([xz_bin, "--help"], stdout=subprocess.DEVNULL).returncode != 0:
                logger.error("You do not have functional xz but are trying to use it - please install it, or select an archiving utility you have installed")
                raise ProjectToolError
            if subprocess.run([xz_bin, "-z", "/tmp/CI-artifact/artifact.tar"], stdout=subprocess.DEVNULL).returncode != 0:
                logger.error("xz has failed")
                raise ProjectToolError
            shutil.move("/tmp/CI-artifact/artifact.tar.xz", str(artifactOutput))
        case "bz2":
            if subprocess.run([bzip2_bin, "--help"], stdout=subprocess.DEVNULL).returncode != 0:
                logger.error("You do not have functional bzip2 but are trying to use it - please install it, or select an archiving utility you have installed")
                raise ProjectToolError
            if subprocess.run([bzip2_bin, "-z", "/tmp/CI-artifact/artifact.tar"], stdout=subprocess.DEVNULL) != 0:
                logger.error("bzip2 has failed")
                raise ProjectToolError
            shutil.move("/tmp/CI-artifact/artifact.tar.bz2", str(artifactOutput))
        case "zip":
            if subprocess.run([zip_bin, "--help"], stdout=subprocess.DEVNULL).returncode != 0:
                logger.error("You do not have functional zip but are trying to use it - please install it, or select an archiving utility you have installed")
                raise ProjectToolError
            if subprocess.run(f"{zip_bin} -q -m -r /tmp/CI-artifact/artifact.zip .".split(), cwd = tempPath).returncode != 0:
                logger.error("zip has failed")
                raise ProjectToolError
            shutil.move("/tmp/CI-artifact/artifact.zip", str(artifactOutput))
        case "lz4":
            if subprocess.run([lz4_bin, "--help"], stdout=subprocess.DEVNULL).returncode != 0:
                logger.error("You do not have functional lz4 but are trying to use it - please install it, or select an archiving utility you have installed")
                raise ProjectToolError
            if subprocess.run([lz4_bin, "--rm", "-2q", "/tmp/CI-artifact/artifact.tar"], stdout=subprocess.DEVNULL).returncode != 0:
                logger.error("lz4 has failed")
                raise ProjectToolError
            shutil.move("/tmp/CI-artifact/artifact.tar.lz4", str(artifactOutput))   
        case "zst": # QoL: ZSTD has every algorithm above, the requirement could be consolidated
            if subprocess.run([zstd_bin, "--help"], stdout=subprocess.DEVNULL).returncode != 0:
                logger.error("You do not have functional zstd but are trying to use it - please install it, or select an archiving utility you have installed")
                raise ProjectToolError
            if subprocess.run([zstd_bin, "-q", "--rm", "/tmp/CI-artifact/artifact.tar"], stdout=subprocess.DEVNULL).returncode != 0:
                logger.error("zstd has failed")
                raise ProjectToolError
            shutil.move("/tmp/CI-artifact/artifact.tar.zst", str(artifactOutput))
    
    shutil.rmtree("/tmp/CI-artifact")
    logger.info("Complete")
