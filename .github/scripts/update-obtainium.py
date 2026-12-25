#!/usr/bin/env python3
"""Generate obtainium.json and update the Obtainium section in README.md from config.toml."""

import argparse
import json
import os
import re
import sys
import tomllib
import urllib.parse
from pathlib import Path

BEGIN_MARKER = "<!-- BEGIN OBTAINIUM -->"
END_MARKER = "<!-- END OBTAINIUM -->"
REDIRECT_BASE = "https://apps.obtainium.imranr.dev/redirect?r="
BADGE_URL = "https://img.shields.io/badge/Obtainium-Ekle-6750A4?style=flat-square&logo=android&logoColor=white"

PKG_OPTION_RE = re.compile(r'-OpackageName=(?:"([^"]+)"|\'([^\']+)\'|([^\s\\]+))')


def obtainium_redirect_url(app_entry: dict) -> str:
    """Return an official Obtainium redirect URL for a single app entry.

    Double-encoded because redirect.astro decodes once via searchParams.get("r")
    and once more via decodeURIComponent() before JSON.parse().
    """
    raw_json = json.dumps(app_entry, separators=(",", ":"), ensure_ascii=False)
    deep_link = "obtainium://app/" + urllib.parse.quote(raw_json, safe="")
    return REDIRECT_BASE + urllib.parse.quote(deep_link, safe="")


def resolve_pkg_id(section: str, val: dict, patches_src: str) -> str:
    """Determine the resulting Android package ID after patching."""
    stock_pkg = val.get("pkg-name") or ""
    if not stock_pkg:
        dlurl = val.get("direct-dlurl") or ""
        if dlurl:
            stock_pkg = dlurl.rstrip("/").rsplit("/", 1)[-1].split("-", 1)[0]
    if not stock_pkg:
        raise ValueError(f"Paket adi belirlenemedi: [{section}]")

    patcher_args = val.get("patcher-args") or ""
    m = PKG_OPTION_RE.search(patcher_args)
    if m:
        custom_pkg = m.group(1) or m.group(2) or m.group(3)
        if "Clone app" in patcher_args and patches_src == "MorpheApp/morphe-patches":
            return custom_pkg if custom_pkg.startswith("app.morphe.") else f"app.morphe.{custom_pkg}"
        return custom_pkg
    return stock_pkg


def build_entries(cfg: dict, repo: str) -> tuple[list[dict], list[dict]]:
    """Build Obtainium app entries and README metadata rows."""
    owner = repo.split("/", 1)[0]
    repo_url = f"https://github.com/{repo}"

    apps: list[dict] = []
    meta: list[dict] = []

    microg_settings = {
        "includePrereleases": False,
        "fallbackToOlderReleases": True,
        "verifyLatestTag": False,
        "sortMethodChoice": "date",
        "versionDetection": True,
        "apkFilterRegEx": "noicon",
        "invertAPKFilter": True,
        "autoApkFilterByArch": True,
        "appName": "Morphe MicroG",
    }
    apps.append(
        {
            "id": "app.morphe.android.gms",
            "url": "https://github.com/MorpheApp/MicroG-RE",
            "author": "MorpheApp",
            "name": "Morphe MicroG",
            "additionalSettings": json.dumps(microg_settings, separators=(",", ":"), ensure_ascii=False),
        }
    )
    meta.append(
        {
            "source_label": "MorpheApp/MicroG-RE",
            "source_url": "https://github.com/MorpheApp/MicroG-RE",
            "patch_label": "Stable (Zorunlu: YT / YTM)",
        }
    )

    def_brand = cfg.get("rv-brand", "Morphe")
    def_src = cfg.get("patches-source", "MorpheApp/morphe-patches")
    def_ver = cfg.get("patches-version", "latest")

    for section, val in cfg.items():
        if not isinstance(val, dict):
            continue
        if val.get("enabled", True) is False:
            continue

        app_name = val.get("app-name", section)
        rv_brand = val.get("rv-brand", def_brand)
        patches_src = val.get("patches-source", def_src)
        patches_ver = val.get("patches-version", def_ver)

        app_name_l = app_name.lower().replace(" ", "-")
        rv_brand_f = rv_brand.lower().replace(" ", "-")
        apk_regex = rf"^{re.escape(app_name_l)}-{re.escape(rv_brand_f)}-.*\.apk$"

        display_base = "X / Twitter" if app_name == "Twitter" else app_name.replace("-", " ")
        display_name = f"{display_base} ({rv_brand})"
        pkg_id = resolve_pkg_id(section, val, patches_src)

        settings = {
            "includePrereleases": False,
            "fallbackToOlderReleases": True,
            "verifyLatestTag": False,
            "sortMethodChoice": "date",
            "versionDetection": False,
            "apkFilterRegEx": apk_regex,
            "autoApkFilterByArch": True,
            "appName": display_name,
        }
        apps.append(
            {
                "id": pkg_id,
                "url": repo_url,
                "author": owner,
                "name": display_name,
                "additionalSettings": json.dumps(settings, separators=(",", ":"), ensure_ascii=False),
            }
        )
        meta.append(
            {
                "source_label": repo,
                "source_url": repo_url,
                "patch_label": f"{rv_brand} ({patches_ver})",
            }
        )

    return apps, meta


def render_readme_section(apps: list[dict], meta: list[dict], repo: str) -> str:
    """Render the auto-generated Obtainium section for README.md."""
    raw_url = f"https://raw.githubusercontent.com/{repo}/main/obtainium.json"
    lines = [
        BEGIN_MARKER,
        "## Obtainium ile Otomatik Güncelleme",
        "",
        "Aşağıdaki butonlara Android cihazınızdan dokunduğunuzda **Obtainium** otomatik olarak açılır ve ilgili uygulama doğru filtrelerle eklenir (Obtainium kurulu değilse indirme sayfasına yönlendirir). Root'suz YouTube ve YouTube Music için önce **Morphe MicroG** kurulmalıdır.",
        "",
        "| Uygulama | Yama / Sürüm | Paket Adı | Obtainium |",
        "| --- | --- | --- | --- |",
    ]
    for app, info in zip(apps, meta):
        redirect_url = obtainium_redirect_url(app)
        lines.append(
            f"| **{app['name']}** | {info['patch_label']} | `{app['id']}` | "
            f"[![Obtainium'da Aç]({BADGE_URL})]({redirect_url}) |"
        )
    lines.extend(
        [
            "",
            "### Toplu İçe Aktarma (Tek Dosya)",
            "",
            f"Morphe MicroG dahil toplam **{len(apps)}** uygulamanın tamamını tek seferde içe aktarmak için [`obtainium.json`](./obtainium.json) dosyasını ([ham indirme bağlantısı]({raw_url})) indirip Obtainium içinde **İçe/Dışa Aktar → Obtainium İçe Aktar** menüsünden yükleyebilirsiniz.",
            "",
            "> **Not:** Uygulamalar cihazınızda zaten kuruluysa içe aktarma sonrası Obtainium'da bir kez **Güncel olarak işaretle (Mark Updated)** yapabilirsiniz.",
            END_MARKER,
        ]
    )
    return "\n".join(lines)


def update_readme(readme_text: str, section_text: str) -> str:
    """Replace the block between BEGIN_MARKER and END_MARKER in README.md."""
    start = readme_text.find(BEGIN_MARKER)
    end = readme_text.find(END_MARKER)
    if start == -1 or end == -1 or end < start:
        raise RuntimeError(f"README.md icinde {BEGIN_MARKER} / {END_MARKER} isaretleri bulunamadi.")
    return readme_text[:start] + section_text + readme_text[end + len(END_MARKER) :]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY") or "riassan/morphe-builder",
        help="Target GitHub repository in owner/repo format.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit with code 1 if obtainium.json or README.md is out of date.",
    )
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[2]
    config_path = root / "config.toml"
    obtainium_path = root / "obtainium.json"
    readme_path = root / "README.md"

    with config_path.open("rb") as f:
        cfg = tomllib.load(f)

    apps, meta = build_entries(cfg, args.repo)
    new_json = json.dumps({"apps": apps, "settings": None}, indent=2, ensure_ascii=False) + "\n"

    old_readme = readme_path.read_text(encoding="utf-8")
    section_text = render_readme_section(apps, meta, args.repo)
    new_readme = update_readme(old_readme, section_text)

    if args.check:
        drifted = []
        if not obtainium_path.exists() or obtainium_path.read_text(encoding="utf-8") != new_json:
            drifted.append("obtainium.json")
        if old_readme != new_readme:
            drifted.append("README.md")
        if drifted:
            print(f"Out of date: {', '.join(drifted)}", file=sys.stderr)
            return 1
        print("OK: obtainium.json and README.md are up to date.")
        return 0

    obtainium_path.write_text(new_json, encoding="utf-8", newline="\n")
    readme_path.write_text(new_readme, encoding="utf-8", newline="\n")
    print(f"Updated obtainium.json and README.md ({len(apps)} apps for {args.repo}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
