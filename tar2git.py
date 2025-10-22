#!/usr/bin/env python3
import os
import re
import tarfile
import subprocess
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup


# --- CONFIGURATION ---
BASE_URL = "http://dl.exactcode.de/oss/exact-image/"
AUTHOR_NAME = "Rene Rebe"
AUTHOR_EMAIL = "rene@exactcode.de"
DOWNLOADS_DIR = "downloads"
REPO_DIR = "exactcode-exactimage"


def parse_archive_listing(url):
    """Parse HTML listing and return list of archive URLs."""
    print(f"[*] Fetching HTML listing from {url}")
    r = requests.get(url)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    archives = []
    for link in soup.find_all("a", href=True):
        href = link["href"]
        # if re.match(r"exact-image-.*\\.tar\\.bz2$", href):
        if re.match(r"exact-image-.*\.tar\.bz2$", href):
            archives.append(urljoin(url, href))
    print(f"[*] Found {len(archives)} archives")
    return archives


def get_last_modified(url):
    """Fetch the Last-Modified header and return datetime."""
    r = requests.head(url, allow_redirects=True)
    r.raise_for_status()
    lm = r.headers.get("Last-Modified")
    if not lm:
        raise ValueError(f"No Last-Modified header for {url}")
    dt = datetime.strptime(lm, "%a, %d %b %Y %H:%M:%S %Z")
    dt = dt.replace(tzinfo=timezone.utc)
    return dt


def download_file(url, dest_dir, mod_time):
    """Download file to dest_dir and set modification time."""
    filename = os.path.basename(url)
    dest_path = os.path.join(dest_dir, filename)

    # Skip download if file already exists
    if os.path.exists(dest_path):
        print(f"[*] Skipping existing {filename}")
        return dest_path

    print(f"[*] Downloading {filename}")
    with requests.get(url, stream=True) as r:
        r.raise_for_status()
        with open(dest_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)

    # Set file modification time to match HTTP Last-Modified
    mtime = mod_time.timestamp()
    os.utime(dest_path, (mtime, mtime))
    return dest_path


def extract_archive(archive_path, target_dir):
    """Extract .tar.bz2 archive into target_dir, stripping first path component."""
    print(f"[*] Extracting {os.path.basename(archive_path)} (strip top-level folder)")
    with tarfile.open(archive_path, "r:bz2") as tar:
        members = []
        for member in tar.getmembers():
            parts = member.name.split("/", 1)
            if len(parts) == 2:
                member.name = parts[1]
                members.append(member)
            elif len(parts) == 1:
                member.name = parts[0]
                members.append(member)
        tar.extractall(target_dir, members=members)


def git(*args, cwd=".", env=None):
    subprocess.run(["git"] + list(args), cwd=cwd, check=True, env=env)


def init_git_repo(path):
    print("[*] Initializing Git repository")
    os.makedirs(path, exist_ok=True)
    git("init", cwd=path)


def version_from_filename(filename):
    """Extract version string from filename -> v0.9.0"""
    m = re.search(r"exact-image-([0-9.]+)\.tar\.bz2$", filename)
    if not m:
        raise ValueError(f"Could not extract version from {filename}")
    return f"v{m.group(1)}"


def main():
    os.makedirs(DOWNLOADS_DIR, exist_ok=True)
    os.makedirs(REPO_DIR, exist_ok=True)

    archives = parse_archive_listing(BASE_URL)
    meta = []

    # Step 2: Download all and record modification times
    for url in archives:
        filename = os.path.basename(url)
        local_path = os.path.join(DOWNLOADS_DIR, filename)

        if os.path.exists(local_path):
            # Use local mtime instead of HTTP
            ts = os.path.getmtime(local_path)
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
            print(f"[*] Using cached file {filename} (mtime {dt})")
        else:
            try:
                dt = get_last_modified(url)
            except Exception as e:
                print(f"[!] Warning: {e}")
                continue
            local_path = download_file(url, DOWNLOADS_DIR, dt)

        meta.append((url, local_path, dt))

    # Step 4: Sort by last-modified (or local mtime)
    meta.sort(key=lambda x: x[2])

    # Step 3: Init git repo
    init_git_repo(REPO_DIR)

    # Step 5 & 6: Process each archive in order
    for i, (url, archive_path, mod_time) in enumerate(meta, start=1):
        version = version_from_filename(os.path.basename(archive_path))
        print(f"\n[*] Processing {version} ({mod_time})")

        # Clean repo (except .git)
        for entry in os.listdir(REPO_DIR):
            if entry == ".git":
                continue
            subprocess.run(["rm", "-rf", os.path.join(REPO_DIR, entry)], check=True)

        extract_archive(archive_path, REPO_DIR)

        git("add", ".", cwd=REPO_DIR)

        env = os.environ.copy()
        date_str = mod_time.strftime("%Y-%m-%dT%H:%M:%S %z")
        env.update({
            "GIT_AUTHOR_NAME": AUTHOR_NAME,
            "GIT_AUTHOR_EMAIL": AUTHOR_EMAIL,
            "GIT_AUTHOR_DATE": date_str,
            "GIT_COMMITTER_NAME": AUTHOR_NAME,
            "GIT_COMMITTER_EMAIL": AUTHOR_EMAIL,
            "GIT_COMMITTER_DATE": date_str,
        })

        # Commit and tag with version
        git("commit", "-m", version, cwd=REPO_DIR, env=env)
        git("tag", version, cwd=REPO_DIR, env=env)

    print("\n[✓] Conversion complete.")
    print(f"    Git repository created at: {REPO_DIR}")
    print(f"    Downloads stored in: {DOWNLOADS_DIR}")


if __name__ == "__main__":
    main()
