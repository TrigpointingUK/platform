# MediaWiki Docker Image

[wiki/](../../wiki/) builds the custom MediaWiki image that runs `wiki.trigpointing.uk` (production only). For infrastructure, secrets, deployment and maintenance, see [docs/mediawiki-deployment.md](../mediawiki-deployment.md).

## What's in the image

- A pinned `mediawiki:<version>` base image (Apache + mod_php)
- Extensions cloned from Wikimedia Gerrit on the `REL1_xx` branch that matches the base image: **PluggableAuth**, **OpenIDConnect**, **ChangeAuthor** and **MobileFrontend**. Cite, SyntaxHighlight_GeSHi, VisualEditor, WikiEditor and the skins come bundled with MediaWiki.
- `jumbojett/openid-connect-php`, installed through [composer.local.json](../../wiki/composer.local.json)
- The `redis` PHP extension, for Valkey
- [LocalSettings.php](../../wiki/LocalSettings.php), built into the image. It holds no secrets and reads everything sensitive from environment variables, which ECS fills from Secrets Manager.
- The Apache config for root-level short URLs and worker sizing, the homepage video assets (`trig-assets/`), the `deprovisionAuth0User` maintenance script and `robots.txt`
- No web installer: `mw-config/` is deleted

Uploads aren't in the image. They live on EFS, mounted at `/var/www/html/images`.

## Building

GitHub Actions ([mediawiki-build.yml](../../.github/workflows/mediawiki-build.yml)) builds on pushes to `develop` or `main` that touch `wiki/**`, and pushes to `ghcr.io/trigpointinguk/platform/wiki`:

- `develop` → `:develop` (built only, never deployed)
- `main` → `:main` and `:latest`, then a forced redeployment of the ECS service

To check a change locally before pushing:

```bash
cd wiki && docker build -t tuk-wiki-test .
tests/test_visitor_ip.sh tuk-wiki-test   # PHP must see the visitor's address, not the load balancer's
```

The container won't serve pages on its own. `LocalSettings.php` needs a MySQL database and real `MW_SECRET_KEY` / `MW_UPGRADE_KEY` values, and it refuses to start on missing or placeholder keys.

## Security notes

- Keep secrets out of `LocalSettings.php`. Add new ones to the `trigpointing-mediawiki-app-secrets` secret and the task definition in [terraform/modules/mediawiki/main.tf](../../terraform/modules/mediawiki/main.tf).
- Pin every cloned extension to a release branch or commit. Never clone a default branch.
- Auth0 controls rights through groupsync at sign-in. See [docs/runbooks/wiki-deprovision.md](../runbooks/wiki-deprovision.md) for how to remove someone's access.
