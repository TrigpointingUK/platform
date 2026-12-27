"""
Files from replaced SPA builds are served from an S3 bucket whose name appears in
Terraform, nginx and the deployment workflow. A mismatch would go unnoticed until
visitors with an older version open started getting 404s.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github" / "workflows" / "web-build.yml").read_text()
NGINX = (ROOT / "web" / "nginx.conf").read_text()


def test_bucket_name_is_the_same_everywhere():
    terraform = ROOT / "terraform" / "modules" / "spa-ecs-service" / "assets.tf"
    assert (
        'bucket        = "${var.project_name}-spa-assets-${var.environment}"'
        in terraform.read_text()
    )
    assert (
        "BUCKET: trigpointing-spa-assets-${{ steps.env.outputs.environment }}"
        in WORKFLOW
    )
    hosts = re.search(r"map \$host \$asset_archive_host \{(.*?)\}", NGINX, re.DOTALL)
    assert hosts is not None
    assert dict(re.findall(r"(\S+)\s+(\S+)\.s3\.eu-west-1\S+;", hosts.group(1))) == {
        "trigpointing.me": "trigpointing-spa-assets-staging",
        "default": "trigpointing-spa-assets-production",
    }


def test_assets_are_archived_before_the_image_is_published():
    archive = WORKFLOW.index("- name: Archive hashed assets")
    assert archive < WORKFLOW.index("- name: Build and push Docker image")


def test_deployments_do_not_purge_the_whole_zone():
    assert "purge_everything" not in WORKFLOW


@pytest.fixture
def run_purge(tmp_path):
    """Run the purge script with a stand-in for curl that records each request."""
    sent = tmp_path / "sent"
    curl = tmp_path / "curl"
    curl.write_text(
        "#!/usr/bin/env bash\n"
        'while [ $# -gt 0 ]; do [ "$1" = -d ] && echo "$2" >> "$SENT"; shift; done\n'
        'echo "$REPLY_JSON"\n'
    )
    curl.chmod(0o755)

    def run(paths, reply):
        result = subprocess.run(
            [ROOT / "scripts" / "purge_spa_cache.sh", "https://trigpointing.uk"],
            input="\n".join(paths),
            text=True,
            capture_output=True,
            env={
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "SENT": str(sent),
                "REPLY_JSON": json.dumps(reply),
                "CLOUDFLARE_API_TOKEN": "token",
                "CLOUDFLARE_ZONE_ID": "zone",
            },
        )
        lines = sent.read_text().splitlines() if sent.exists() else []
        return result, [json.loads(line)["files"] for line in lines]

    return run


def test_purge_sends_unhashed_files_in_batches(run_purge):
    icons = [f"/icons/{i}.png" for i in range(65)]
    result, batches = run_purge(
        ["/assets/index-AAAAAAAA.js", *icons], {"success": True}
    )
    assert result.returncode == 0, result.stderr
    assert [len(batch) for batch in batches] == [30, 30, 5]
    assert sum(batches, []) == [f"https://trigpointing.uk{icon}" for icon in icons]


def test_purge_fails_when_cloudflare_reports_an_error(run_purge):
    result, _ = run_purge(["/favicon.ico"], {"success": False, "errors": []})
    assert result.returncode != 0
    assert "purge failed" in result.stderr


def test_purge_fails_without_any_files(run_purge):
    result, batches = run_purge([], {"success": True})
    assert result.returncode != 0
    assert batches == []
