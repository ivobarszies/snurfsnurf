
import hashlib
import os
import time
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import requests

# ============== CONFIGURATION ==============

NETLIFY_TOKEN = os.environ["NETLIFY_TOKEN"]

# Source website address and destination Netlify site name
SITES = [
    (
        "infinityessentials-art4.netlify.app",
        "infinityessentials-art4",
    ),
    (
        "infinityessentials-movingart4.netlify.app",
        "infinityessentials-movingart4",
    ),
]

OLD_TEXT = b"infinityessentials.netlify"
NEW_TEXT = b"infinity-essentials.netlify"

API_BASE = "https://api.netlify.com/api/v1"

HEADERS = {
    "Authorization": f"Bearer {NETLIFY_TOKEN}",
    "User-Agent": "GitHub-Actions-Netlify-Deploy",
}

# ============================================


def get_hostname(value):
    if not value:
        return None

    if "://" not in value:
        value = "https://" + value

    return urlsplit(value).hostname


def find_netlify_site_id(session, source_domain, destination_name):
    """Find the real internal Netlify ID for the destination site."""

    page = 1

    while True:
        response = session.get(
            f"{API_BASE}/sites",
            params={"per_page": 100, "page": page},
            timeout=45,
        )
        response.raise_for_status()

        sites = response.json()

        for site in sites:
            # Match by the actual website domain.
            domains = [
                site.get("url"),
                site.get("ssl_url"),
                site.get("custom_domain"),
            ]

            domains.extend(site.get("domain_aliases") or [])

            for domain in domains:
                if get_hostname(domain) == source_domain:
                    print(
                        f"Found destination site: {site.get('name')}",
                        flush=True,
                    )
                    return site["id"]

            # Also allow the exact Netlify site name.
            if site.get("name") == destination_name:
                return site["id"]

        if len(sites) < 100:
            break

        page += 1

    raise RuntimeError(
        f"Could not find Netlify site for {source_domain}. "
        "Check token permissions and site access."
    )


def process_site(session, source_domain, destination_name):

    print("\n==================================", flush=True)
    print(f"DOWNLOADING FROM: https://{source_domain}/index.html")
    print(f"DEPLOYING TO: {destination_name}", flush=True)
    print("==================================", flush=True)

    # Resolve the real Netlify internal site ID.
    site_id = find_netlify_site_id(
        session,
        source_domain,
        destination_name,
    )

    site_api = f"{API_BASE}/sites/{site_id}"

    with tempfile.TemporaryDirectory() as temp_dir:

        temp = Path(temp_dir)
        original_file = temp / "index.html"
        modified_file = temp / "modified_index.html"

        # 1. Download this website's own published index.html.
        response = session.get(
            f"https://{source_domain}/index.html",
            timeout=60,
        )
        response.raise_for_status()

        original_html = response.content

        if not original_html.strip():
            raise RuntimeError(
                f"Downloaded index.html is empty: {source_domain}"
            )

        original_file.write_bytes(original_html)

        print("Downloaded index.html successfully.", flush=True)

        # 2. Replace ONLY the requested text.
        replacement_count = original_html.count(OLD_TEXT)

        if replacement_count == 0:
            raise RuntimeError(
                f"Text not found in {source_domain}: "
                f"{OLD_TEXT.decode()}. No deployment made."
            )

        updated_html = original_html.replace(
            OLD_TEXT,
            NEW_TEXT,
        )

        modified_file.write_bytes(updated_html)

        print(
            f"Number of replacements: {replacement_count}",
            flush=True,
        )

        # 3. Retrieve existing deployed file hashes.
        response = session.get(
            f"{site_api}/files",
            timeout=45,
        )
        response.raise_for_status()

        current_files = {
            item["path"]: item["sha"]
            for item in response.json()
        }

        # Support either API path representation.
        index_path = (
            "/index.html"
            if "/index.html" in current_files
            else "index.html"
        )

        if index_path not in current_files:
            raise RuntimeError(
                f"Could not find index.html in destination "
                f"{destination_name}."
            )

        print(
            f"Existing deployed files: {len(current_files)}",
            flush=True,
        )

        # 4. Preserve every file hash except index.html.
        new_sha = hashlib.sha1(updated_html).hexdigest()

        manifest = current_files.copy()
        manifest[index_path] = new_sha

        # 5. Create deployment on the correct Netlify site.
        response = session.post(
            f"{site_api}/deploys",
            json={"files": manifest},
            timeout=60,
        )
        response.raise_for_status()

        deploy = response.json()
        deploy_id = deploy["id"]

        print(f"Created deployment: {deploy_id}", flush=True)

        # 6. Upload the modified HTML as index.html.
        required = deploy.get("required", [])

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

            print(
                "Uploaded modified file as index.html.",
                flush=True,
            )
        else:
            print(
                "Netlify already has this exact index.html content.",
                flush=True,
            )

        # 7. Wait for this deployment to become ready.
        print("Waiting for deployment...", flush=True)

        for attempt in range(90):

            response = session.get(
                f"{API_BASE}/deploys/{deploy_id}",
                timeout=30,
            )
            response.raise_for_status()

            state = response.json().get("state")

            if state == "ready":
                print(
                    f"DEPLOYMENT READY: https://{source_domain}",
                    flush=True,
                )
                break

            if state in ("error", "failed"):
                raise RuntimeError(
                    f"Netlify deployment failed for "
                    f"{destination_name}: {state}"
                )

            time.sleep(2)

        else:
            raise TimeoutError(
                f"Deployment timed out: {destination_name}"
            )

    # Temporary files are deleted before the next website starts.
    print(
        f"TEMPORARY FILES CLEANED: {destination_name}",
        flush=True,
    )


def main():

    if not NETLIFY_TOKEN.strip():
        raise RuntimeError("NETLIFY_TOKEN is empty.")

    with requests.Session() as session:

        session.headers.update(HEADERS)

        # Strictly sequential processing.
        for source_domain, destination_name in SITES:

            process_site(
                session,
                source_domain,
                destination_name,
            )

    print(
        "\nBOTH WEBSITES SUCCESSFULLY DEPLOYED!",
        flush=True,
    )


if __name__ == "__main__":
    main()
