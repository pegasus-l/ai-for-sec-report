#!/usr/bin/env python3
"""Fetch recent GitHub repos related to AI security research.

Strategy: Dual-channel scanning for maximum coverage.
- Channel 1 (NEW): repos created after cutoff — catches brand new projects
- Channel 2 (UPDATED): repos pushed after cutoff — catches old projects with new activity
Both channels use topic-based + keyword-based searches with pagination."""

import json
import os
import re
import sys
import time
import urllib.request
import urllib.parse
from datetime import datetime, timedelta

GITHUB_API = "https://api.github.com"
ARXIV_RE = re.compile(r'arxiv[.:](?:org/abs/|)(\d{4}\.\d{4,5})', re.IGNORECASE)


def search_repos(query, sort="updated", per_page=100, page=1, token=None):
    """Search GitHub repos. per_page max is 100 for GitHub API."""
    params = urllib.parse.urlencode({
        'q': query,
        'sort': sort,
        'order': 'desc',
        'per_page': min(per_page, 100),
        'page': page
    })
    url = f"{GITHUB_API}/search/repositories?{params}"
    headers = {
        'Accept': 'application/vnd.github.v3+json',
        'User-Agent': 'ClaudeMonitor/1.0'
    }
    if token:
        headers['Authorization'] = f'token {token}'

    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
            remaining = resp.headers.get('X-RateLimit-Remaining', '?')
            print(f"  -> {data.get('total_count', 0)} total, page {page}, "
                  f"rate remaining: {remaining}", file=sys.stderr)
            return data
    except Exception as e:
        print(f"Error searching '{query[:80]}': {e}", file=sys.stderr)
        return {'items': [], 'total_count': 0}


def search_with_pagination(query, max_pages=5, sort="stars", token=None):
    """Search with pagination to get more results.
    GitHub search API returns max 1000 results (10 pages of 100).
    We cap at max_pages to balance coverage vs rate limiting."""
    all_items = []
    for page in range(1, max_pages + 1):
        result = search_repos(query, sort=sort, per_page=100, page=page, token=token)
        items = result.get('items', [])
        all_items.extend(items)
        total = result.get('total_count', 0)
        # Stop if we've got all results or this page was empty
        if not items or len(all_items) >= total:
            break
        delay = 2 if token else 6
        time.sleep(delay)
    return all_items


def extract_arxiv_ids(text):
    """Extract arxiv paper IDs from text."""
    if not text:
        return []
    return ARXIV_RE.findall(text)


def repo_to_dict(repo, scan_source=""):
    """Convert GitHub API repo object to our format."""
    description = repo.get('description') or ''
    arxiv_ids = extract_arxiv_ids(description)

    return {
        'full_name': repo['full_name'],
        'name': repo['name'],
        'owner': repo['owner']['login'],
        'description': description[:500],
        'url': repo['html_url'],
        'stars': repo['stargazers_count'],
        'forks': repo.get('forks_count', 0),
        'language': repo.get('language'),
        'created_at': repo['created_at'][:10],
        'updated_at': repo['updated_at'][:10],
        'pushed_at': (repo.get('pushed_at') or '')[:10],
        'topics': repo.get('topics', []),
        'license': (repo.get('license') or {}).get('spdx_id', ''),
        'arxiv_ids': arxiv_ids,
        'scan_source': scan_source
    }


def run_queries(topics, keyword_queries, date_filter, scan_source, max_pages, min_stars, token, all_repos, scanned):
    """Run topic + keyword searches with a given date filter."""
    count = 0

    # Topic-based search
    for topic in topics:
        query = f"topic:{topic} {date_filter} stars:>={min_stars}"
        print(f"[{scan_source}] topic:{topic}", file=sys.stderr)
        items = search_with_pagination(query, max_pages=max_pages, token=token)
        for repo in items:
            full_name = repo['full_name']
            if full_name not in scanned and full_name not in all_repos:
                all_repos[full_name] = repo_to_dict(repo, scan_source)
                count += 1
        delay = 3 if token else 8
        time.sleep(delay)

    # Keyword-based search
    for kw in keyword_queries:
        query = f"{kw} {date_filter} stars:>={min_stars}"
        print(f"[{scan_source}] kw: {kw}", file=sys.stderr)
        items = search_with_pagination(query, max_pages=max_pages, token=token)
        for repo in items:
            full_name = repo['full_name']
            if full_name not in scanned and full_name not in all_repos:
                all_repos[full_name] = repo_to_dict(repo, scan_source)
                count += 1
        delay = 3 if token else 8
        time.sleep(delay)

    return count


def main():
    config_path = sys.argv[1] if len(sys.argv) > 1 else 'config/keywords.json'
    state_path = sys.argv[2] if len(sys.argv) > 2 else 'state.json'

    with open(config_path) as f:
        config = json.load(f)
    with open(state_path) as f:
        state = json.load(f)

    token = os.environ.get('GITHUB_TOKEN')
    if not token:
        # Try .env file
        env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env')
        if os.path.exists(env_path):
            with open(env_path) as f:
                for line in f:
                    if line.startswith('GITHUB_TOKEN='):
                        token = line.strip().split('=', 1)[1].strip('"').strip("'")
                        break
    if not token:
        print("WARNING: No GITHUB_TOKEN set. Rate limit is 10 requests/min. "
              "Set GITHUB_TOKEN env var for 30 requests/min.", file=sys.stderr)

    topics = config['github']['topics']
    keyword_queries = config['github'].get('keyword_queries', [])
    creation_queries = config['github'].get('creation_queries', [])
    min_stars = config['github'].get('min_stars', 3)
    max_pages = config['github'].get('max_pages_per_query', 5)
    scanned = set(state.get('scanned_repos', []))

    if state.get('last_github_scan'):
        cutoff = state['last_github_scan'][:10]
    else:
        cutoff = (datetime.utcnow() - timedelta(days=7)).strftime('%Y-%m-%d')

    all_repos = {}

    # ============================================================
    # Channel 1: NEW repos (created after cutoff)
    # Catches brand new projects that just appeared
    # ============================================================

    print(f"=== Channel 1: NEW repos (created:>{cutoff}) ===", file=sys.stderr)
    new_count = run_queries(
        topics, keyword_queries,
        date_filter=f"created:>{cutoff}",
        scan_source="new",
        max_pages=max_pages,
        min_stars=0,  # New repos may not have stars yet
        token=token,
        all_repos=all_repos,
        scanned=scanned
    )
    # Also run creation-specific queries with stars>=0
    for kw in creation_queries:
        query = f"{kw} created:>{cutoff} stars:>=0"
        print(f"[new] creation: {kw}", file=sys.stderr)
        items = search_with_pagination(query, max_pages=1, token=token)
        for repo in items:
            full_name = repo['full_name']
            if full_name not in scanned and full_name not in all_repos:
                all_repos[full_name] = repo_to_dict(repo, "new")
                new_count += 1
        delay = 3 if token else 8
        time.sleep(delay)

    print(f"Channel 1 complete: {new_count} new repos", file=sys.stderr)

    # ============================================================
    # Channel 2: UPDATED repos (pushed after cutoff)
    # Catches old projects with significant recent activity
    # ============================================================

    print(f"\n=== Channel 2: UPDATED repos (pushed:>{cutoff}) ===", file=sys.stderr)
    updated_count = run_queries(
        topics, keyword_queries,
        date_filter=f"pushed:>{cutoff}",
        scan_source="updated",
        max_pages=max_pages,
        min_stars=min_stars,
        token=token,
        all_repos=all_repos,
        scanned=scanned
    )
    print(f"Channel 2 complete: {updated_count} updated repos", file=sys.stderr)

    # Build repo->arxiv correlation map
    repo_paper_map = {}
    for name, repo in all_repos.items():
        for aid in repo.get('arxiv_ids', []):
            repo_paper_map[name] = aid

    output = {
        'cutoff_date': cutoff,
        'total_new': len(all_repos),
        'new_repos_count': new_count,
        'updated_repos_count': updated_count,
        'repos': sorted(all_repos.values(), key=lambda x: x['stars'], reverse=True),
        'repo_paper_map': repo_paper_map
    }
    json.dump(output, sys.stdout, ensure_ascii=False, indent=2)
    print(f"\nFetch complete: {len(all_repos)} repos "
          f"(new: {new_count}, updated: {updated_count}), "
          f"{len(repo_paper_map)} paper links",
          file=sys.stderr)


if __name__ == '__main__':
    main()
