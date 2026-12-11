# Forum (phpBB)

- **Sign-in, administrators and break-glass access:**
  [forum/ext/teasel/auth0/README.md](../../forum/ext/teasel/auth0/README.md).
  Members sign in with Auth0. The username/password form at
  `ucp.php?mode=login&local=1` works for founder accounts only.
- **Tests:** `make forum-test` (unit) and `make forum-e2e` (the real image
  against MySQL and a fake Auth0). CI runs both before building the image.
- **Extensions shipped in the image:** [forum/ext/README.md](../../forum/ext/README.md)
- **Theme:** [STYLING_CUSTOMIZATION.md](STYLING_CUSTOMIZATION.md)

The forum runs in production only, and merging to `main` deploys it.
