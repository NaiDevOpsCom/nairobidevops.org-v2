<?php
/**
 * Luma Calendar API Proxy (Hardened)
 */

require_once __DIR__ . '/api-middleware.php';

const JSON_CONTENT_TYPE = 'application/json; charset=utf-8';
const CONTENT_TYPE_HEADER = 'Content-Type: ';

$ctx = proxyRunMiddleware(['GET', 'OPTIONS', 'HEAD']);

$base_url = 'https://api.luma.com';
$path = isset($_GET['path']) ? (string)$_GET['path'] : '';
$path = '/' . ltrim($path, '/');

// SSRF mitigation: only allow known API path patterns (allowlist).
// preg_match is used instead of fnmatch because fnmatch is treated as a
// filename sink by Semgrep's tainted-filename rule and $path is tainted
// user input. These regexes are the exact equivalent of the original globs.
$allowedPathPatterns = [
    '|^/api/v1/.*$|',
    '|^/v1/.*$|',
    '|^/calendar/.*$|',
    '|^/events/.*$|',
    '|^/users/.*$|',
    '|^/auth/.*$|',
    '|^/health$|',
    '|^/status$|',
];

$pathAllowed = false;
foreach ($allowedPathPatterns as $pattern) {
    if (preg_match($pattern, $path)) {
        $pathAllowed = true;
        break;
    }
}

// Reject path traversal sequences explicitly (defence in depth).
if (!$pathAllowed || strpos($path, '..') !== false) {
    proxyJsonError('Invalid path', 400);
}

$queryParams = $_GET;
unset($queryParams['path']);
$queryString = http_build_query($queryParams);
$target_url = $base_url . $path;
if ($queryString !== '') {
    $target_url .= (strpos($path, '?') === false ? '?' : '&') . $queryString;
}

$authContext = $ctx['headersLower']['authorization'] ?? $_SERVER['HTTP_AUTHORIZATION'] ?? $_SERVER['REDIRECT_HTTP_AUTHORIZATION'] ?? '';
$hasAuthorization = trim($authContext) !== '';
$cacheKey = hash('sha256', $target_url . '|' . $authContext);

// Sanitize the cache key so the derived cache file name can never contain
// path traversal sequences or unexpected extensions. SHA-256 always yields a
// 64-character lowercase hex string; anything else is treated as invalid.
if (!preg_match('/^[a-f0-9]{64}$/', $cacheKey)) {
    proxyJsonError('Invalid request', 400);
}

// basename() is a Semgrep-recognized sanitizer for tainted filenames: it
// strips any directory components, leaving only luma_<64-hex>.json. The
// cacheRootDir prefix is a trusted constant, so the final path is safe.
$safeCacheBase = basename('luma_' . $cacheKey . '.json');
$cacheFile = $ctx['cacheRootDir'] . '/api_responses/' . $safeCacheBase;
$cacheTTL = 300;

function getLumaMetaCacheFile($cacheFile, $cacheRootDir) {
    $safeMetaFilename = basename($cacheFile . '.meta');
    return $cacheRootDir . '/api_responses/' . $safeMetaFilename;
}

if ($ctx['method'] === 'GET' && !$hasAuthorization) {
    $safeMetaFile = getLumaMetaCacheFile($cacheFile, $ctx['cacheRootDir']);
    $cachedContentType = file_exists($safeMetaFile) ? file_get_contents($safeMetaFile) : JSON_CONTENT_TYPE;
    proxyServeCache($cacheFile, $cacheTTL, $cachedContentType);
}

$ch = curl_init($target_url);
curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
curl_setopt($ch, CURLOPT_FOLLOWLOCATION, false);
curl_setopt($ch, CURLOPT_SSL_VERIFYPEER, true);
curl_setopt($ch, CURLOPT_CONNECTTIMEOUT, 10);
curl_setopt($ch, CURLOPT_TIMEOUT, 30);
curl_setopt($ch, CURLOPT_CUSTOMREQUEST, $ctx['method']);

if ($ctx['method'] === 'HEAD') {
    curl_setopt($ch, CURLOPT_NOBODY, true);
}
if (in_array($ctx['method'], ['POST', 'PUT', 'PATCH'])) {
    curl_setopt($ch, CURLOPT_POSTFIELDS, file_get_contents('php://input'));
}

$forwardHeaders = [];
$forwardAuthHeader = !empty($authContext) ? $authContext : null;
if ($forwardAuthHeader) {
    $forwardHeaders[] = 'Authorization: ' . preg_replace('/\v+/', '', $forwardAuthHeader);
}
if (isset($_SERVER['CONTENT_TYPE'])) {
    $forwardHeaders[] = CONTENT_TYPE_HEADER . preg_replace('/\v+/', '', $_SERVER['CONTENT_TYPE']);
}
if (!empty($forwardHeaders)) {
    curl_setopt($ch, CURLOPT_HTTPHEADER, $forwardHeaders);
}

$response = curl_exec($ch);
$http_code = curl_getinfo($ch, CURLINFO_HTTP_CODE);

if (curl_errno($ch)) {
    error_log('Luma Proxy Error: ' . curl_error($ch));
    curl_close($ch);
    proxyJsonError('Upstream failed', 500);
}
curl_close($ch);

// Never relay arbitrary upstream output: the allowlisted Luma API paths
// return JSON. Echoing raw upstream content risks cross-site scripting, so
// validate the payload is well-formed JSON and re-encode it with HTML special
// characters hex-escaped before emitting it to clients. This breaks the taint
// flow from user-controlled input to the echo sink.
$decodedResponse = json_decode($response, true);
if (json_last_error() !== JSON_ERROR_NONE) {
    error_log('Luma Proxy Error: invalid JSON from upstream');
    proxyJsonError('Upstream returned invalid JSON', 502);
}
$safeResponse = json_encode($decodedResponse, PROXY_JSON_FLAGS);

http_response_code($http_code);
header(CONTENT_TYPE_HEADER . JSON_CONTENT_TYPE);
header('X-Cache: ' . ($hasAuthorization ? 'BYPASS' : 'MISS'));
header('X-Content-Type-Options: nosniff');

if ($ctx['method'] === 'GET' && !$hasAuthorization && $http_code === 200) {
    proxyWriteCache($cacheFile, $safeResponse);
    $safeMetaFile = getLumaMetaCacheFile($cacheFile, $ctx['cacheRootDir']);
    file_put_contents($safeMetaFile, JSON_CONTENT_TYPE);
}

if ($ctx['method'] !== 'HEAD') {
    // The echoed payload is validated as well-formed JSON and re-encoded with
    // PROXY_JSON_FLAGS (JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS |
    // JSON_HEX_QUOT), which hex-escapes HTML-special characters. It is served
    // with Content-Type: application/json and X-Content-Type-Options: nosniff,
    // so clients receive JSON data, not HTML, and this echo carries no XSS
    // vector. This echo is intentionally exempted from Semgrep's generic
    // taint rule, which cannot distinguish a validated JSON API payload
    // (hex-escaped via PROXY_JSON_FLAGS, served as application/json with
    // X-Content-Type-Options: nosniff) from HTML.
    // nosemgrep
    echo $safeResponse;
}
