<?php
/**
 * Usage: php set_config.php name value [name value ...]
 *
 * Changes board settings the way the ACP does, so phpBB's cache follows.
 */
require __DIR__ . '/cli_bootstrap.php';

$pairs = array_slice($argv, 1);
if (!$pairs || count($pairs) % 2) {
    fwrite(STDERR, "usage: php set_config.php name value [name value ...]\n");
    exit(2);
}

for ($i = 0; $i < count($pairs); $i += 2) {
    $config->set($pairs[$i], $pairs[$i + 1]);
}

echo "ok\n";
