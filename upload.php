<?php
ini_set('max_execution_time', 300);
header('Content-Type: application/json; charset=utf-8');

// FastAPI try-on endpoint on the PC (exposed through ngrok)
const BACKEND_URL = "https://lustiness-patriarch-figure.ngrok-free.dev/tryon";
const BACKEND_HOST = "lustiness-patriarch-figure.ngrok-free.dev";
// Hosts the fast (third-party) try-on API returns result images from.
// An entry starting with "." also allows its subdomains (fal.ai uses v3.fal.media etc.).
const FAST_RESULT_HOSTS = ["cdn.fashn.ai", "fal.media", ".fal.media"];
const MAX_RESULT_BYTES = 20 * 1024 * 1024;
// FashionVistar catalog API. Keep in sync with js/config.js.
const API_BASE = "https://fashionvistar-api.onrender.com";
// Customers must sign in before a try-on (keep in sync with js/config.js)
const REQUIRE_SIGNIN = true;

function respond($data) {
    echo json_encode($data);
}

function fail($code, $extra = []) {
    respond(["success" => false, "error" => $code] + $extra);
    exit;
}

// Call the catalog API. Returns [httpCode, decodedBody].
function api($method, $path, $token = null, $fields = null, $json = false, $timeout = 75) {
    $headers = ['Accept: application/json'];
    if ($token) $headers[] = 'Authorization: Bearer ' . $token;
    $ch = curl_init();
    $opts = [
        CURLOPT_URL            => API_BASE . $path,
        CURLOPT_RETURNTRANSFER => true,
        // The free Render plan sleeps when idle and needs up to ~1 min to wake up
        CURLOPT_TIMEOUT        => $timeout,
        CURLOPT_PROTOCOLS      => CURLPROTO_HTTPS | CURLPROTO_HTTP,
    ];
    if ($method === 'POST') {
        $opts[CURLOPT_POST] = true;
        if ($json) {
            $headers[] = 'Content-Type: application/json';
            $opts[CURLOPT_POSTFIELDS] = json_encode($fields);
        } else {
            $opts[CURLOPT_POSTFIELDS] = $fields ?? [];
        }
    }
    $opts[CURLOPT_HTTPHEADER] = $headers;
    curl_setopt_array($ch, $opts);
    $body = curl_exec($ch);
    $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    return [$code, $body === false ? null : json_decode($body, true)];
}

function apiGet($path, $token = null) {
    return api('GET', $path, $token);
}

// Download a result image (only from the given hosts) and save it in results/.
// Returns the public path, or an error code string prefixed with "!".
function saveResult($imageUrl, array $allowedHosts, array $headers = []) {
    $parts = parse_url((string)$imageUrl);
    $host = strtolower($parts['host'] ?? '');
    $hostOk = false;
    foreach ($allowedHosts as $allowed) {
        if ($host === $allowed || ($allowed[0] === '.' && substr($host, -strlen($allowed)) === $allowed)) $hostOk = true;
    }
    if (!$parts || ($parts['scheme'] ?? '') !== 'https' || !$hostOk) {
        return "!UNTRUSTED_IMAGE_URL";
    }
    $ch = curl_init();
    curl_setopt_array($ch, [
        CURLOPT_URL            => $imageUrl,
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_FOLLOWLOCATION => false,
        CURLOPT_TIMEOUT        => 60,
        CURLOPT_HTTPHEADER     => $headers,
        CURLOPT_PROTOCOLS      => CURLPROTO_HTTPS,
    ]);
    $imageData = curl_exec($ch);
    $dlCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);

    if ($imageData === false || $dlCode !== 200 || $imageData === '') return "!IMAGE_DOWNLOAD_FAILED";
    if (strlen($imageData) > MAX_RESULT_BYTES) return "!IMAGE_TOO_LARGE";

    $info = @getimagesizefromstring($imageData);
    $extByType = [IMAGETYPE_JPEG => 'jpg', IMAGETYPE_PNG => 'png', IMAGETYPE_WEBP => 'webp'];
    if (!$info || !isset($extByType[$info[2]])) return "!NOT_AN_IMAGE";

    $resultDir = __DIR__ . "/results/";
    if (!is_dir($resultDir)) mkdir($resultDir, 0755, true);
    $resultName = date('Ymd_His') . "_" . bin2hex(random_bytes(8)) . "." . $extByType[$info[2]];
    if (file_put_contents($resultDir . $resultName, $imageData) === false) return "!SAVE_FAILED";
    return "results/" . $resultName;
}

// Send the answer to the browser now, then keep running (for logging).
function finishResponse() {
    if (function_exists('fastcgi_finish_request')) fastcgi_finish_request();
}

$gender = (isset($_POST['gender']) && $_POST['gender'] === 'female') ? 'female' : 'male';

// ── Who is trying on ──────────────────────────────────────────────
$token = (string)($_POST['access_token'] ?? '');
if ($token !== '' && !preg_match('/^[A-Za-z0-9._-]{20,2048}$/', $token)) $token = '';
$quota = null;
if ($token !== '') {
    [$code, $quota] = apiGet("/tryon/quota", $token);
    if ($code === 401) fail("SIGNIN_REQUIRED");
    if ($code !== 200 || !is_array($quota)) $quota = null;  // API asleep/down: carry on with the PC
} elseif (REQUIRE_SIGNIN) {
    fail("SIGNIN_REQUIRED");
}

// ── Person image: uploaded photo or a default model ──────────────
$uploadedTmp = null;
$personFile = null;
$personUrl = null;
$modelId = null;
if (isset($_FILES['image']) && $_FILES['image']['error'] === UPLOAD_ERR_OK) {
    $info = @getimagesize($_FILES['image']['tmp_name']);
    $allowed = [IMAGETYPE_JPEG => 'jpg', IMAGETYPE_PNG => 'png', IMAGETYPE_WEBP => 'webp'];
    if (!$info || !isset($allowed[$info[2]])) {
        fail("INVALID_IMAGE");
    }
    $uploadDir = __DIR__ . "/uploads/";
    if (!is_dir($uploadDir)) mkdir($uploadDir, 0755, true);

    // Random name so uploads never overwrite each other or run as scripts
    $target = $uploadDir . bin2hex(random_bytes(16)) . "." . $allowed[$info[2]];
    if (!move_uploaded_file($_FILES['image']['tmp_name'], $target)) {
        fail("UPLOAD_FAILED");
    }
    $uploadedTmp = $target;
    register_shutdown_function(function () use ($target) { @unlink($target); });
    $personFile = new CURLFile($target, $info['mime'], basename($target));
} elseif (isset($_POST['model_id']) && ctype_digit((string)$_POST['model_id'])) {
    // Default model photo, looked up in the catalog API (never a client-supplied URL)
    $modelId = (string)$_POST['model_id'];
    [$code, $model] = apiGet("/tryon-models/" . $modelId);
    if ($code === 404) fail("MODEL_NOT_FOUND");
    if ($code !== 200 || empty($model['image_url'])) fail("CATALOG_UNAVAILABLE");
    // The PC downloads the model photo itself, so only the link is sent
    $personUrl = $model['image_url'];
} else {
    fail("NO_IMAGE");
}

// ── Cloth: product photo from the catalog API ─────────────────────
$productId = (string)($_POST['product_id'] ?? "");
if (!preg_match('/^[A-Za-z0-9_-]{1,64}$/', $productId)) fail("NO_PRODUCT");

[$code, $product] = apiGet("/products/" . rawurlencode($productId));
if ($code === 404) fail("PRODUCT_NOT_FOUND");
if ($code !== 200 || !is_array($product)) fail("CATALOG_UNAVAILABLE");

$clothUrl = $product['image_url'] ?? null;
if (!is_string($clothUrl) || stripos($clothUrl, 'https://') !== 0) fail("CLOTH_IMAGE_FAILED");

// ── 1. Fast try-on (third-party API), while today's allowance lasts ──
$fastRemaining = is_array($quota) ? (int)($quota['fast_remaining'] ?? 0) : null;
$fastEnabled = is_array($quota) && !empty($quota['fast_enabled']);
if ($token !== '' && $fastEnabled && $fastRemaining > 0) {
    $fields = ['product_id' => $productId];
    if ($personFile) $fields['person'] = $personFile; else $fields['model_id'] = $modelId;
    [$code, $fast] = api('POST', '/tryon/fast', $token, $fields, false, 150);
    if (is_array($fast) && isset($fast['fast_remaining'])) $fastRemaining = (int)$fast['fast_remaining'];
    if ($code === 200 && !empty($fast['image_url'])) {
        $saved = saveResult($fast['image_url'], FAST_RESULT_HOSTS);
        if ($saved[0] !== '!') {
            respond(["success" => true, "image_url" => $saved, "provider" => "fast",
                     "fast_remaining" => $fastRemaining]);
            exit;
        }
        error_log("Fast try-on result could not be saved: " . $saved);
    } else {
        error_log("Fast try-on unavailable: HTTP $code " . json_encode($fast));
    }
    // Anything else: fall through to the PC
}

// ── 2. PC backend (ComfyUI) ──────────────────────────────────────
$ch = curl_init();
curl_setopt_array($ch, [
    CURLOPT_URL            => BACKEND_URL,
    CURLOPT_POST           => true,
    CURLOPT_POSTFIELDS     => array_filter([
        'person'     => $personFile,
        'person_url' => $personUrl,
        'cloth_url'  => $clothUrl,
        'product_id' => $productId,
        'gender'     => $gender,
    ], fn($v) => $v !== null),
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_TIMEOUT        => 300,
    CURLOPT_HTTPHEADER     => ['ngrok-skip-browser-warning: true'],
]);
$response = curl_exec($ch);
$httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
$curlError = curl_error($ch);
curl_close($ch);

function logLocal($token, $productId, $status, $detail = null) {
    if ($token === '') return;
    finishResponse();
    api('POST', '/tryon/log', $token,
        ['product_id' => $productId, 'provider' => 'local', 'status' => $status, 'detail' => $detail], true, 20);
}

if ($response === false || $httpCode !== 200) {
    // Log the real reason (visible in Hostinger's error log) and tell the page which case it is.
    error_log("Try-on backend failed: HTTP $httpCode, curl: $curlError, body: " . substr((string)$response, 0, 300));
    $offline = $response === false || $httpCode === 0
        || strpos((string)$response, 'ERR_NGROK') !== false   // ngrok: tunnel or PC app down
        || in_array($httpCode, [502, 503, 504], true);
    if ($offline) {
        // PC is down and today's fast try-ons are used up: offer Pro
        $code = ($fastEnabled && $fastRemaining === 0) ? "PRO_REQUIRED" : "BACKEND_OFFLINE";
        respond(["success" => false, "error" => $code, "fast_remaining" => $fastRemaining]);
        logLocal($token, $productId, "failed", "offline");
        exit;
    }
    // 422 = the PC is still running the old backend, which only understands the old "shirt" field
    $result = json_decode((string)$response, true);
    $code = $httpCode === 422 ? "BACKEND_OUTDATED"
        : ((is_array($result) && isset($result['error']) && is_string($result['error'])) ? $result['error'] : "BACKEND_FAILED");
    respond(["success" => false, "error" => $code]);
    logLocal($token, $productId, "failed", $code);
    exit;
}

$result = json_decode($response, true);
$imageUrl = is_array($result) ? ($result['image_url'] ?? null) : null;
if (!$imageUrl) {
    fail(is_array($result) && isset($result['error']) ? (string)$result['error'] : "INVALID_RESPONSE");
}

// Without the header ngrok returns an HTML warning page instead of the image
$saved = saveResult($imageUrl, [BACKEND_HOST], ['ngrok-skip-browser-warning: true']);
if ($saved[0] === '!') {
    respond(["success" => false, "error" => substr($saved, 1)]);
    logLocal($token, $productId, "failed", substr($saved, 1));
    exit;
}

respond(["success" => true, "image_url" => $saved, "provider" => "local", "fast_remaining" => $fastRemaining]);
logLocal($token, $productId, "success");
