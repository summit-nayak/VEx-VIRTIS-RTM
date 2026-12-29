#!/usr/bin/env python3
"""Download the 10 VIRTIS-M-IR cubes (.CAL and .GEO) via ESA PSA public EPN-TAP API.

The legacy FTP/HTTPS path (archives.esac.esa.int/psa/ftp/...) now requires COSMOS
authentication (HTTP 401 as of Nov 2026). This script uses ESA's unauthenticated
EPN-TAP direct product retrieval endpoint so reviewers can reproduce the 10-cube
dataset without a COSMOS login, and optionally fetches the USGS Magellan global
topography GeoTIFF.

Usage:
    python experiments/scripts/download_psa_cubes.py [--include-magellan] [--workers 4]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import io
from pathlib import Path
import time
import urllib.request
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_VIRTIS_DIR = REPO_ROOT / "data" / "virtis"
DATA_MAGELLAN_DIR = REPO_ROOT / "data" / "magellan"

PSA_EPN_TAP_URL = (
    "https://psa.esa.int/psa-tap/data"
    "?retrieval_access=DIRECT&retrieval_type=PRODUCT&tapclient=EPN-TAP"
    "&id=VEX-V-VIRTIS-2/3-V3.0:DATA:{cube_id}{ext}"
)
MAGELLAN_URL = (
    "https://planetarymaps.usgs.gov/mosaic/Venus_Magellan_Topography_Global_4641m_v02.tif"
)
MAGELLAN_FILENAME = "Venus_Magellan_Topography_Global_4641m_v02.tif"

CUBES_TO_DOWNLOAD = [
    "VI0106_01",
    "VI0107_01",
    "VI0110_01",
    "VI0111_01",
    "VI0112_01",
    "VI0113_01",
    "VI0114_01",
    "VI0115_01",
    "VI0116_01",
    "VI0117_01",
]


def download_virtis_file(
    cube_id: str,
    ext: str,
    dest_dir: Path = DATA_VIRTIS_DIR,
    max_attempts: int = 4,
) -> bool:
    """Download a single VIRTIS-M-IR .CAL or .GEO file from ESA PSA EPN-TAP."""
    target_name = f"{cube_id}{ext}"
    dest_path = dest_dir / target_name
    tmp_path = dest_dir / f"{target_name}.tmp"

    if dest_path.exists() and dest_path.stat().st_size > 100_000:
        print(f"[EXISTS] {dest_path.name} ({dest_path.stat().st_size / 1024 / 1024:.2f} MB)")
        return True

    url = PSA_EPN_TAP_URL.format(cube_id=cube_id, ext=ext)
    for attempt in range(1, max_attempts + 1):
        try:
            print(f"[DOWNLOADING] {target_name} (attempt {attempt}/{max_attempts})...")
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=180) as resp:
                raw = resp.read()

            if raw[:2] == b"PK":
                with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                    matches = [
                        n for n in zf.namelist() if n.upper().endswith(target_name.upper())
                    ]
                    if not matches:
                        raise RuntimeError(
                            f"Expected {target_name} in zip archive, found: {zf.namelist()}"
                        )
                    payload = zf.read(matches[0])
                source_note = "from zip"
            else:
                payload = raw
                source_note = "direct"

            if len(payload) <= 100_000:
                raise RuntimeError(
                    f"Downloaded payload for {target_name} unexpectedly small ({len(payload)} bytes)"
                )

            tmp_path.write_bytes(payload)
            tmp_path.replace(dest_path)
            print(
                f"[DONE] {dest_path.name} ({dest_path.stat().st_size / 1024 / 1024:.2f} MB, {source_note})"
            )
            return True
        except Exception as exc:
            print(f"[RETRY] {target_name} failed attempt {attempt}: {exc}")
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            time.sleep(2 * attempt)

    return False


def download_magellan_tif(
    dest_dir: Path = DATA_MAGELLAN_DIR,
    max_attempts: int = 4,
) -> bool:
    """Download the USGS Magellan global topography GeoTIFF (~67 MB)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / MAGELLAN_FILENAME
    tmp_path = dest_dir / f"{MAGELLAN_FILENAME}.tmp"

    if dest_path.exists() and dest_path.stat().st_size > 60_000_000:
        print(f"[EXISTS] {dest_path.name} ({dest_path.stat().st_size / 1024 / 1024:.2f} MB)")
        return True

    for attempt in range(1, max_attempts + 1):
        try:
            print(f"[DOWNLOADING] {MAGELLAN_FILENAME} (attempt {attempt}/{max_attempts})...")
            req = urllib.request.Request(MAGELLAN_URL, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=180) as resp:
                payload = resp.read()
            if len(payload) <= 60_000_000:
                raise RuntimeError(
                    f"Downloaded Magellan GeoTIFF unexpectedly small ({len(payload)} bytes)"
                )
            tmp_path.write_bytes(payload)
            tmp_path.replace(dest_path)
            print(f"[DONE] {dest_path.name} ({dest_path.stat().st_size / 1024 / 1024:.2f} MB)")
            return True
        except Exception as exc:
            print(f"[RETRY] {MAGELLAN_FILENAME} failed attempt {attempt}: {exc}")
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            time.sleep(2 * attempt)

    return False


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download the 10 VIRTIS-M-IR cubes (and optionally Magellan topography)."
    )
    parser.add_argument(
        "--include-magellan",
        action="store_true",
        help="Also download USGS Venus_Magellan_Topography_Global_4641m_v02.tif into data/magellan/.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DATA_VIRTIS_DIR,
        help="Destination directory for VIRTIS .CAL/.GEO files (default: data/virtis/).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Number of concurrent downloads (default: 4).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    tasks = [(cid, ext) for cid in CUBES_TO_DOWNLOAD for ext in (".CAL", ".GEO")]
    print(
        f"Downloading {len(tasks)} VIRTIS files ({len(CUBES_TO_DOWNLOAD)} cubes) "
        f"via ESA PSA EPN-TAP into {args.output_dir}..."
    )
    t0 = time.time()

    failed: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = {
            executor.submit(download_virtis_file, cid, ext, args.output_dir): f"{cid}{ext}"
            for cid, ext in tasks
        }
        if args.include_magellan:
            futures[executor.submit(download_magellan_tif, DATA_MAGELLAN_DIR)] = MAGELLAN_FILENAME

        for fut in concurrent.futures.as_completed(futures):
            label = futures[fut]
            if not fut.result():
                print(f"[FAILED] Could not download {label} after all retries.")
                failed.append(label)

    print(f"Finished in {time.time() - t0:.1f}s ({len(failed)} failed).")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
