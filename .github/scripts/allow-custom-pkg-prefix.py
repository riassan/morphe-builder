#!/usr/bin/env python3
"""Patch Morphe's MicroGSupportPatchKt.fixMicroGPackageName to preserve exact custom package names."""

import os
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

TARGET_CLASS = "app/morphe/patches/shared/misc/gms/MicroGSupportPatchKt.class"
TARGET_METHOD = "fixMicroGPackageName"
TARGET_DESC = "(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;"
MARKER_BYTES = b'does not start with "app.morphe."'

# Code attribute body: max_stack=1, max_locals=2, code_len=2 (aload_0; areturn), ex_len=0, attrs=0
DESIRED_CODE_BODY = struct.pack(">HHIBBHH", 1, 2, 2, 0x2A, 0xB0, 0, 0)


def find_marker_classes(zf: zipfile.ZipFile) -> list[str]:
    """Return all .class entry names containing the Morphe package-prefix error message."""
    hits = []
    for name in zf.namelist():
        if name.endswith(".class") and MARKER_BYTES in zf.read(name):
            hits.append(name)
    return hits


def patch_method_return_arg0(
    class_bytes: bytes, target_method: str, target_desc: str
) -> tuple[bytes, str]:
    """Replace target static method's Code attribute with `aload_0; areturn`.

    Returns (bytes, status) where status is one of:
      - "patched"
      - "already_patched"
      - "not_found"
    """
    pos = 0

    def u1() -> int:
        nonlocal pos
        v = class_bytes[pos]
        pos += 1
        return v

    def u2() -> int:
        nonlocal pos
        v = struct.unpack_from(">H", class_bytes, pos)[0]
        pos += 2
        return v

    def u4() -> int:
        nonlocal pos
        v = struct.unpack_from(">I", class_bytes, pos)[0]
        pos += 4
        return v

    magic = u4()
    if magic != 0xCAFEBABE:
        raise ValueError(f"Invalid JVM class magic: {hex(magic)}")

    u2()  # minor_version
    u2()  # major_version
    cp_count = u2()
    cp: list[tuple[str, str] | None] = [None] * cp_count

    i = 1
    while i < cp_count:
        tag = u1()
        if tag == 1:  # CONSTANT_Utf8 (Modified UTF-8)
            length = u2()
            cp[i] = ("Utf8", class_bytes[pos : pos + length].decode("utf-8", errors="replace"))
            pos += length
        elif tag in (3, 4):  # Integer, Float
            pos += 4
        elif tag in (5, 6):  # Long, Double consume two constant-pool slots
            pos += 8
            i += 1
        elif tag in (7, 8, 16, 19, 20):  # Class, String, MethodType, Module, Package
            pos += 2
        elif tag in (9, 10, 11, 12, 17, 18):  # *ref, NameAndType, Dynamic, InvokeDynamic
            pos += 4
        elif tag == 15:  # MethodHandle
            pos += 3
        else:
            raise ValueError(f"Unknown constant pool tag {tag} at index {i}")
        i += 1

    pos += 6  # access_flags, this_class, super_class
    interfaces_count = u2()
    pos += 2 * interfaces_count

    fields_count = u2()
    for _ in range(fields_count):
        pos += 6  # access_flags, name_index, descriptor_index
        attr_count = u2()
        for _ in range(attr_count):
            pos += 2  # attribute_name_index
            alen = u4()
            pos += alen

    methods_count = u2()
    out = bytearray(class_bytes[:pos])
    found_method = False
    patched = False
    already_patched = False

    for _ in range(methods_count):
        m_start = pos
        access_flags = u2()
        name_idx = u2()
        desc_idx = u2()
        attr_count = u2()

        m_name = cp[name_idx][1] if cp[name_idx] and cp[name_idx][0] == "Utf8" else ""
        m_desc = cp[desc_idx][1] if cp[desc_idx] and cp[desc_idx][0] == "Utf8" else ""

        if m_name != target_method or m_desc != target_desc:
            for _ in range(attr_count):
                pos += 2
                alen = u4()
                pos += alen
            out.extend(class_bytes[m_start:pos])
            continue

        found_method = True
        out.extend(struct.pack(">HHHH", access_flags, name_idx, desc_idx, attr_count))
        for _ in range(attr_count):
            a_start = pos
            aname_idx = u2()
            alen = u4()
            a_end = pos + alen
            aname = cp[aname_idx][1] if cp[aname_idx] and cp[aname_idx][0] == "Utf8" else ""
            if aname == "Code":
                if class_bytes[pos:a_end] == DESIRED_CODE_BODY:
                    already_patched = True
                    out.extend(class_bytes[a_start:a_end])
                else:
                    out.extend(struct.pack(">HI", aname_idx, len(DESIRED_CODE_BODY)))
                    out.extend(DESIRED_CODE_BODY)
                    patched = True
            else:
                out.extend(class_bytes[a_start:a_end])
            pos = a_end

    out.extend(class_bytes[pos:])

    if not found_method:
        return class_bytes, "not_found"
    if patched:
        return bytes(out), "patched"
    if already_patched:
        return class_bytes, "already_patched"
    raise ValueError(f"Method {target_method}{target_desc} found without a Code attribute.")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <patches.mpp>", file=sys.stderr)
        return 1

    mpp_path = Path(sys.argv[1])
    if not mpp_path.is_file():
        print(f"ERROR: Patches archive not found: {mpp_path}", file=sys.stderr)
        return 1

    with zipfile.ZipFile(mpp_path, "r") as zin:
        names = set(zin.namelist())
        if TARGET_CLASS not in names:
            hits = find_marker_classes(zin)
            if hits:
                print(
                    f"ERROR: {TARGET_CLASS} is missing, but app.morphe. prefix check was found in: "
                    f"{', '.join(hits)}. Update allow-custom-pkg-prefix.py!",
                    file=sys.stderr,
                )
                return 1
            print(f"[+] Skipping {mpp_path.name}: no Morphe MicroG prefix check found.")
            return 0

        orig_bytes = zin.read(TARGET_CLASS)
        new_bytes, status = patch_method_return_arg0(orig_bytes, TARGET_METHOD, TARGET_DESC)

        if status == "not_found":
            hits = find_marker_classes(zin)
            if hits:
                print(
                    f"ERROR: {TARGET_METHOD} not found in {TARGET_CLASS}, but app.morphe. prefix "
                    f"check was found in: {', '.join(hits)}. Update allow-custom-pkg-prefix.py!",
                    file=sys.stderr,
                )
                return 1
            print(f"[+] Skipping {mpp_path.name}: {TARGET_METHOD} not present (older Morphe?).")
            return 0

        if status == "already_patched":
            print(f"[+] Already patched {mpp_path.name}: {TARGET_METHOD} preserves custom package names.")
            return 0

        tmp_fd, tmp_name = tempfile.mkstemp(dir=mpp_path.parent, suffix=".tmp")
        os.close(tmp_fd)
        try:
            with zipfile.ZipFile(tmp_name, "w") as zout:
                for item in zin.infolist():
                    data = new_bytes if item.filename == TARGET_CLASS else zin.read(item.filename)
                    info = zipfile.ZipInfo(item.filename, date_time=item.date_time)
                    info.compress_type = item.compress_type
                    info.external_attr = item.external_attr
                    zout.writestr(info, data)
            os.replace(tmp_name, mpp_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    print(f"[+] Patched {mpp_path.name}: {TARGET_METHOD} now preserves exact custom package names.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
