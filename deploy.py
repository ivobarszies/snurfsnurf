
import hashlib
import os
import time
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import requests

# ============== CONFIGURATION ==============

NETLIFY_TOKEN = os.environ["NETLIFY_TOKEN"]

# These are the two websites from which index.html is downloaded.
SITE_DOMAINS = [
    "infinityessentials-art4.netlify.app",
    "infinityessentials-movingart4.netlify.app",
]

# The ONLY text replacement.
OLD_TEXT = b"infinityessentials.netlify"
NEW_TEXT = b"infinity-essentials.netlify"

API_BASE = "https://api.netlify.com/api/v1"

HEADERS = {
    "Authorization": f"Bearer {NETLIFY_TOKEN}",
    "User-Agent": "GitHub-Actions-Netlify-Deploy",
}

# ============================================


def get_site_id(session, domain):
    """Find the real Netlify site ID belonging to this domain."""

    page = 1

    while True:
        response = session.get(
            f"{API_BASE}/sites",
            params={"per_page": 100, "page": page},
            timeout=30,
        )
        response.raise_for_status()

        sites = response.json()

        for site in sites:
            possible_domains = [
                site.get("url"),
                site.get("ssl_url"),
                site.get("custom_domain"),
            ]

            possible_domains.extend(site.get("domain_aliases") or [])

            for value in possible_domains:
                if not value:
                    continue

                if "://" not in value:
                    value = "https://" + value

                hostname = urlsplit(value).hostname

                if hostname and hostname.lower() == domain.lower():
                    return site["id"]

        if len(sites) < 100:
            break

        page += 1

    raise RuntimeError(
        f"Could not find Netlify site for {domain}. "
        "Check that your token has access to this site."
    )


def get_current_files(session, site_id):
    """Get the existing deployed file manifest."""

    response = session.get(
        f"{API_BASE}/sites/{site_id}/files",
        timeout=30,
    )
    response.raise_for_status()

    return {
        item["path"]: item["sha"]
        for item in response.json()
    }


def process_one_site(session, domain):
    print(f"\n========== STARTING {domain} ==========", flush=True)

    site_id = get_site_id(session, domain)
    print(f"Found Netlify site ID: {site_id}", flush=True)

    # A separate temporary folder is created and automatically
    # deleted before the next website is processed.
    with tempfile.TemporaryDirectory() as temp_folder:

        temp_path = Path(temp_folder)
        original_path = temp_path / "index.html"
        modified_path = temp_path / "modified_index.html"

        # 1. Download this website's OWN published index.html.
        response = session.get(
            f"https://{domain}/index.html",
            timeout=60,
        )
        response.raise_for_status()

        original_html = response.content

        if not original_html.strip():
            raise RuntimeError(f"Downloaded index.html is empty: {domain}")

        original_path.write_bytes(original_html)

        print("Downloaded this website's index.html", flush=True)

        # 2. Replace ONLY the requested text.
        updated_html = original_html.replace(OLD_TEXT, NEW_TEXT)

        replacement_count = original_html.count(OLD_TEXT)

        print(f"Replacements made: {replacement_count}", flush=True)

        if replacement_count == 0:
            raise RuntimeError(
                f"Text '{OLD_TEXT.decode()}' was not found in "
                f"{domain}/index.html. No deployment was made."
            )

        modified_path.write_bytes(updated_html)

        # Confirm no other bytes were changed.
        expected_html = original_html.replace(OLD_TEXT, NEW_TEXT)

        if updated_html != expected_html:
            raise RuntimeError("Unexpected HTML modification detected.")

        # 3. Get the existing deployed files.
        current_files = get_current_files(session, site_id)

        if "/index.html" not in current_files:
            raise RuntimeError(
                f"/index.html not found in Netlify file list for {domain}"
            )

        print(
            f"Existing deployed files: {len(current_files)}",
            flush=True,
        )

        # 4. Keep every existing file and change ONLY index.html's hash.
        new_sha = hashlib.sha1(updated_html).hexdigest()

        files_digest = current_files.copy()
        files_digest["/index.html"] = new_sha

        # 5. Create the new Netlify deployment.
        response = session.post(
            f"{API_BASE}/sites/{site_id}/deploys",
            json={"files": files_digest},
            timeout=60,
        )
        response.raise_for_status()

        deploy = response.json()
        deploy_id = deploy["id"]
        required = deploy.get("required", [])

        print(f"Created deploy: {deploy_id}", flush=True)

        # 6. Upload ONLY the changed index.html if requested by Netlify.
        if new_sha in required:
            response = session.put(
                f"{API_BASE}/deploys/{deploy_id}/files/index.html",
                headers={
                    "Content-Type": "application/octet-stream"
                },
                data=updated_html,
                timeout=60,
            )
            response.raise_for_status()

            print("Updated index.html uploaded.", flush=True)
        else:
            print(
                "Netlify already has this file content; "
                "no upload required.",
                flush=True,
            )

        # 7. Wait until this website's deployment is ready.
        print("Waiting for deployment to finish...", flush=True)

        for attempt in range(90):
            response = session.get(
                f"{API_BASE}/deploys/{deploy_id}",
                timeout=30,
            )
            response.raise_for_status()

            state = response.json().get("state")

            if state == "ready":
                print(
                    f"SUCCESS: https://{domain}",
                    flush=True,
                )
                break

            if state in ("error", "failed"):
                raise RuntimeError(
                    f"Netlify deployment failed for {domain}: {state}"
                )

            time.sleep(2)

        else:
            raise TimeoutError(
                f"Deployment timed out for {domain}"
            )

    # Temporary folder and its files have now been deleted.
    print(f"CLEANUP COMPLETE: {domain}", flush=True)
    print(f"========== FINISHED {domain} ==========", flush=True)


def main():
    if not NETLIFY_TOKEN.strip():
        raise RuntimeError("NETLIFY_TOKEN is empty.")

    with requests.Session() as session:
        session.headers.update(HEADERS)

        # IMPORTANT: Sequential processing.
        # Site 2 cannot start until site 1 has finished and cleaned up.
        for domain in SITE_DOMAINS:
            process_one_site(session, domain)

    print(
        "\nALL TWO WEBSITES SUCCESSFULLY PROCESSED!",
        flush=True,
    )


if __name__ == "__main__":
    main()
