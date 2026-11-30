import hashlib
import os
import re
import time
from pathlib import Path

import requests

# ============ CONFIG ============

NETLIFY_TOKEN = os.environ["NETLIFY_TOKEN"]

SITES = [
    "infinityessentials-art4.netlify.app",
    "infinityessentials-movingart4.netlify.app",
]

OLD_DOMAIN = b"infinityessentials.netlify"
NEW_DOMAIN = b"infinity-essentials.netlify"

API_BASE = "https://api.netlify.com/api/v1"

HEADERS = {
    "Authorization": f"Bearer {NETLIFY_TOKEN}",
    "User-Agent": "GitHub-Actions-Netlify-Deploy",
}

# =================================


def sha1_bytes(content: bytes) -> str:
    return hashlib.sha1(content).hexdigest()


def get_current_files(session: requests.Session, site_id: str) -> dict:
    response = session.get(
        f"{API_BASE}/sites/{site_id}/files",
        timeout=30,
    )
    response.raise_for_status()
    return {item["path"]: item["sha"] for item in response.json()}


def deploy_new_index(session: requests.Session, site_id: str) -> None:
    print(f"\n=== Processing {site_id} ===", flush=True)

    original_path = Path("index.html")
    output_path = Path("modified_index.html")

    try:
        # 1. Download this site's currently published index.html.
        response = session.get(
            f"https://{site_id}/index.html",
            timeout=45,
        )
        response.raise_for_status()

        content_type = response.headers.get("Content-Type", "").lower()
        if "text/html" not in content_type:
            raise RuntimeError(
                f"Expected HTML from {site_id}/index.html; "
                f"received Content-Type: {content_type or 'unknown'}"
            )

        original_html = response.content
        if not original_html.strip():
            raise RuntimeError(f"Downloaded index.html is empty for {site_id}")

        original_path.write_bytes(original_html)
        print("Downloaded this site's own index.html", flush=True)

        # 2. Replace only the exact domain as a whole domain token.
        pattern = re.escape(OLD_DOMAIN) + rb"(?![A-Za-z0-9.-])"
        updated_html, replacement_count = re.subn(
            pattern,
            NEW_DOMAIN,
            original_html,
        )

        print(f"Replacements: {replacement_count}", flush=True)

        if replacement_count == 0:
            print("No matching domain found; skipping this site's deploy.")
            return

        output_path.write_bytes(updated_html)

        # 3. Get this site's existing deployed file hashes.
        current_files = get_current_files(session, site_id)
        print(f"Found {len(current_files)} existing deployed files", flush=True)

        if "/index.html" not in current_files:
            raise RuntimeError(
                f"/index.html was not found in Netlify's file list for {site_id}"
            )

        # 4. Keep every existing file hash and replace only index.html.
        new_sha = sha1_bytes(updated_html)
        files_digest = current_files.copy()
        files_digest["/index.html"] = new_sha

        # 5. Create the new deploy.
        response = session.post(
            f"{API_BASE}/sites/{site_id}/deploys",
            json={"files": files_digest},
            timeout=45,
        )
        response.raise_for_status()

        deploy = response.json()
        deploy_id = deploy["id"]
        required = deploy.get("required", [])

        print(f"Created deploy: {deploy_id}", flush=True)

        # 6. Upload the changed index only if Netlify requests its hash.
        if new_sha in required:
            response = session.put(
                f"{API_BASE}/deploys/{deploy_id}/files/index.html",
                headers={"Content-Type": "application/octet-stream"},
                data=updated_html,
                timeout=60,
            )
            response.raise_for_status()
            print("Uploaded modified index.html", flush=True)
        else:
            print("Netlify already has the index file content; upload not needed.")

        # 7. Wait for this deploy to become ready before processing the next site.
        print("Waiting for deploy to become ready...", flush=True)

        for _ in range(90):
            response = session.get(
                f"{API_BASE}/deploys/{deploy_id}",
                timeout=30,
            )
            response.raise_for_status()

            state = response.json().get("state")

            if state == "ready":
                print(f"DEPLOY READY: https://{site_id}", flush=True)
                return

            if state in ("error", "failed"):
                raise RuntimeError(
                    f"Netlify deploy {deploy_id} failed with state: {state}"
                )

            time.sleep(2)

        raise TimeoutError(
            f"Deploy {deploy_id} did not become ready within 3 minutes"
        )

    finally:
        # Clean up before the next site's index.html is downloaded.
        original_path.unlink(missing_ok=True)
        output_path.unlink(missing_ok=True)
        print("Temporary files cleaned up", flush=True)


def main() -> None:
    if not NETLIFY_TOKEN.strip():
        raise RuntimeError("NETLIFY_TOKEN is empty")

    with requests.Session() as session:
        session.headers.update(HEADERS)

        # Deliberately sequential: finish site 1 before starting site 2.
        for site in SITES:
            deploy_new_index(session, site)

    print("\nALL REQUESTED DEPLOYS COMPLETED!", flush=True)


if __name__ == "__main__":
    main()
