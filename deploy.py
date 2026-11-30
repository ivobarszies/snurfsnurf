
import hashlib
import os
import time
import tempfile
from pathlib import Path

import requests

# ============== CONFIGURATION ==============

NETLIFY_TOKEN = os.environ["NETLIFY_TOKEN"]

# Each pair: (download URL hostname, Netlify destination site name)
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

# The ONLY replacement allowed
OLD_TEXT = b"infinityessentials.netlify"
NEW_TEXT = b"infinity-essentials.netlify"

API_BASE = "https://api.netlify.com/api/v1"

HEADERS = {
    "Authorization": f"Bearer {NETLIFY_TOKEN}",
    "User-Agent": "GitHub-Actions-Netlify-Deploy",
}

# ============================================


def process_site(session, source_domain, destination_name):

    print("\n==================================", flush=True)
    print(f"SOURCE: {source_domain}", flush=True)
    print(f"DESTINATION: {destination_name}", flush=True)
    print("==================================", flush=True)

    # Netlify accepts the site slug in place of its site ID.
    site_api = f"{API_BASE}/sites/{destination_name}"

    with tempfile.TemporaryDirectory() as temp_dir:

        temp = Path(temp_dir)
        original_file = temp / "index.html"
        modified_file = temp / "modified_index.html"

        # 1. Download from the full .netlify.app address.
        response = session.get(
            f"https://{source_domain}/index.html",
            timeout=60,
        )
        response.raise_for_status()

        original_html = response.content

        if not original_html.strip():
            raise RuntimeError("Downloaded index.html is empty.")

        original_file.write_bytes(original_html)

        print("Downloaded original index.html", flush=True)

        # 2. Replace ONLY the requested text.
        count = original_html.count(OLD_TEXT)

        if count == 0:
            raise RuntimeError(
                f"Text not found in {source_domain}: "
                f"{OLD_TEXT.decode()}"
            )

        updated_html = original_html.replace(
            OLD_TEXT,
            NEW_TEXT,
        )

        modified_file.write_bytes(updated_html)

        print(f"Replacements: {count}", flush=True)

        # 3. Retrieve the destination site's existing file manifest.
        response = session.get(
            f"{site_api}/files",
            timeout=45,
        )
        response.raise_for_status()

        current_files = {
            item["path"]: item["sha"]
            for item in response.json()
        }

        if "/index.html" not in current_files:
            raise RuntimeError(
                f"Destination {destination_name} has no /index.html"
            )

        print(
            f"Existing files preserved: {len(current_files)}",
            flush=True,
        )

        # 4. Change only the index.html hash.
        new_sha = hashlib.sha1(updated_html).hexdigest()

        manifest = current_files.copy()
        manifest["/index.html"] = new_sha

        # 5. Create deploy on the destination site.
        response = session.post(
            f"{site_api}/deploys",
            json={"files": manifest},
            timeout=60,
        )
        response.raise_for_status()

        deploy = response.json()
        deploy_id = deploy["id"]

        print(f"Deploy created: {deploy_id}", flush=True)

        # 6. Upload only the changed index.html if required.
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

            print("Updated index.html uploaded.", flush=True)

        else:
            print(
                "Netlify already has the required file content.",
                flush=True,
            )

        # 7. Wait for this deployment to finish.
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
                    f"SUCCESS: {destination_name}",
                    flush=True,
                )
                break

            if state in ("error", "failed"):
                raise RuntimeError(
                    f"Deployment failed: {destination_name}, "
                    f"state={state}"
                )

            time.sleep(2)

        else:
            raise TimeoutError(
                f"Deployment timed out: {destination_name}"
            )

    # Temporary folder is automatically deleted here.
    print(f"CLEANUP COMPLETE: {destination_name}", flush=True)


def main():

    if not NETLIFY_TOKEN.strip():
        raise RuntimeError("NETLIFY_TOKEN is empty.")

    with requests.Session() as session:

        session.headers.update(HEADERS)

        # Strictly sequential: second site starts only after
        # first deployment has finished and temporary files are gone.
        for source_domain, destination_name in SITES:

            process_site(
                session,
                source_domain,
                destination_name,
            )

    print("\nBOTH DEPLOYMENTS COMPLETED!", flush=True)


if __name__ == "__main__":
    main()
