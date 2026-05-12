#!/usr/bin/env python3
"""Enrich candidates with metadata: star counts, upvotes, org info, timestamps.

Usage: python scripts/enrich.py [input_json] [output_json]
  - input_json: scored candidates (default: output/raw/candidates.json)
  - output_json: enriched output (default: output/raw/enriched.json)

Requires GITHUB_TOKEN in .env for higher rate limits.
"""

import json
import os
import re
import sys
import time
import urllib.request
import urllib.parse

GITHUB_API = "https://api.github.com"
ARXIV_RE = re.compile(r'(\d{4}\.\d{4,5})')


def load_env():
    """Load .env file."""
    env_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), '.env')
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    os.environ.setdefault(k.strip(), v.strip())


def github_api(path, token=None):
    """Call GitHub API."""
    url = f"{GITHUB_API}/{path}" if not path.startswith('http') else path
    headers = {
        'Accept': 'application/vnd.github.v3+json',
        'User-Agent': 'AIForSecReport/1.0'
    }
    if token:
        headers['Authorization'] = f'token {token}'
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except Exception as e:
        print(f"  GitHub API error: {e}", file=sys.stderr)
        return None


def get_repo_info(full_name, token=None):
    """Get detailed repo info from GitHub API."""
    data = github_api(f"repos/{full_name}", token)
    if not data:
        return None
    return {
        'stars': data.get('stargazers_count', 0),
        'forks': data.get('forks_count', 0),
        'created_at': (data.get('created_at') or '')[:10],
        'updated_at': (data.get('updated_at') or '')[:10],
        'pushed_at': (data.get('pushed_at') or '')[:10],
        'language': data.get('language'),
        'license': (data.get('license') or {}).get('spdx_id', ''),
        'org': data.get('organization', {}).get('login', '') if data.get('organization') else data.get('owner', {}).get('login', ''),
        'description': (data.get('description') or '')[:300],
        'topics': data.get('topics', []),
    }


def get_paper_upvotes(arxiv_id):
    """Try to get paper engagement metrics from HuggingFace papers API."""
    url = f"https://huggingface.co/api/papers/{arxiv_id}"
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'AIForSecReport/1.0'})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
            return data.get('upvotes', 0)
    except Exception:
        return 0


def enrich_paper(paper, token=None):
    """Enrich a paper entry with metadata."""
    enriched = dict(paper)

    # Get upvotes from HuggingFace
    arxiv_id = paper.get('id', '')
    if arxiv_id:
        upvotes = get_paper_upvotes(arxiv_id)
        enriched['upvotes'] = upvotes
        time.sleep(0.5)

    # Get repo stars if github_repos available
    repos = paper.get('github_repos', [])
    enriched['repo_info'] = []
    for repo_name in repos[:3]:  # max 3 repos per paper
        info = get_repo_info(repo_name, token)
        if info:
            enriched['repo_info'].append(info)
        time.sleep(1)

    # Extract org from authors
    authors = paper.get('authors', [])
    enriched['org'] = authors[0] if authors else ''

    return enriched


def enrich_repo(repo, token=None):
    """Enrich a GitHub repo entry with fresh metadata."""
    enriched = dict(repo)
    full_name = repo.get('full_name', '')

    if full_name:
        info = get_repo_info(full_name, token)
        if info:
            enriched.update(info)
        time.sleep(1)

    # Check for arxiv paper link in description
    desc = repo.get('description', '')
    arxiv_ids = ARXIV_RE.findall(desc)
    if arxiv_ids:
        enriched['arxiv_ids'] = arxiv_ids
        # Get upvotes for first paper
        upvotes = get_paper_upvotes(arxiv_ids[0])
        enriched['paper_upvotes'] = upvotes

    return enriched


def main():
    load_env()
    token = os.environ.get('GITHUB_TOKEN', '')

    input_path = sys.argv[1] if len(sys.argv) > 1 else 'output/raw/candidates.json'
    output_path = sys.argv[2] if len(sys.argv) > 2 else 'output/raw/enriched.json'

    if not os.path.exists(input_path):
        print(f"Input file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    with open(input_path) as f:
        candidates = json.load(f)

    enriched = []
    papers = candidates.get('papers', [])
    repos = candidates.get('repos', [])

    print(f"Enriching {len(papers)} papers and {len(repos)} repos...", file=sys.stderr)

    for i, paper in enumerate(papers):
        print(f"  [{i+1}/{len(papers)}] Paper: {paper.get('id', '?')}", file=sys.stderr)
        enriched_paper = enrich_paper(paper, token)
        enriched.append({'type': 'paper', 'data': enriched_paper})

    for i, repo in enumerate(repos):
        print(f"  [{i+1}/{len(repos)}] Repo: {repo.get('full_name', '?')}", file=sys.stderr)
        enriched_repo_data = enrich_repo(repo, token)
        enriched.append({'type': 'repo', 'data': enriched_repo_data})

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, 'w') as f:
        json.dump({'total': len(enriched), 'items': enriched}, f, indent=2, ensure_ascii=False)

    print(f"Done. Enriched {len(enriched)} items -> {output_path}", file=sys.stderr)


if __name__ == '__main__':
    main()
