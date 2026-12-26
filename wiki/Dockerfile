# Pin the point release: 1.45.6 image ships PHP 8.3.36 (CVE-2026-109618/109619 "PHP2Shell")
FROM mediawiki:1.45.6

WORKDIR /var/www/html

# tools + build deps (PHP provides $PHPIZE_DEPS)
RUN set -eux; \
apt-get update; \
apt-get install -y --no-install-recommends git unzip $PHPIZE_DEPS; \
pecl install redis; \
docker-php-ext-enable redis; \
    apt-get purge -y --auto-remove -o APT::Autoremove::RecommendsImportant=false $PHPIZE_DEPS; \
    rm -rf /var/lib/apt/lists/*

# Clone MediaWiki extensions
RUN set -eux; \
  cd extensions; \
  git clone -b REL1_45 https://gerrit.wikimedia.org/r/mediawiki/extensions/PluggableAuth; \
  git clone -b REL1_45 https://gerrit.wikimedia.org/r/mediawiki/extensions/OpenIDConnect; \
  git clone -b REL1_45 https://gerrit.wikimedia.org/r/mediawiki/extensions/ChangeAuthor; \
  git clone -b REL1_45 https://gerrit.wikimedia.org/r/mediawiki/extensions/MobileFrontend

# Install composer and update dependencies for the OIDC extension. The installer
# must stay out of the web root (this WORKDIR): Apache would run it for anyone.
COPY composer.local.json /var/www/html/
RUN php -r "copy('https://getcomposer.org/installer','/tmp/composer-setup.php');" \
 && php /tmp/composer-setup.php --install-dir=/usr/local/bin --filename=composer \
 && rm /tmp/composer-setup.php \
 && composer update -n --no-dev --no-security-blocking

# The web installer is never needed in production (upgrades run via
# maintenance/run.php update), and a known upgrade key would unlock it.
RUN rm -rf /var/www/html/mw-config

RUN a2enmod rewrite remoteip
COPY apache-shorturl-root.conf /etc/apache2/conf-available/shorturl-root.conf
RUN a2enconf shorturl-root
COPY apache-performance.conf /etc/apache2/conf-available/performance.conf
RUN a2enconf performance
COPY apache-visitor-ip.conf /etc/apache2/conf-available/visitor-ip.conf
RUN a2enconf visitor-ip


# Bake parameterised LocalSettings.php into image
COPY LocalSettings.php /var/www/html/LocalSettings.php
COPY trig-assets/ /var/www/html/trig-assets/
COPY maintenance/deprovisionAuth0User.php /var/www/html/maintenance/deprovisionAuth0User.php

# Static robots.txt
COPY robots.txt /var/www/html/robots.txt

EXPOSE 80
