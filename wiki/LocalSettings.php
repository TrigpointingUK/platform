<?php
# -- Basics --
$wgSitename             = getenv('MW_SITENAME') ?: 'TrigpointingUK Wiki';
$wgServer               = getenv('MW_SERVER')   ?: 'https://wiki.trigpointing.uk';
$wgScriptPath           = "";  // adjust if you deploy under /w
$wgArticlePath          = '/$1';     // emit /PageTitle links instead of /wiki/PageTitle
$wgUsePathInfo          = true;      // (usually true by default)
$wgLogo                 = "https://trigpointing.uk/TUK-Logo.svg";
$wgFavicon              = "https://trigpointing.uk/favicon.ico";
$wgLanguageCode         = "en-GB";
$wgLocaltimezone        = "Europe/London";
$wgForceHTTPS           = true;
$wgMainPageIsDomainRoot = true;  // Make / redirect to main page cleanly
$wgMainPage             = "TrigpointingUK";  // Define which page is the main page

# Production error handling - suppress display and exclude debug-level PHP output.
# The ECS logging driver captures stderr, so allowing notices/deprecations or
# MediaWiki debug output here can create very high CloudWatch Logs ingestion.
error_reporting( E_ERROR | E_PARSE | E_CORE_ERROR | E_COMPILE_ERROR | E_RECOVERABLE_ERROR );
ini_set( 'display_errors', 0 );
$wgShowExceptionDetails = false;
$wgShowDBErrorBacktrace = false;

# Optional debug settings for troubleshooting (uncomment if needed)
# $wgDebugLogFile = 'php://stderr';
// $wgDebugToolbar = true;
// $wgShowExceptionDetails = true;
// $wgDebugLogGroups['PluggableAuth'] = 'php://stderr';
// $wgDebugLogGroups['OpenIDConnect'] = 'php://stderr';

# -- Rights --
$wgRightsText = "Creative Commons Attribution-ShareAlike";
$wgRightsUrl = "https://creativecommons.org/licenses/by-sa/4.0/";
$wgRightsIcon = "$wgResourceBasePath/resources/assets/licenses/cc-by-sa.png";

# -- DB --
$wgDBtype         = 'mysql';
$wgDBserver       = getenv('MEDIAWIKI_DB_HOST') ?: 'localhost';
$wgDBname         = getenv('MEDIAWIKI_DB_NAME') ?: 'mediawiki';
$wgDBuser         = getenv('MEDIAWIKI_DB_USER') ?: 'wiki';
$wgDBpassword     = getenv('MEDIAWIKI_DB_PASSWORD') ?: '';
$wgDBTableOptions = 'ENGINE=InnoDB, DEFAULT CHARSET=utf8mb4';
$wgDBprefix       = getenv('MEDIAWIKI_DB_PREFIX') ?: '';


# -- Keys (store in Secrets Manager and pass as env) --
# Fail closed: Terraform seeds the secret with public 'CHANGE-ME-…' placeholders,
# so refuse to run if a key is missing, still a placeholder, or too short.
foreach ( [ 'MW_SECRET_KEY', 'MW_UPGRADE_KEY' ] as $mwKeyName ) {
    $mwKeyValue = (string)getenv( $mwKeyName );
    if ( strlen( $mwKeyValue ) < 16 || stripos( $mwKeyValue, 'CHANGE-ME' ) === 0 ) {
        error_log( "LocalSettings.php: $mwKeyName is missing, a placeholder, or shorter than 16 characters; refusing to start." );
        if ( PHP_SAPI !== 'cli' ) {
            http_response_code( 503 );
            header( 'Content-Type: text/plain; charset=utf-8' );
            echo "Wiki configuration error.\n";
        }
        exit( 1 );
    }
}
$wgSecretKey      = getenv('MW_SECRET_KEY');
$wgUpgradeKey     = getenv('MW_UPGRADE_KEY');
unset( $mwKeyName, $mwKeyValue );


# --- Redis / Valkey (ElastiCache) ---
$redisHost        = getenv('CACHE_HOST') ?: 'valkey.trigpointing.local';
$redisPort        = (int)(getenv('CACHE_PORT') ?: 6379);
$useTls           = (getenv('CACHE_TLS') ?: 'true') === 'true';

if ($redisHost !== '') {
    $server = ($useTls ? 'tls://' : '') . $redisHost . ':' . $redisPort;

    $wgObjectCaches['redis'] = [
        'class'           => 'RedisBagOStuff',
        'servers'         => [ $server ],
        'persistent'      => true,
        'connectTimeout'  => 1.0,
    ];

    $wgMainCacheType    = 'redis';
    $wgParserCacheType  = 'redis';
    $wgSessionCacheType = 'redis';

    $wgJobTypeConf['default'] = [
        'class'       => 'JobQueueRedis',
        'redisServer' => $server,
        'redisConfig' => [],
    ];
} else {
    $wgMainCacheType    = 'db';
    $wgParserCacheType  = 'db';
    $wgSessionCacheType = 'db';
}
$wgCacheDirectory = '/tmp/mw-cache'; // Used for localisation cache


# -- Uploads on local storage (EFS) --
$wgEnableUploads    = true;
$wgUploadDirectory  = "/var/www/html/images";
$wgUploadPath       = "/images";
$wgFileExtensions   = ['png', 'gif', 'jpg', 'jpeg', 'pdf', 'svg'];
$wgMaxUploadSize    = 20 * 1024 * 1024; // 20MB


# -- Email with SES SMTP --
$wgEnableEmail      = true;
$wgEnableUserEmail  = true;
$wgEmergencyContact = "admin@trigpointing.uk";
$wgPasswordSender   = "noreply@trigpointing.uk";

$smtpUsername = getenv('SMTP_USERNAME');
$smtpPassword = getenv('SMTP_PASSWORD');

if ($smtpUsername && $smtpPassword) {
    $wgSMTP = [
        'host'     => 'email-smtp.eu-west-1.amazonaws.com',
        'IDHost'   => 'wiki.trigpointing.uk',
        'port'     => 587,
        'auth'     => true,
        'username' => $smtpUsername,
        'password' => $smtpPassword,
    ];
}


# -- Auth0 via PluggableAuth + OpenID Connect --
wfLoadExtension( 'PluggableAuth' );
wfLoadExtension( 'OpenIDConnect' );

# Local password login is a break-glass switch (MW_ENABLE_LOCAL_LOGIN). While it
# is off, Auth0 handles all logins and MediaWiki's attempt throttle only lets
# bad actors lock out users, so turn it off. While it is on, keep the default
# throttle so local accounts, including sysops, can't be guessed without limit.
$wgTrigEnableLocalLogin = getenv('MW_ENABLE_LOCAL_LOGIN') === 'true';
if ( !$wgTrigEnableLocalLogin ) {
  $wgPasswordAttemptThrottle = [];
}

$providerURL   = getenv('OIDC_PROVIDER_URL') ?: '';
$clientID      = getenv('OIDC_CLIENT_ID') ?: '';
$clientSecret  = getenv('OIDC_CLIENT_SECRET') ?: '';
$redirectURI   = getenv('OIDC_REDIRECT_URI') ?: ($wgServer . '/wiki/Special:PluggableAuthLogin');

// // Override the end_session_endpoint to use Auth0's native logout
// $wgOpenIDConnect_Config[$providerURL] = [
//   'end_session_endpoint' => 'https://auth.trigpointing.uk/v2/logout?client_id=' . $clientID . '&returnTo=https://wiki.trigpointing.uk/TrigpointingUK',
// ];

// Reuse the member's Auth0 session, so someone already signed in to the main
// site or forum gets onto the wiki without typing their password again (the
// forum works the same way). Groupsync still runs on every login, so rights
// stay current. The cost: with SingleLogout off, logging out of the wiki leaves
// the Auth0 session alive, so "Log in" on the same browser signs the same
// person straight back in until that session ends.
$wgOpenIDConnect_ForceReauth                  = false;
$wgOpenIDConnect_SingleLogout                 = false;  // Log out of all Auth0 applications
// Link a first Auth0 login to an existing local wiki account only by an email
// Auth0 has verified. The nickname is member-chosen, so never migrate by name.
$wgOpenIDConnect_MigrateUsersByEmail          = true;
$wgOpenIDConnect_MigrateUsersByUsername       = false;
// The extension does not check email_verified itself. Blanking an unverified
// email stops it being used for migration and keeps it off new accounts;
// PluggableAuth fills it in on a later login once it is verified.
$wgOpenIDConnect_EmailProcessor = static function ( ?string $email, array $attributes ): ?string {
  return ( ( $attributes['email_verified'] ?? null ) === true ) ? $email : '';
};

$wgGroupPermissions['*']['autocreateaccount'] = true;
$wgGroupPermissions['*']['createaccount']     = false;  // Hide "Create account" link
$wgPluggableAuth_EnableAutoLogin              = false;  // Anonymous access is permitted
$wgPluggableAuth_EnableLocalLogin             = $wgTrigEnableLocalLogin;
$wgPluggableAuth_EnableLocalProperties        = false;  // Users cannot edit their email address etc
$wgPluggableAuth_EnableFastLogout             = true;   // Avoid additional logout confirmation page
$wgPluggableAuth_ButtonLabelLogout            = 'Log out';

# Auth0 is the only source of wiki rights, and it only reaches the wiki at
# login (groupsync below). So nothing may keep a user signed in without going
# back through Auth0: no "keep me logged in" tokens and no bot passwords.
# Removing a role, blocking or deleting someone in Auth0 doesn't end their live
# wiki sessions; see docs/runbooks/wiki-deprovision.md (make wiki-deprovision).
$wgRememberMe         = 'never';
$wgEnableBotPasswords = false;
# Session lifetime in Valkey, renewed by activity: a session ends after 12-24
# hours without a request, or when the browser is closed. Signing back in
# reuses the Auth0 session if it's still alive (no ForceReauth), otherwise it
# asks for the Auth0 password, so keep this generous.
$wgObjectCacheSessionExpiry = 86400;

$wgPluggableAuth_Config = [[
  'plugin' => 'OpenIDConnect',
  'data' => [
    'providerURL'        => $providerURL,
    'clientID'           => $clientID,
    'clientsecret'       => $clientSecret,
    'scope'              => [ 'openid', 'profile', 'email'],
    'preferred_username' => 'nickname',
    'redirectURI'        => $redirectURI,
    'post_logout_redirect_uri' => 'https://wiki.trigpointing.uk',
  ],
  'buttonLabelMessage' => 'auth0-login',
  'groupsyncs' => [
    [
      'type' => 'mapped',
      'map' => [
        'sysop' => ['https://trigpointing.uk/roles' => ['wiki-admin', 'api-admin']],
        // 'bureaucrat' => ['https://trigpointing.uk/roles' => ['tuk-bureaucrat']],
      ],
    ],
  ],
]];




# Auth0 manages all user rights - disable local rights management
unset( $wgGroupPermissions['bureaucrat'] );
unset( $wgRevokePermissions['bureaucrat'] );
unset( $wgAddGroups['bureaucrat'] );
unset( $wgRemoveGroups['bureaucrat'] );
unset( $wgGroupsAddToSelf['bureaucrat'] );
unset( $wgGroupsRemoveFromSelf['bureaucrat'] );
$wgGroupPermissions['sysop']['userrights'] = false;

# Require login to edit (read-only for anonymous users)
$wgGroupPermissions['*']['edit'] = false;           // Anonymous cannot edit
$wgGroupPermissions['*']['createpage'] = false;     // Anonymous cannot create pages
$wgGroupPermissions['*']['createtalk'] = false;     // Anonymous cannot create talk pages
$wgGroupPermissions['user']['edit'] = true;         // Logged-in users can edit
$wgGroupPermissions['user']['createpage'] = true;   // Logged-in users can create
$wgGroupPermissions['user']['createtalk'] = true;   // Logged-in users can create talk

# -- Extensions --
wfLoadExtension( 'ChangeAuthor' );
$wgGroupPermissions['sysop']['changeauthor'] = true;

wfLoadExtension( 'Cite' );
wfLoadExtension( 'SyntaxHighlight_GeSHi' );
wfLoadExtension( 'VisualEditor' );
wfLoadExtension( 'WikiEditor' );


# -- Styles --
// wfLoadSkin( 'MonoBook' );
wfLoadSkin( 'MinervaNeue' );
wfLoadSkin( 'Timeless' );
wfLoadSkin( 'Vector' );
$wgDefaultSkin = "Vector";

# -- Mobile Frontend --
wfLoadExtension( 'MobileFrontend' );
$wgMFDefaultSkinClass = 'SkinMinerva';  // Use MinervaNeue for mobile devices


# Custom Namespace for Book
define("NS_BOOK", 3036);
define("NS_BOOK_TALK", 3037);

$wgExtraNamespaces[NS_BOOK] = "Book";
$wgExtraNamespaces[NS_BOOK_TALK] = "Book_talk";

$wgNamespaceProtection[NS_BOOK] = array( 'editbook' );
$wgNamespacesWithSubpages[NS_BOOK] = true;
$wgGroupPermissions['sysop']['editbook'] = true;
$wgNamespacesToBeSearchedDefault[NS_BOOK] = true;


# Custom Namespaces for Archive
define("NS_ARCHIVE", 3038);
define("NS_ARCHIVE_TALK", 3039);

$wgExtraNamespaces[NS_ARCHIVE] = "Archive";
$wgExtraNamespaces[NS_ARCHIVE_TALK] = "Archive_talk";

$wgNamespaceProtection[NS_ARCHIVE] = array( 'editarchive' );
$wgNamespacesWithSubpages[NS_ARCHIVE] = true;
$wgGroupPermissions['sysop']['editarchive'] = true;
$wgGroupPermissions['user']['editarchive'] = true;
$wgNamespacesToBeSearchedDefault[NS_ARCHIVE] = true;


# Enable subpages in the main and archive namespace
$wgNamespacesWithSubpages[NS_MAIN] = true;
$wgNamespacesWithSubpages[NS_ARCHIVE] = true;

# -- Sitemap (REST API, available from MediaWiki 1.45+) --
$wgSitemapApiConfig['enabled'] = true;

# -- Homepage video (HLS via Video.js) --
# Usage on the main page content: <trigvideo /> or <trigvideo src=".../master.m3u8" poster="...jpg" />
$wgTrigHomeVideoHlsUrl = getenv('MW_HOME_HLS_URL') ?: 'https://trigpointinguk-videos.s3.eu-west-1.amazonaws.com/hls/hotine/v1/master.m3u8';
$wgTrigHomeVideoPosterUrl = getenv('MW_HOME_HLS_POSTER_URL') ?: '';
# Hosts that a <trigvideo> src or poster may point at, so page editors can't make
# every main-page visitor fetch media from a server of their choosing. The hosts
# of the configured video, poster and wiki are always allowed; add others with
# MW_HOME_VIDEO_HOSTS (comma-separated host names).
$wgTrigHomeVideoAllowedHosts = array_values( array_filter( array_map(
    static fn ( $host ) => strtolower( trim( $host ) ),
    explode( ',', getenv('MW_HOME_VIDEO_HOSTS') ?: '' )
) ) );

$wgHooks['ParserFirstCallInit'][] = static function ( $parser ) {
    $parser->setHook( 'trigvideo', 'wfTrigpointingRenderHomeVideoTag' );
    return true;
};

$wgHooks['BeforePageDisplay'][] = static function ( $out, $skin ) {
    global $wgTrigHomeVideoHlsUrl, $wgScriptPath;

    if ( $wgTrigHomeVideoHlsUrl === '' ) {
        return true;
    }

    $title = $out->getTitle();
    if ( !$title || !$title->isMainPage() ) {
        return true;
    }

    $assetBasePath = rtrim( $wgScriptPath, '/' );
    $cssHref = $assetBasePath . '/trig-assets/trig-home-video.css?v=2';
    $jsHref = $assetBasePath . '/trig-assets/trig-home-video.js?v=2';

    $out->addHeadItem(
        'trig-home-video-css',
        '<link rel="stylesheet" href="' . htmlspecialchars( $cssHref, ENT_QUOTES ) . '">'
    );
    $out->addHeadItem(
        'trig-home-video-js',
        '<script defer src="' . htmlspecialchars( $jsHref, ENT_QUOTES ) . '"></script>'
    );

    return true;
};

function wfTrigpointingRenderHomeVideoTag( $input, array $args, $parser, $frame ) {
    global $wgTrigHomeVideoHlsUrl, $wgTrigHomeVideoPosterUrl;

    $hlsUrlValue = $wgTrigHomeVideoHlsUrl;
    if ( isset( $args['src'] ) && trim( $args['src'] ) !== '' ) {
        $hlsUrlValue = trim( $args['src'] );
        if ( !wfTrigpointingHomeVideoUrlAllowed( $hlsUrlValue ) ) {
            return '';
        }
    }

    if ( $hlsUrlValue === '' ) {
        return '';
    }

    $posterUrlValue = $wgTrigHomeVideoPosterUrl;
    if ( isset( $args['poster'] ) && trim( $args['poster'] ) !== '' ) {
        $posterUrlValue = trim( $args['poster'] );
        if ( !wfTrigpointingHomeVideoUrlAllowed( $posterUrlValue ) ) {
            $posterUrlValue = '';
        }
    }

    $hlsUrl = htmlspecialchars( $hlsUrlValue, ENT_QUOTES );
    $posterAttr = '';
    if ( $posterUrlValue !== '' ) {
        $posterAttr = ' data-poster="' . htmlspecialchars( $posterUrlValue, ENT_QUOTES ) . '"';
    }

    return '<div class="trig-home-video" data-hls-src="' . $hlsUrl . '"' . $posterAttr . '></div>';
}

# True if $url is an https URL, without credentials, on an allowed host (see
# $wgTrigHomeVideoAllowedHosts). Used for the src and poster a page supplies.
function wfTrigpointingHomeVideoUrlAllowed( string $url ): bool {
    global $wgTrigHomeVideoAllowedHosts, $wgTrigHomeVideoHlsUrl, $wgTrigHomeVideoPosterUrl, $wgServer;

    $parts = parse_url( $url );
    if ( !is_array( $parts ) || strtolower( $parts['scheme'] ?? '' ) !== 'https'
        || !isset( $parts['host'] ) || isset( $parts['user'] ) || isset( $parts['pass'] )
        || preg_match( '/[\\\\\s]/', $url ) ) {
        return false;
    }

    $allowed = $wgTrigHomeVideoAllowedHosts;
    foreach ( [ $wgTrigHomeVideoHlsUrl, $wgTrigHomeVideoPosterUrl, $wgServer ] as $configured ) {
        $host = parse_url( $configured, PHP_URL_HOST );
        if ( is_string( $host ) && $host !== '' ) {
            $allowed[] = strtolower( $host );
        }
    }

    return in_array( strtolower( $parts['host'] ), $allowed, true );
}
