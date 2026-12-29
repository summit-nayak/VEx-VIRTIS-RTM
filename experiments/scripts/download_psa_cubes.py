"""Download 7 additional VIRTIS-M-IR cubes (.CAL and .GEO) from ESA PSA archive."""

import os
from pathlib import Path
import time
import urllib.request
import concurrent.futures

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_VIRTIS_DIR = REPO_ROOT / "data" / "virtis"

BASE_URL = "https://archives.esac.esa.int/psa/ftp/VENUS-EXPRESS/VIRTIS/VEX-V-VIRTIS-2-3-V3.0/DATA/MTP004/"

CUBES_TO_DOWNLOAD = [
    "VI0106_01",
    "VI0107_01",
    "VI0110_01",
    "VI0111_01",
    "VI0115_01",
    "VI0116_01",
    "VI0117_01",
]


def download_file(cube_id: str, ext: str) -> bool:
    orb = "VIR" + cube_id[2:6]
    folder = "CALIBRATED" if ext == ".CAL" else "GEOMETRY"
    url = f"{BASE_URL}{orb}/{folder}/{cube_id}{ext}"
    dest_path = DATA_VIRTIS_DIR / f"{cube_id}{ext}"
    part_path = DATA_VIRTIS_DIR / f"{cube_id}{ext}.part"

    if dest_path.exists() and dest_path.stat().st_size > 100000:
        print(f"[EXISTS] {dest_path.name} ({dest_path.stat().st_size / 1024 / 1024:.2f} MB)")
        return True

    for attempt in range(1, 5):
        try:
            print(f"[DOWNLOADING] {cube_id}{ext} (attempt {attempt})...")
            # Resume if partial exists
            resume_pos = part_path.stat().st_size if part_path.exists() else 0
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            if resume_pos > 0:
                req.add_header("Range", f"bytes={resume_pos}-")

            with urllib.request.urlopen(req, timeout=60) as resp:
                mode = "ab" if resume_pos > 0 and resp.status == 206 else "wb"
                with open(part_path, mode) as f:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)

            # Move part to final
            part_path.rename(dest_path)
            print(f"[DONE] {dest_path.name} ({dest_path.stat().st_size / 1024 / 1024:.2f} MB)")
            return True
        except Exception as e:
            print(f"[RETRY] {cube_id}{ext} failed attempt {attempt}: {e}")
            time.sleep(2 * attempt)

    return False


def main():
    DATA_VIRTIS_DIR.mkdir(parents=True, exist_ok=True)
    tasks = []
    for cid in CUBES_TO_DOWNLOAD:
        tasks.append((cid, ".CAL"))
        tasks.append((cid, ".GEO"))

    print(f"Starting download of {len(tasks)} files ({len(CUBES_TO_DOWNLOAD)} cubes) into {DATA_VIRTIS_DIR}...")
    t0 = time.time()

    # Run up to 4 concurrent downloads
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(download_file, cid, ext): (cid, ext) for cid, ext in tasks}
        for fut in concurrent.futures.as_completed(futures):
            cid, ext = futures[fut]
            success = fut.result()
            if not success:
                print(f"[FAILED] Failed to download {cid}{ext} after all retries!")

    print(f"All downloads finished in {time.time() - t0:.1f}s.")


if __name__ == "__main__":
    main()
