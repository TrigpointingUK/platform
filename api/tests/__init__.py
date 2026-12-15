"""
Test package.

Never let a test reach real AWS. Developers run the suite with admin credentials in
their environment, and an unmocked boto3 call would then act on the real (production)
buckets. Dummy credentials make any such call fail authentication instead.

This lives here rather than in conftest.py because the package __init__ is imported
before conftest.py, and so before anything imports boto3 or creates a client.
"""

import os

os.environ.pop("AWS_PROFILE", None)
os.environ.pop("AWS_SESSION_TOKEN", None)
os.environ["AWS_ACCESS_KEY_ID"] = "testing"
os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"
os.environ["AWS_DEFAULT_REGION"] = "eu-west-1"
os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
