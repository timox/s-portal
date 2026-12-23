#!/usr/bin/env python3
"""
Script pour peupler les help pages depuis help-pages-seed.json.

Usage:
    python seed-help-pages.py [--dry-run] [--view VIEW]
"""

import json
import sys
import requests
import argparse
from pathlib import Path

# Configuration
API_BASE_URL = "http://localhost:5000"  # Local dev
# API_BASE_URL = "https://portal.example.com"  # Production

# Try multiple locations for seed file
_possible_paths = [
    Path(__file__).parent.parent / "api-preparation" / "help-pages-seed.json",
    Path("/data/sportal/environments/prod/portal/api-preparation/help-pages-seed.json"),
    Path("/tmp/help-pages-seed.json"),
]
SEED_FILE = next((p for p in _possible_paths if p.exists()), _possible_paths[0])

# Headers for local dev (no auth required)
# For production, would need X-Forwarded-User header
HEADERS = {
    "Content-Type": "application/json",
    "X-Forwarded-User": "admin@example.com",  # Override with actual admin user
    "X-Forwarded-Groups": "example-admin-portail",  # Required for admin access
}


def load_seed_data():
    """Load help pages from seed JSON file."""
    if not SEED_FILE.exists():
        print(f"❌ Seed file not found: {SEED_FILE}")
        sys.exit(1)

    with open(SEED_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


def create_help_page(view_id, title, slug, content, dry_run=False):
    """Create a single help page via API."""
    url = f"{API_BASE_URL}/api/applications/portail/content/{view_id}/help-pages"

    payload = {
        "title": title,
        "slug": slug,
        "content": content
    }

    print(f"  📝 [{view_id}:{slug}] {title[:50]}...", end=" ")

    if dry_run:
        print("(dry-run) ✓")
        return True

    try:
        response = requests.post(url, json=payload, headers=HEADERS, timeout=5)

        if response.status_code in (200, 201):
            print("✓")
            return True
        else:
            print(f"✗ ({response.status_code}: {response.text[:80]})")
            return False
    except requests.exceptions.RequestException as e:
        print(f"✗ (Network error: {str(e)[:50]})")
        return False


def main():
    global API_BASE_URL, HEADERS

    parser = argparse.ArgumentParser(
        description="Seed help pages from JSON file"
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="Don't actually create, just show what would be created")
    parser.add_argument("--view", type=str,
                        help="Only seed this specific view (e.g., 'aide', 'applications')")
    parser.add_argument("--api-url", type=str, default=API_BASE_URL,
                        help=f"API base URL (default: {API_BASE_URL})")
    parser.add_argument("--user", type=str, default="admin@example.com",
                        help="Admin user for auth (X-Forwarded-User header)")

    args = parser.parse_args()

    API_BASE_URL = args.api_url
    HEADERS["X-Forwarded-User"] = args.user

    print(f"🌱 Seeding help pages from {SEED_FILE}")
    print(f"   API URL: {API_BASE_URL}")
    if args.dry_run:
        print("   Mode: DRY-RUN (no changes)")
    print()

    seed_data = load_seed_data()

    total = 0
    success = 0

    for view_id, pages in seed_data.items():
        # Skip if specific view requested
        if args.view and view_id != args.view:
            continue

        print(f"📋 View: {view_id}")

        for page in pages:
            title = page.get("title", "")
            slug = page.get("slug", "")
            content = page.get("content", "")

            total += 1
            if create_help_page(view_id, title, slug, content, args.dry_run):
                success += 1

        print()

    print(f"✅ Summary: {success}/{total} help pages created")

    if success < total:
        print(f"⚠️  {total - success} failures")
        sys.exit(1)


if __name__ == "__main__":
    main()
