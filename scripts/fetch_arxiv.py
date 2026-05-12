#!/usr/bin/env python3
"""Fetch recent arxiv papers from specified categories.

Strategy: Dual-pass scanning for maximum coverage.
- Pass 1 (RSS): returns ALL of today's announcements per category, no truncation
- Pass 2 (API keyword search): 30-day lookback window with keyword queries,
  catches papers that RSS missed (cross-listed, delayed indexing, RSS failures)
"""

import xml.etree.ElementTree as ET
import json
import sys
import re
import urllib.request
import urllib.parse
import time
from datetime import datetime, timedelta

NS = {'atom': 'http://www.w3.org/2005/Atom', 'arxiv': 'http://arxiv.org/schemas/atom'}
GITHUB_URL_RE = re.compile(r'https?://github\.com/([a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+)')


def extract_github_urls(text):
    """Extract GitHub repo URLs from text."""
    if not text:
        return []
    matches = GITHUB_URL_RE.findall(text)
    repos = []
    for m in matches:
        parts = m.rstrip('/').split('/')
        if len(parts) == 2 and parts[1] not in ('issues', 'pulls', 'wiki', 'blob', 'tree'):
            repos.append(m)
    return repos


# ============================================================
# RSS fetcher (Pass 1) — returns today's full announcements
# ============================================================

def fetch_rss(category):
    """Fetch today's papers from arxiv RSS feed."""
    url = f"https://rss.arxiv.org/rss/{category}"
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'ClaudeMonitor/1.0'})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()
    except Exception as e:
        print(f"RSS error for {category}: {e}", file=sys.stderr)
        return None


def parse_rss(xml_data, default_category):
    """Parse arxiv RSS XML into paper dicts."""
    root = ET.fromstring(xml_data)
    papers = []
    dc_ns = 'http://purl.org/dc/elements/1.1/'
    arxiv_ns = 'http://arxiv.org/schemas/atom'

    for item in root.findall('.//item'):
        link = item.find('link')
        if link is None or not link.text:
            continue
        paper_id = link.text.split('/abs/')[-1].split('v')[0]

        title = (item.find('title').text or '').strip().replace('\n', ' ').replace('  ', ' ')

        desc = item.find('description').text or ''
        summary = ''
        if 'Abstract:' in desc:
            summary = desc.split('Abstract:', 1)[-1].strip()[:800]
        elif desc:
            summary = desc[:800]
        summary = summary.replace('\n', ' ').replace('  ', ' ')

        # Categories
        cats = [c.text for c in item.findall('category') if c.text]
        if not cats:
            cats = [default_category]

        # Authors
        creator = item.find(f'{{{dc_ns}}}creator')
        authors = []
        if creator is not None and creator.text:
            authors = [a.strip() for a in creator.text.split(',')][:5]

        # Published date
        pub = item.find('pubDate')
        published = ''
        if pub is not None and pub.text:
            parts = pub.text.split()
            if len(parts) >= 4:
                months = {'Jan': '01', 'Feb': '02', 'Mar': '03', 'Apr': '04',
                          'May': '05', 'Jun': '06', 'Jul': '07', 'Aug': '08',
                          'Sep': '09', 'Oct': '10', 'Nov': '11', 'Dec': '12'}
                published = f"{parts[3]}-{months.get(parts[2], '00')}-{parts[1].zfill(2)}"

        # Announce type (new/cross/replace)
        at = item.find(f'{{{arxiv_ns}}}announce_type')
        announce = at.text if at is not None and at.text else ''

        # GitHub links
        github_repos = list(set(extract_github_urls(summary + ' ' + desc)))

        papers.append({
            'id': paper_id,
            'full_id': paper_id + 'v1',
            'title': title,
            'summary': summary,
            'published': published,
            'categories': cats,
            'primary_category': cats[0] if cats else default_category,
            'authors': authors,
            'comment': '',
            'github_repos': github_repos,
            'url': f"https://arxiv.org/abs/{paper_id}",
            'announce_type': announce,
            'source': 'rss'
        })
    return papers


# ============================================================
# API fetcher — for category backfill and keyword search
# ============================================================

def fetch_api(query, max_results=50):
    """Fetch papers from arxiv REST API with arbitrary query."""
    params = urllib.parse.urlencode({
        'search_query': query,
        'start': 0,
        'max_results': max_results,
        'sortBy': 'submittedDate',
        'sortOrder': 'descending'
    })
    url = f"https://export.arxiv.org/api/query?{params}"
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'ClaudeMonitor/1.0'})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except Exception as e:
        print(f"API error for query '{query[:60]}': {e}", file=sys.stderr)
        return None


def fetch_api_category(category, max_results=200):
    """Fetch recent papers from a category via API (fallback for RSS)."""
    return fetch_api(f"cat:{category}", max_results)


def parse_api(xml_data):
    """Parse arxiv API XML response into paper dicts."""
    root = ET.fromstring(xml_data)
    papers = []
    for entry in root.findall('atom:entry', NS):
        id_elem = entry.find('atom:id', NS)
        if id_elem is None or not id_elem.text:
            continue
        paper_id_raw = id_elem.text
        paper_id = paper_id_raw.split('/abs/')[-1]
        base_id = paper_id.split('v')[0] if 'v' in paper_id else paper_id

        title_elem = entry.find('atom:title', NS)
        if title_elem is None or not title_elem.text:
            continue
        title = title_elem.text.strip().replace('\n', ' ').replace('  ', ' ')

        summary_elem = entry.find('atom:summary', NS)
        summary = (summary_elem.text or '').strip().replace('\n', ' ').replace('  ', ' ') if summary_elem is not None else ''

        pub_elem = entry.find('atom:published', NS)
        published = pub_elem.text[:10] if pub_elem is not None and pub_elem.text else ''

        categories = [c.get('term') for c in entry.findall('atom:category', NS)]
        primary = entry.find('arxiv:primary_category', NS)
        primary_cat = primary.get('term') if primary is not None else ''

        authors = [a.find('atom:name', NS).text for a in entry.findall('atom:author', NS)
                   if a.find('atom:name', NS) is not None and a.find('atom:name', NS).text]

        comment_elem = entry.find('arxiv:comment', NS)
        comment = comment_elem.text.strip() if comment_elem is not None and comment_elem.text else ''

        github_repos = list(set(
            extract_github_urls(comment) + extract_github_urls(summary)
        ))

        papers.append({
            'id': base_id,
            'full_id': paper_id,
            'title': title,
            'summary': summary[:800],
            'published': published,
            'categories': categories,
            'primary_category': primary_cat,
            'authors': authors[:5],
            'comment': comment[:200],
            'github_repos': github_repos,
            'url': f"https://arxiv.org/abs/{paper_id}"
        })
    return papers


# ============================================================
# Main
# ============================================================

def main():
    config_path = sys.argv[1] if len(sys.argv) > 1 else 'config/keywords.json'
    state_path = sys.argv[2] if len(sys.argv) > 2 else 'state.json'
    # Optional: --api-only flag to force API mode (skip RSS, only use API)
    use_api = '--api-only' in sys.argv

    with open(config_path) as f:
        config = json.load(f)
    with open(state_path) as f:
        state = json.load(f)

    categories = config['arxiv']['categories']
    max_results = config['arxiv'].get('max_results_per_category', 200)
    scanned_ids = set(state.get('scanned_arxiv_ids', []))

    if state.get('last_arxiv_scan'):
        cutoff = state['last_arxiv_scan'][:10]
    else:
        cutoff = (datetime.utcnow() - timedelta(days=2)).strftime('%Y-%m-%d')

    all_papers = {}
    pass1_count = 0
    pass2_count = 0

    # Calculate days since last scan to determine if we need API backfill
    days_since_last = (datetime.utcnow() - datetime.fromisoformat(cutoff)).days if cutoff else 7
    need_backfill = days_since_last > 1

    # ============================================================
    # Pass 1a: RSS — gets today's (latest) announcements
    # ============================================================

    if not use_api:
        print("=== Pass 1a: RSS category scan (today's papers) ===", file=sys.stderr)
        for cat in categories:
            print(f"[RSS] Fetching {cat}...", file=sys.stderr)
            xml_data = fetch_rss(cat)
            if xml_data is None:
                print(f"  RSS failed for {cat}, will rely on API backfill", file=sys.stderr)
                need_backfill = True
                continue
            papers = parse_rss(xml_data, cat)
            print(f"  Got {len(papers)} papers", file=sys.stderr)

            for p in papers:
                if p['id'] not in scanned_ids:
                    if p['id'] not in all_papers:
                        all_papers[p['id']] = p
                        pass1_count += 1
            time.sleep(1)

        print(f"Pass 1a (RSS) complete: {pass1_count} new papers", file=sys.stderr)

    # ============================================================
    # Pass 1b: API category backfill — covers days between last scan and today
    # Always runs if: --api-only flag, or days_since_last > 1, or RSS failed
    # This ensures we never miss papers from days we didn't run
    # ============================================================

    if use_api or need_backfill:
        print(f"\n=== Pass 1b: API category backfill (since {cutoff}, {days_since_last} days gap) ===",
              file=sys.stderr)
        # Scale max_results based on gap size: more days = need more results
        backfill_max = min(max_results * max(days_since_last, 1), 500)
        for cat in categories:
            print(f"[API] Fetching {cat} (max {backfill_max})...", file=sys.stderr)
            xml_data = fetch_api_category(cat, backfill_max)
            if xml_data is None:
                continue
            papers = parse_api(xml_data)
            backfill_new = 0
            for p in papers:
                if p['id'] not in scanned_ids and p['published'] >= cutoff:
                    if p['id'] not in all_papers:
                        p['source'] = 'api_backfill'
                        all_papers[p['id']] = p
                        pass1_count += 1
                        backfill_new += 1
            print(f"  {len(papers)} results, {backfill_new} new after dedup", file=sys.stderr)
            time.sleep(3)

        print(f"Pass 1b (API backfill) complete: total pass1 = {pass1_count}", file=sys.stderr)

    # ============================================================
    # Pass 2: API keyword search (30-day lookback)
    # Catches papers missed by RSS: cross-listed, delayed indexing,
    # niche topics pushed out of category top-100
    # ============================================================

    keyword_queries = config['arxiv'].get('keyword_queries', [])
    keyword_max_results = config['arxiv'].get('keyword_max_results', 50)
    lookback_days = config['arxiv'].get('keyword_lookback_days', 30)
    keyword_cutoff = (datetime.utcnow() - timedelta(days=lookback_days)).strftime('%Y-%m-%d')

    if keyword_queries:
        print(f"\n=== Pass 2: Keyword search ({lookback_days}-day lookback, {len(keyword_queries)} queries) ===",
              file=sys.stderr)

        for i, kw in enumerate(keyword_queries):
            # Search across all categories with keyword
            query = f'all:"{kw}"'
            print(f"[KW {i+1}/{len(keyword_queries)}] Searching: {kw} (max {keyword_max_results})...",
                  file=sys.stderr)

            xml_data = fetch_api(query, keyword_max_results)
            if xml_data is None:
                time.sleep(5)
                continue

            papers = parse_api(xml_data)
            kw_new = 0
            for p in papers:
                if p['id'] not in scanned_ids and p['published'] >= keyword_cutoff:
                    if p['id'] not in all_papers:
                        p['source'] = 'keyword_search'
                        all_papers[p['id']] = p
                        pass2_count += 1
                        kw_new += 1

            print(f"  Got {len(papers)} results, {kw_new} new", file=sys.stderr)
            # Respect arxiv rate limit: 1 request per 3 seconds
            time.sleep(5)

        print(f"Pass 2 complete: {pass2_count} additional papers", file=sys.stderr)

    # Build paper -> repo correlation map
    paper_repo_map = {}
    for p in all_papers.values():
        for repo in p.get('github_repos', []):
            paper_repo_map[repo] = p['id']

    result = {
        'cutoff_date': cutoff,
        'keyword_cutoff_date': keyword_cutoff if keyword_queries else cutoff,
        'total_new': len(all_papers),
        'pass1_count': pass1_count,
        'pass2_count': pass2_count,
        'papers': list(all_papers.values()),
        'paper_repo_map': paper_repo_map
    }

    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    print(f"\nFetch complete: {len(all_papers)} papers "
          f"(Pass 1: {pass1_count}, Pass 2: {pass2_count}), "
          f"{len(paper_repo_map)} repo links",
          file=sys.stderr)


if __name__ == '__main__':
    main()
