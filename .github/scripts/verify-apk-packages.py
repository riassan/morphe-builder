#!/usr/bin/env python3
"""Verify that built APKs in <build_dir> have the exact expected package names from <config_file>."""

import json
import re
import struct
import sys
import tomllib
import zipfile
from pathlib import Path

PKG_OPTION_RE = re.compile(r'-OpackageName=(?:"([^"]+)"|\'([^\']+)\'|([^\s\\]+))')


def extract_manifest_package(apk_path: Path) -> str:
    """Parse Android binary XML (AXML) AndroidManifest.xml and return <manifest package="...">."""
    with zipfile.ZipFile(apk_path, "r") as zf:
        data = zf.read("AndroidManifest.xml")

    pos = 8
    strings: list[str] = []
    size = len(data)
    while pos + 8 <= size:
        chunk_type, header_size, chunk_size = struct.unpack_from("<HHI", data, pos)
        if chunk_size < 8 or pos + chunk_size > size:
            break
        if chunk_type == 0x0001:  # RES_STRING_POOL_TYPE
            string_count, _, flags, strings_start, _ = struct.unpack_from("<IIIII", data, pos + 8)
            is_utf8 = bool(flags & (1 << 8))
            offsets_base = pos + header_size
            data_base = pos + strings_start
            for i in range(string_count):
                off = struct.unpack_from("<I", data, offsets_base + 4 * i)[0]
                s_pos = data_base + off
                if is_utf8:
                    # UTF-16 length (1 or 2 bytes)
                    b = data[s_pos]
                    s_pos += 2 if (b & 0x80) else 1
                    # UTF-8 byte length (1 or 2 bytes)
                    b = data[s_pos]
                    if b & 0x80:
                        blen = ((b & 0x7F) << 8) | data[s_pos + 1]
                        s_pos += 2
                    else:
                        blen = b
                        s_pos += 1
                    strings.append(data[s_pos : s_pos + blen].decode("utf-8", errors="replace"))
                else:
                    clen = struct.unpack_from("<H", data, s_pos)[0]
                    s_pos += 2
                    if clen & 0x8000:
                        clen = ((clen & 0x7FFF) << 16) | struct.unpack_from("<H", data, s_pos)[0]
                        s_pos += 2
                    strings.append(data[s_pos : s_pos + clen * 2].decode("utf-16le", errors="replace"))
        elif chunk_type == 0x0102:  # RES_XML_START_ELEMENT_TYPE
            _, name_idx, attr_start, attr_size, attr_count = struct.unpack_from("<iiHHH", data, pos + 16)
            tag = strings[name_idx] if 0 <= name_idx < len(strings) else ""
            if tag == "manifest":
                attr_pos = pos + 16 + attr_start
                for i in range(attr_count):
                    _, a_name, a_raw, _, _, v_type, v_data = struct.unpack_from(
                        "<iiiHBBI", data, attr_pos + i * attr_size
                    )
                    aname = strings[a_name] if 0 <= a_name < len(strings) else ""
                    if aname == "package":
                        if v_type == 0x03 and 0 <= v_data < len(strings):
                            return strings[v_data]
                        if 0 <= a_raw < len(strings):
                            return strings[a_raw]
                        return str(v_data)
                break
        pos += chunk_size

    raise ValueError(f"Could not find <manifest package=...> in {apk_path.name}")


def load_config(config_path: Path) -> dict:
    if config_path.suffix == ".toml":
        with config_path.open("rb") as f:
            return tomllib.load(f)
    if config_path.suffix == ".json":
        with config_path.open("r", encoding="utf-8") as f:
            return json.load(f)
    raise ValueError(f"Unsupported config format: {config_path}")


def expected_package_for_app(section: str, val: dict) -> str:
    patcher_args = val.get("patcher-args") or ""
    m = PKG_OPTION_RE.search(patcher_args)
    if m:
        return m.group(1) or m.group(2) or m.group(3)
    if val.get("pkg-name"):
        return str(val["pkg-name"])
    dlurl = val.get("direct-dlurl") or ""
    if dlurl:
        return dlurl.rstrip("/").rsplit("/", 1)[-1].split("-", 1)[0]
    raise ValueError(f"Could not determine expected package name for [{section}]")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <config_file> <build_dir>", file=sys.stderr)
        return 1

    config_path = Path(sys.argv[1])
    build_dir = Path(sys.argv[2])
    if not config_path.is_file():
        print(f"ERROR: Config file not found: {config_path}", file=sys.stderr)
        return 1
    if not build_dir.is_dir():
        print(f"ERROR: Build directory not found: {build_dir}", file=sys.stderr)
        return 1

    cfg = load_config(config_path)
    def_brand = cfg.get("rv-brand", "Morphe")
    apk_files = sorted(build_dir.glob("*.apk"))

    verified = 0
    errors: list[str] = []

    for section, val in cfg.items():
        if not isinstance(val, dict):
            continue
        if val.get("enabled", True) is False:
            continue

        app_name = val.get("app-name", section)
        rv_brand = val.get("rv-brand", def_brand)
        app_name_l = app_name.lower().replace(" ", "-")
        rv_brand_f = rv_brand.lower().replace(" ", "-")
        pat = re.compile(rf"^{re.escape(app_name_l)}-{re.escape(rv_brand_f)}-.*\.apk$")

        matched = [p for p in apk_files if pat.search(p.name)]
        if not matched:
            continue

        expected_pkg = expected_package_for_app(section, val)
        for apk in matched:
            try:
                actual_pkg = extract_manifest_package(apk)
            except Exception as exc:
                errors.append(f"{apk.name}: failed to parse AndroidManifest.xml ({exc})")
                continue
            if actual_pkg != expected_pkg:
                errors.append(
                    f"{apk.name}: expected package '{expected_pkg}', got '{actual_pkg}'"
                )
            else:
                print(f"OK: {apk.name} -> {actual_pkg}")
                verified += 1

    if verified == 0 and not errors:
        errors.append(f"No matching APKs found to verify in {build_dir}")

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    print(f"[+] Verified {verified} APK package name(s) successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
