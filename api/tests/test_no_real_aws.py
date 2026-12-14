"""Guard: the test suite must never run with real AWS credentials."""

import boto3


def test_tests_use_dummy_aws_credentials():
    # Set in api/tests/__init__.py. If this fails, an unmocked boto3 call in any
    # test could act on the real (production) buckets.
    creds = boto3.Session().get_credentials()
    assert creds is not None
    assert creds.access_key == "testing"
