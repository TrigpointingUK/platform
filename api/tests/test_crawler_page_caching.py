"""
The website answers /trigs/<id> and /logs/<id> differently for crawlers, at the
same URL. A cached crawler page would reach ordinary visitors, so neither nginx
nor the Cloudflare rules may let it be cached.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_page_bypass_rule_wins_over_the_general_cache_rule(environment):
    """Cloudflare applies the last matching rule, so the bypass must come later."""
    text = (ROOT / "terraform" / environment / "cache_rules.tf").read_text()
    descriptions = re.findall(r'^\s*description\s*=\s*"(.+)"', text, re.MULTILINE)

    general = [i for i, d in enumerate(descriptions) if d.startswith("Respect origin")]
    bypass = [i for i, d in enumerate(descriptions) if d.startswith("Bypass cache")]
    assert len(general) == len(bypass) == 1
    assert bypass[0] > general[0]


def test_nginx_marks_the_crawler_page_uncacheable():
    config = (ROOT / "web" / "nginx.conf").read_text()
    block = re.search(r"location ~ \^/og-proxy/.*?\n    \}", config, re.DOTALL)
    assert block is not None
    assert "proxy_hide_header Cache-Control;" in block.group()
    assert 'add_header Cache-Control "no-store" always;' in block.group()
