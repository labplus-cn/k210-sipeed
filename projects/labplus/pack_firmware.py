#!/usr/bin/env python3
"""Build and package Labplus K210 firmware, models and filesystem images."""

import argparse
import ast
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


PROJECT = Path(__file__).resolve().parent
SPIFFS = PROJECT.parents[1] / "tools" / "spiffs"
BOARDS = {
    "owl": "owl",
    "owl_2024": "owl_2024",
    "owl_gansu": "owl_gansu",
    "owl_xcard": "owl_xcard",
    "owl_box": "owl_2024_box",
    "owl_dog": "owl_dog",
    "classroom_kit": "classroom_kit",
}
CLASSROOM_MANIFEST = PROJECT / "release" / "labplus_classroom_kit_manifest.json"
CLASSROOM_FS_IMAGE = PROJECT / "release" / "source_packages" / "maixpy_classroom" / "fs.img"
MODEL_ADDR = 0x300000
FLASH_END = 0x1000000
XCARD_SONGTI_ADDR = 0x645000
XCARD_SONGTI_SIZE = 0x200000
SONGTI_RESOURCE = PROJECT / "k210_model" / "0x645000_songti.Dzk"
XCARD_DIGIT_MODEL_ADDR = 0x610000
XCARD_DIGIT_RESOURCE = PROJECT / "k210_model" / "uint8_mnist_cnn_model.kmodel"
XCARD_DIGIT_SHA256 = "923e1c8464a8043468a483e071465c31480fe424660b999ebcbd6d73e492a291"
XCARD_TARGET_MODEL_ADDR = 0xC50000
XCARD_TARGET_RESOURCE = PROJECT / "k210_model" / "0xc50000_qingjiao3.kmodel"
XCARD_FONT_ADDR = 0xA50000
XCARD_LEGACY_FONT = PROJECT / "k210_model" / "0xa50000_Noto_Sans_CJK_SC_Light16.bin"
XCARD_GRAY_FONT = PROJECT / "font_assets" / "xcard_aa24_5000" / "xcard_aa24_5000.bin"
XCARD_GRAY_FONT_MANIFEST = XCARD_GRAY_FONT.with_name("build.json")
XCARD_TARGET_INPUT_SHAPE = (192, 192, 3)
XCARD_BOOT_LOGO = PROJECT / "spiffs" / "owl_xcard" / "xcard_boot.jpg"
XCARD_FACE_DATABASE = PROJECT / "spiffs" / "owl_xcard" / "xcard_face_builtin.txt"
XCARD_COLOR_DATABASE = PROJECT / "spiffs" / "owl_xcard" / "xcard_color_offline.txt"
XCARD_UNUSED_FILES = (
    "logo.jpg", "logo320.jpg", "startup.jpg", "white240.jpg", "white320.jpg",
    *(f"dog/dog{i}.jpg" for i in range(1, 5)),
    *(f"xboot{i}.jpg" for i in range(12)),
)
# KFlash adds a 5-byte boot header and a 32-byte SHA-256 digest.
BOOT_OVERHEAD = 37


def make_spiffs(executable, source, image, config):
    if not source.is_dir():
        raise ValueError(f"SPIFFS source directory not found: {source}")
    if not executable.is_file():
        raise ValueError(f"SPIFFS mkspiffs executable not found: {executable}")

    paths = [executable, source, image]
    if os.name == "nt" and executable.suffix.lower() != ".exe":
        paths = [
            subprocess.check_output(
                ["wsl.exe", "--exec", "wslpath", "-a", str(path.resolve())],
                encoding="utf-8",
            ).strip()
            for path in paths
        ]
        command = ["wsl.exe", "--exec", paths[0]]
    else:
        command = [str(executable.resolve())]

    version = subprocess.check_output([*command, "--version"], encoding="utf-8")
    for key in ("OBJ_NAME_LEN", "USE_MAGIC", "USE_MAGIC_LENGTH"):
        expected = 1 if config[key] == "y" else int(config[key], 0)
        if not re.search(rf"^\s*SPIFFS_{key}:\s*{expected}\s*$", version, re.M):
            raise ValueError(f"SPIFFS mkspiffs build does not match board setting {key}")
    for key, expected in (("OBJ_META_LEN", int(config["META_LENGTH"], 0)),
                          ("ALIGNED_OBJECT_INDEX_TABLES", 1)):
        if not re.search(rf"^\s*SPIFFS_{key}:\s*{expected}\s*$", version, re.M):
            raise ValueError(f"SPIFFS mkspiffs build does not match {key}={expected}")

    subprocess.run([
        *command, "-c", str(paths[1]), "-b", config["LOGICAL_BLOCK_SIZE"],
        "-p", config["LOGICAL_PAGE_SIZE"], "-s", config["SIZE"], str(paths[2]),
    ], check=True)


def read_spiffs_config(board):
    config_path = PROJECT / f"config_board_labplus_{BOARDS[board]}.mk"
    config_text = config_path.read_text(encoding="utf-8")
    config = dict(re.findall(r"^CONFIG_SPIFFS_(\w+)=(\S+)", config_text, re.M))
    required = ("SIZE", "START_ADDR", "LOGICAL_BLOCK_SIZE", "LOGICAL_PAGE_SIZE")
    missing = [key for key in required if key not in config]
    if missing:
        raise ValueError(f"Missing SPIFFS settings in {config_path}: {', '.join(missing)}")
    return config_path, config


def generate_spiffs(source, image, config_path, config, executable=None):
    image.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".labplus-spiffs-", dir=str(image.parent)) as directory:
        staged = Path(directory) / image.name
        if executable:
            make_spiffs(executable, source, staged, config)
        else:
            generator = SPIFFS / "gen_spiffs_image.py"
            paths = [generator, config_path, source, staged]
            if os.name == "nt":
                paths = [
                    subprocess.check_output(
                        ["wsl.exe", "--exec", "wslpath", "-a", str(path.resolve())],
                        encoding="utf-8",
                    ).strip()
                    for path in paths
                ]
                command = ["wsl.exe", "--exec", "python3"]
            else:
                command = [sys.executable]
            subprocess.run([*command, str(paths[0]), str(paths[1]),
                            "--dir", str(paths[2]), "--out", str(paths[3])], check=True)

        expected_size = int(config["SIZE"], 0)
        if staged.stat().st_size != expected_size:
            raise ValueError(f"SPIFFS image must be exactly 0x{expected_size:X} bytes")
        os.replace(staged, image)


def read_xcard_face_database(path):
    """Read feature literals without executing the supplied file."""
    if not path.is_file():
        raise ValueError(f"XCard built-in face database missing: {path}")
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeError as error:
        raise ValueError("XCard built-in face database must be UTF-8") from error
    records = []
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        try:
            node = ast.parse(line, mode="eval").body
        except SyntaxError as error:
            raise ValueError(f"Invalid XCard built-in face record at line {number}: syntax") from error
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "bytearray" and len(node.args) == 1 and not node.keywords):
            node = node.args[0]
        # Python 3.7 represents bytes literals as ast.Bytes, while newer
        # versions use ast.Constant.
        if not isinstance(node, ast.Constant) and type(node).__name__ != "Bytes":
            raise ValueError(f"Invalid XCard built-in face record at line {number}: expected bytes or bytearray(bytes)")
        feature = ast.literal_eval(node)
        if not isinstance(feature, bytes):
            raise ValueError(f"Invalid XCard built-in face record at line {number}: expected bytes or bytearray(bytes)")
        if not 1 <= len(feature) <= 512 or (records and len(feature) != len(records[0])):
            raise ValueError(f"Invalid XCard built-in face feature length at line {number}")
        records.append(feature)
    if not 1 <= len(records) <= 256:
        raise ValueError("XCard built-in face database must contain 1 to 256 records")
    return records


def validate_xcard_face_database(path):
    records = read_xcard_face_database(path)
    return len(records), len(records[0])


def read_xcard_color_database(path):
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as error:
        raise ValueError(f"Cannot read XCard built-in color database: {path}") from error
    records = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            values = ast.literal_eval(line.strip())
        except (SyntaxError, ValueError) as error:
            raise ValueError(f"Invalid XCard color record at line {number}") from error
        if (not isinstance(values, (tuple, list)) or len(values) != 6
                or any(type(value) is not int for value in values)):
            raise ValueError(f"Invalid XCard color record at line {number}")
        for i, (low, high) in enumerate(((0, 100), (-128, 127), (-128, 127))):
            if not low <= values[2 * i] <= values[2 * i + 1] <= high:
                raise ValueError(f"Invalid XCard LAB range at line {number}")
        records.append(tuple(values))
    if len(records) != 2:
        raise ValueError("XCard built-in color database must contain two records")
    return records


def stage_xcard_default_filesystem(source, destination):
    """Add XCard's boot logo and built-in data to default resources."""
    if not source.is_dir():
        raise ValueError(f"SPIFFS source directory not found: {source}")
    if not XCARD_BOOT_LOGO.is_file() or not XCARD_BOOT_LOGO.stat().st_size:
        raise ValueError(f"XCard boot logo missing or empty: {XCARD_BOOT_LOGO}")
    if (source / XCARD_BOOT_LOGO.name).exists():
        raise ValueError("SPIFFS source conflicts with XCard boot logo")
    face_records = read_xcard_face_database(XCARD_FACE_DATABASE)
    if (source / XCARD_FACE_DATABASE.name).exists():
        raise ValueError("SPIFFS source conflicts with XCard built-in face database")
    color_records = read_xcard_color_database(XCARD_COLOR_DATABASE)
    if (source / XCARD_COLOR_DATABASE.name).exists():
        raise ValueError("SPIFFS source conflicts with XCard built-in color database")
    shutil.copytree(source, destination)
    for name in XCARD_UNUSED_FILES:
        path = destination / name
        if path.is_file():
            path.unlink()
    # Keep the existing firmware splash path for single-image testing.
    shutil.copy2(XCARD_BOOT_LOGO, destination / "gansu.jpg")
    # Write a BOM-free ASCII file in the format consumed by the K210 loader.
    (destination / XCARD_FACE_DATABASE.name).write_text(
        "".join(f"bytearray({feature!r})\n" for feature in face_records), encoding="ascii")
    (destination / XCARD_COLOR_DATABASE.name).write_text(
        "".join(f"{record!r}\n" for record in color_records), encoding="ascii")
    return destination


def pack_xcard_filesystem(source, output, executable=None, use_default=True):
    """Create an XCard SPIFFS image independently of firmware and models."""
    source, output = source.resolve(), output.resolve()
    if output.suffix.lower() != '.img':
        raise ValueError('Filesystem output must end in .img')
    if source == output or source in output.parents:
        raise ValueError('Filesystem output must be outside the source directory')
    config_path, config = read_spiffs_config('owl_xcard')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.xcard-fs-', dir=str(output.parent)) as directory:
        image_source = (stage_xcard_default_filesystem(source, Path(directory) / 'fs')
                        if use_default else source)
        generate_spiffs(image_source, output, config_path, config, executable)
    print(f'SPIFFS: {output} (Flash address {config["START_ADDR"]})')


def validate_partitions(partitions, flash_end=FLASH_END):
    regions = []
    for path, name, address, has_prefix in partitions:
        size = path.stat().st_size
        if size <= 0:
            raise ValueError(f"Partition input is empty: {path}")
        end = address + size + (BOOT_OVERHEAD if has_prefix else 0)
        if address < 0 or end > flash_end:
            raise ValueError(f"Partition {name} at 0x{address:X} exceeds K210 Flash")
        regions.append((address, end, name))
    regions.sort()
    for previous, current in zip(regions, regions[1:]):
        if current[0] < previous[1]:
            raise ValueError(f"Flash partitions overlap: {previous[2]} and {current[2]}")


def validate_xcard_digit_resource(expected):
    """Check the known 112x112 CNN model and its XCard Flash boundary."""
    if not expected or len(expected) > XCARD_SONGTI_ADDR + XCARD_SONGTI_SIZE - XCARD_DIGIT_MODEL_ADDR:
        raise ValueError("XCard digit model is empty or exceeds its Flash region")
    if hashlib.sha256(expected).hexdigest() != XCARD_DIGIT_SHA256:
        raise ValueError("XCard digit model does not match the supported 112x112 CNN")


def validate_xcard_digit_model(source):
    """Require the supported CNN at its fixed offset in the Flash image."""
    expected = XCARD_DIGIT_RESOURCE.read_bytes()
    validate_xcard_digit_resource(expected)
    with source.open("rb") as image:
        image.seek(XCARD_DIGIT_MODEL_ADDR - MODEL_ADDR)
        if image.read(len(expected)) != expected:
            raise ValueError("XCard model image does not contain the expected CNN digit model at 0x610000")


def validate_xcard_target_resource(expected):
    """Check the placeholder classifier's fixed input shape."""
    try:
        version, _, _, layers, _, _, outputs = struct.unpack_from('<7I', expected)
        if version != 3 or outputs != 1 or not 1 <= layers <= 4096:
            raise ValueError("XCard target placeholder must be a v3 model with one output")
        headers = 28 + outputs * 8
        body = headers + layers * 8
        if struct.unpack_from('<II', expected, headers)[0] != 10240:
            raise ValueError("XCard target placeholder must start with a KPU convolution")
        layer_offset = struct.unpack_from('<I', expected, body + 8)[0]
        channel_register = struct.unpack_from('<Q', expected, layer_offset + 16)[0]
        size_register = struct.unpack_from('<Q', expected, layer_offset + 24)[0]
        shape = ((size_register & 0x3ff) + 1,
                 ((size_register >> 10) & 0x1ff) + 1,
                 (channel_register & 0x3ff) + 1)
        if shape != XCARD_TARGET_INPUT_SHAPE:
            raise ValueError("XCard target placeholder must accept 192x192 RGB input")
    except struct.error as error:
        raise ValueError("XCard target placeholder header is truncated") from error


def validate_xcard_target_model(source):
    """Require the validated placeholder model at its fixed Flash offset."""
    expected = XCARD_TARGET_RESOURCE.read_bytes()
    validate_xcard_target_resource(expected)
    with source.open("rb") as image:
        image.seek(XCARD_TARGET_MODEL_ADDR - MODEL_ADDR)
        if image.read(len(expected)) != expected:
            raise ValueError("XCard model image does not contain the expected target placeholder at 0xC50000")


def validate_xcard_gray_font(font):
    """Validate the XGF1 resource and its reserved Flash range."""
    if len(font) < 16:
        raise ValueError("XCard grayscale font header is truncated")
    magic, width, height, bpp, flags, count, entry_size, offset = struct.unpack_from(
        "<4sBBBBHHI", font)
    if (magic != b"XGF1" or width not in (24, 26, 30, 32) or height != width or
            (bpp, flags, entry_size) != (4, 0, 4)):
        raise ValueError("Invalid XCard grayscale font header")
    if count < 1 or offset != 16 + count * 4:
        raise ValueError("Invalid XCard grayscale font index")
    if len(font) != offset + count * (width * height // 2) or len(font) > XCARD_TARGET_MODEL_ADDR - XCARD_FONT_ADDR:
        raise ValueError("XCard grayscale font exceeds its Flash region or has invalid size")
    previous = -1
    for i in range(count):
        code, advance, reserved = struct.unpack_from("<HBB", font, 16 + 4 * i)
        if code <= previous or not 1 <= advance <= width or reserved:
            raise ValueError("Invalid XCard grayscale font entry")
        previous = code
    manifest = json.loads(XCARD_GRAY_FONT_MANIFEST.read_text(encoding="utf-8"))
    if hashlib.sha256(font).hexdigest() != manifest["sha256"]:
        raise ValueError("XCard grayscale font checksum mismatch")



def prepare_xcard_models(source, destination):
    """Install the XCard CNN and grayscale font into their reserved regions."""
    offset = XCARD_SONGTI_ADDR - MODEL_ADDR
    font = SONGTI_RESOURCE.read_bytes()
    if len(font) != XCARD_SONGTI_SIZE:
        raise ValueError("Unexpected Songti font size; cannot prepare XCard model image")
    gray_font = XCARD_GRAY_FONT.read_bytes()
    validate_xcard_gray_font(gray_font)
    legacy_font = XCARD_LEGACY_FONT.read_bytes()
    target_model = XCARD_TARGET_RESOURCE.read_bytes()
    validate_xcard_target_resource(target_model)
    digit_model = XCARD_DIGIT_RESOURCE.read_bytes()
    validate_xcard_digit_resource(digit_model)
    if not target_model:
        raise ValueError("XCard built-in target model is empty")
    with source.open("rb") as original:
        original.seek(offset)
        if original.read(XCARD_SONGTI_SIZE) != font:
            raise ValueError("XCard default model image does not contain the expected Songti font")
        original.seek(XCARD_FONT_ADDR - MODEL_ADDR)
        if original.read(len(legacy_font)) != legacy_font:
            raise ValueError("XCard default model image does not contain the expected legacy font")
        gap = XCARD_TARGET_MODEL_ADDR - XCARD_FONT_ADDR - len(legacy_font)
        if gap < 0 or original.read(gap) != b"\xff" * gap:
            raise ValueError("XCard font region overlaps existing data")
        original.seek(XCARD_TARGET_MODEL_ADDR - MODEL_ADDR)
        if original.read(len(target_model)) != target_model:
            raise ValueError("XCard default model image does not contain the built-in target model")

    shutil.copyfile(source, destination)
    with destination.open("r+b") as staged:
        staged.seek(offset)
        staged.write(b"\xff" * XCARD_SONGTI_SIZE)
        staged.seek(XCARD_DIGIT_MODEL_ADDR - MODEL_ADDR)
        staged.write(digit_model)
        staged.seek(XCARD_FONT_ADDR - MODEL_ADDR)
        staged.write(gray_font)
        staged.write(b"\xff" * max(0, len(legacy_font) - len(gray_font)))
    validate_xcard_digit_model(destination)
    return destination


def write_kfpkg(partitions, output):
    validate_partitions(partitions)
    names = [name for _, name, _, _ in partitions]
    if len(names) != len(set(names)):
        raise ValueError("KFPKG partition filenames must be unique")
    if output.suffix.lower() != ".kfpkg":
        raise ValueError("Output filename must end in .kfpkg")
    if output.resolve() in {path.resolve() for path, _, _, _ in partitions}:
        raise ValueError("Output path matches a partition input")

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".labplus-package-", dir=str(output.parent)) as directory:
        temporary_package = Path(directory) / output.name
        manifest = {"version": "0.1.0", "files": []}
        with ZipFile(temporary_package, "w", ZIP_DEFLATED) as archive:
            for path, name, address, prefix in partitions:
                archive.write(path, name)
                manifest["files"].append({
                    "address": address, "bin": name, "sha256Prefix": prefix,
                })
            archive.writestr("flash-list.json", json.dumps(manifest, indent=4) + "\n")
        os.replace(temporary_package, output)


def pack_classroom_kit(args):
    if args.models:
        raise ValueError("The classroom_kit manifest supplies individual model partitions; --models is not used")

    manifest = json.loads(CLASSROOM_MANIFEST.read_text(encoding="utf-8"))
    config_path, config = read_spiffs_config(args.board)
    filesystem = manifest["filesystem"]
    filesystem_address = int(filesystem["addr"], 0)
    filesystem_size = int(config["SIZE"], 0)
    if filesystem_address != int(config["START_ADDR"], 0):
        raise ValueError("Classroom manifest and board config disagree on SPIFFS start address")
    if filesystem_address + filesystem_size > FLASH_END:
        raise ValueError("Classroom SPIFFS partition exceeds K210 Flash")

    build_dir = PROJECT / "build" / args.board
    firmware = args.firmware
    if firmware is None:
        firmware = build_dir / manifest["application"]
    if not firmware.is_file():
        raise ValueError(f"Firmware binary not found: {firmware}; compile first or use --build")

    if args.spiffs:
        image = args.spiffs
    elif args.fs_dir:
        image = build_dir / filesystem["image"]
        if image.resolve() == firmware.resolve():
            raise ValueError("SPIFFS image output matches the firmware input")
        generate_spiffs(args.fs_dir, image, config_path, config, args.mkspiffs)
    elif CLASSROOM_FS_IMAGE.is_file():
        image = CLASSROOM_FS_IMAGE
    else:
        raise ValueError(
            f"Classroom fs.img not found: {CLASSROOM_FS_IMAGE}; "
            "use --spiffs or --fs-dir"
        )

    if image.stat().st_size != filesystem_size:
        raise ValueError(f"SPIFFS image must be exactly 0x{filesystem_size:X} bytes")

    partitions = [(firmware, Path(manifest["application"]).name, 0, True)]
    for extra in manifest.get("extras", []):
        path = PROJECT / extra["bin"]
        if not path.is_file():
            raise ValueError(f"Manifest partition file not found: {path}")
        partitions.append((path, Path(extra["bin"]).name, int(extra["addr"], 0), False))
    partitions.append((image, Path(filesystem["image"]).name,
                       filesystem_address, False))

    output = args.output or (build_dir / f"labplus_{args.board}_package-{date.today():%Y-%m-%d}.kfpkg")
    write_kfpkg(partitions, output.resolve())


def pack(args):
    if args.board == "classroom_kit":
        return pack_classroom_kit(args)

    config_path = PROJECT / f"config_board_labplus_{BOARDS[args.board]}.mk"
    config_text = config_path.read_text(encoding="utf-8")
    config = dict(re.findall(r"^CONFIG_SPIFFS_(\w+)=(\S+)", config_text, re.M))
    spiffs_addr = int(config["START_ADDR"], 0)
    spiffs_size = int(config["SIZE"], 0)
    if not MODEL_ADDR < spiffs_addr or spiffs_addr + spiffs_size > FLASH_END:
        raise ValueError("Invalid board SPIFFS partition")

    firmware_size = args.firmware.stat().st_size
    models_size = args.models.stat().st_size
    if not 0 < firmware_size <= MODEL_ADDR - BOOT_OVERHEAD:
        raise ValueError("Firmware must be nonempty and end at or before 0x300000 with its boot header")
    if not 0 < models_size <= spiffs_addr - MODEL_ADDR:
        raise ValueError(f"Model image must be nonempty and end at or before 0x{spiffs_addr:X}")
    if args.board == "owl_xcard" and not getattr(args, "strip_xcard_songti", False):
        validate_xcard_digit_model(args.models)
        validate_xcard_target_model(args.models)

    output = args.output.resolve()
    inputs = [args.firmware, args.models]
    if args.spiffs:
        inputs.append(args.spiffs)
    if output in [path.resolve() for path in inputs]:
        raise ValueError("Output path matches an input file")
    if output.suffix.lower() != ".kfpkg":
        raise ValueError("Output filename must end in .kfpkg")
    fs_dir = args.fs_dir or (PROJECT / "spiffs" / "fs")
    if not args.spiffs and fs_dir.resolve() in output.parents:
        raise ValueError("Output must be outside the SPIFFS source directory")
    persistent_image = (PROJECT / "build" / args.board / "maixpy_spiffs.img").resolve()
    if not args.spiffs and persistent_image in [path.resolve() for path in inputs]:
        raise ValueError("SPIFFS image output matches an input file")
    output.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix=".labplus-pack-", dir=str(output.parent)) as directory:
        temp = Path(directory)
        image = args.spiffs
        if image is None:
            image = temp / "maixpy_spiffs.img"
            image_source = fs_dir
            if args.board == "owl_xcard" and args.fs_dir is None:
                image_source = stage_xcard_default_filesystem(fs_dir, temp / "xcard-fs")
            generate_spiffs(image_source, image, config_path, config, args.mkspiffs)
        if image.stat().st_size != spiffs_size:
            raise ValueError(f"SPIFFS image must be exactly 0x{spiffs_size:X} bytes")

        models = args.models
        if getattr(args, "strip_xcard_songti", False):
            models = prepare_xcard_models(
                models,
                temp / "xcard-models.bin",
            )

        partitions = [
            (args.firmware, "labplus.bin", 0, True),
            (models, "0x300000.bin", MODEL_ADDR, False),
            (image, "maixpy_spiffs.img", spiffs_addr, False),
        ]
        temporary_package = temp / "firmware.kfpkg"
        write_kfpkg(partitions, temporary_package)
        if args.spiffs is None:
            persistent_image.parent.mkdir(parents=True, exist_ok=True)
            staged_image = None
            try:
                with NamedTemporaryFile(dir=str(persistent_image.parent), delete=False) as staged:
                    staged_image = staged.name
                    with image.open("rb") as source:
                        shutil.copyfileobj(source, staged)
                os.replace(staged_image, persistent_image)
            finally:
                if staged_image and os.path.exists(staged_image):
                    os.unlink(staged_image)
            print(f"SPIFFS: {persistent_image}")
        os.replace(temporary_package, output)
    print(f"{args.board}: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-b", "--board", choices=BOARDS, required=True)
    parser.add_argument("--build", action="store_true",
                        help="compile the selected board before making the KFPKG")
    parser.add_argument("--firmware", type=Path, help="Firmware binary (defaults to the selected board's build directory)")
    parser.add_argument("--models", type=Path, help="Raw model image for 0x300000")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--fs-dir", type=Path,
                        help="Regenerate the SPIFFS image from this source directory")
    source.add_argument("--spiffs", type=Path, help="Use a prebuilt SPIFFS image")
    parser.add_argument("--mkspiffs", type=Path, help="Use an existing mkspiffs executable")
    parser.add_argument("--filesystem-only", action="store_true",
                        help="Build only the owl_xcard SPIFFS image")
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    board_build = PROJECT / "build" / args.board
    if args.filesystem_only:
        if args.board != 'owl_xcard' or args.spiffs or args.build or args.firmware or args.models:
            parser.error('--filesystem-only requires owl_xcard and cannot use --spiffs, --build, --firmware or --models')
        try:
            pack_xcard_filesystem(args.fs_dir or (PROJECT / 'spiffs' / 'fs'),
                                  args.output or (board_build / 'maixpy_spiffs.img'),
                                  args.mkspiffs, use_default=args.fs_dir is None)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            parser.exit(1, f'error: {error}\n')
        return
    if args.firmware is None:
        args.firmware = board_build / "labplus.bin"
    args.strip_xcard_songti = args.board == "owl_xcard" and args.models is None
    if args.models is None:
        if args.board in ("owl_2024", "owl_xcard"):
            args.models = PROJECT / "k210_model" / "labplus_owl_2024_models_0x300000.bin"
        elif args.board == "owl_gansu":
            args.models = PROJECT / "k210_model" / "owl_gansu" / "0x300000-c50000.bin"
        elif args.board != "classroom_kit":
            parser.error("--models is required for this board")
    if args.output is None:
        args.output = board_build / f"labplus_{BOARDS[args.board]}_package-{date.today():%Y-%m-%d}.kfpkg"
    try:
        if args.build:
            if os.name == "nt":
                raise ValueError("Run --build from Linux or WSL with the K210 toolchain activated")
            subprocess.run([sys.executable, str(PROJECT / "make.py"),
                            "-b", args.board, "build"], cwd=str(PROJECT), check=True)
        pack(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
