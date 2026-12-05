<?php
ini_set('max_execution_time', 300);
header('Content-Type: application/json');

// FastAPI try-on endpoint (exposed through ngrok)
const BACKEND_URL = "https://lustiness-patriarch-figure.ngrok-free.dev/tryon";
// Result images may only be downloaded from this host
const BACKEND_HOST = "lustiness-patriarch-figure.ngrok-free.dev";
const MAX_RESULT_BYTES = 20 * 1024 * 1024;
// FashionVistar catalog API (debuusingh/fvst_apis). Keep in sync with js/config.js.
const API_BASE = "https://fashionvistar-api.onrender.com";
const MAX_INPUT_BYTES = 15 * 1024 * 1024;

$tempFiles = [];
register_shutdown_function(function () use (&$tempFiles) {
    foreach ($tempFiles as $f) @unlink($f);
});

function fail($code, $httpStatus = 200) {
    http_response_code($httpStatus);
    echo json_encode(["success" => false, "error" => $code]);
    exit;
}

// GET a JSON document from the catalog API. Returns [httpCode, decodedBody].
function apiGet($path) {
    $ch = curl_init();
    curl_setopt_array($ch, [
        CURLOPT_URL            => API_BASE . $path,
        CURLOPT_RETURNTRANSFER => true,
        // The free Render plan sleeps when idle and needs up to ~1 min to wake up
        CURLOPT_TIMEOUT        => 75,
        CURLOPT_HTTPHEADER     => ['Accept: application/json'],
        CURLOPT_PROTOCOLS      => CURLPROTO_HTTPS | CURLPROTO_HTTP,
    ]);
    $body = curl_exec($ch);
    $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    return [$code, $body === false ? null : json_decode($body, true)];
}

// Download an image URL that came from the catalog API into a temp file.
// Returns a CURLFile ready to forward to the try-on backend, or null.
function downloadImage($url, $prefix) {
    global $tempFiles;
    $scheme = strtolower(parse_url((string)$url, PHP_URL_SCHEME) ?? '');
    if (!in_array($scheme, ['http', 'https'], true)) return null;

    $ch = curl_init();
    curl_setopt_array($ch, [
        CURLOPT_URL            => $url,
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_FOLLOWLOCATION => true,
        CURLOPT_MAXREDIRS      => 3,
        CURLOPT_TIMEOUT        => 60,
        CURLOPT_PROTOCOLS      => CURLPROTO_HTTPS | CURLPROTO_HTTP,
        CURLOPT_REDIR_PROTOCOLS => CURLPROTO_HTTPS | CURLPROTO_HTTP,
        CURLOPT_USERAGENT      => 'FashionVistar/1.0',
    ]);
    $data = curl_exec($ch);
    $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);

    if ($data === false || $code !== 200 || $data === '' || strlen($data) > MAX_INPUT_BYTES) return null;
    $info = @getimagesizefromstring($data);
    $extByType = [IMAGETYPE_JPEG => 'jpg', IMAGETYPE_PNG => 'png', IMAGETYPE_WEBP => 'webp'];
    if (!$info || !isset($extByType[$info[2]])) return null;

    $path = tempnam(sys_get_temp_dir(), $prefix);
    if ($path === false || file_put_contents($path, $data) === false) return null;
    $tempFiles[] = $path;
    return new CURLFile($path, $info['mime'], $prefix . "." . $extByType[$info[2]]);
}

$gender = (isset($_POST['gender']) && $_POST['gender'] === 'female') ? 'female' : 'male';

// ── Person image: uploaded photo or a default model ──────────────
$uploadedTmp = null;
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
    $personFile = new CURLFile($target, $info['mime'], basename($target));
} elseif (isset($_POST['model_id']) && ctype_digit((string)$_POST['model_id'])) {
    // Default model photo, looked up in the catalog API (never a client-supplied URL)
    [$code, $model] = apiGet("/tryon-models/" . $_POST['model_id']);
    if ($code === 404) fail("MODEL_NOT_FOUND");
    if ($code !== 200 || empty($model['image_url'])) fail("CATALOG_UNAVAILABLE");
    $personFile = downloadImage($model['image_url'], "person");
    if (!$personFile) fail("MODEL_NOT_FOUND");
} else {
    fail("NO_IMAGE");
}

// ── Cloth: product photo from the catalog API ─────────────────────
$productId = (string)($_POST['product_id'] ?? "");
if (!preg_match('/^[A-Za-z0-9_-]{1,64}$/', $productId)) fail("NO_PRODUCT");

[$code, $product] = apiGet("/products/" . rawurlencode($productId));
if ($code === 404) fail("PRODUCT_NOT_FOUND");
if ($code !== 200 || !is_array($product)) fail("CATALOG_UNAVAILABLE");

$clothFile = downloadImage($product['image_url'] ?? null, "cloth");
if (!$clothFile) fail("CLOTH_IMAGE_FAILED");

// ── Call the backend ──────────────────────────────────────────────
$ch = curl_init();
curl_setopt_array($ch, [
    CURLOPT_URL            => BACKEND_URL,
    CURLOPT_POST           => true,
    CURLOPT_POSTFIELDS     => [
        'person'     => $personFile,
        'cloth'      => $clothFile,
        'product_id' => $productId,
        'gender'     => $gender,
    ],
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_TIMEOUT        => 300,
    CURLOPT_HTTPHEADER     => ['ngrok-skip-browser-warning: true'],
]);
$response = curl_exec($ch);
$httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
$curlError = curl_error($ch);
curl_close($ch);

if ($uploadedTmp) @unlink($uploadedTmp);

if ($response === false || $httpCode !== 200) {
    // Log the real reason (visible in Hostinger's error log) and tell the page which case it is.
    error_log("Try-on backend failed: HTTP $httpCode, curl: $curlError, body: " . substr((string)$response, 0, 300));
    if ($response === false || $httpCode === 0) fail("BACKEND_OFFLINE");
    // ngrok answers 404/502/503/504 with ERR_NGROK_... when the tunnel or the PC app is down
    if (strpos((string)$response, 'ERR_NGROK') !== false || in_array($httpCode, [502, 503, 504], true)) {
        fail("BACKEND_OFFLINE");
    }
    // 422 = the PC is still running the old backend, which only understands the old "shirt" field
    if ($httpCode === 422) fail("BACKEND_OUTDATED");
    $result = json_decode((string)$response, true);
    if (is_array($result) && isset($result['error']) && is_string($result['error'])) fail($result['error']);
    fail("BACKEND_FAILED");
}

$result = json_decode($response, true);
$imageUrl = is_array($result) ? ($result['image_url'] ?? null) : null;
if (!$imageUrl) {
    fail(is_array($result) && isset($result['error']) ? (string)$result['error'] : "INVALID_RESPONSE");
}

// ── Only download from the expected backend host ──────────────────
$parts = parse_url($imageUrl);
if (!$parts || ($parts['scheme'] ?? '') !== 'https' || strtolower($parts['host'] ?? '') !== BACKEND_HOST) {
    fail("UNTRUSTED_IMAGE_URL");
}

// ── Download the generated image ──────────────────────────────────
$ch = curl_init();
curl_setopt_array($ch, [
    CURLOPT_URL            => $imageUrl,
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_FOLLOWLOCATION => false,
    CURLOPT_TIMEOUT        => 60,
    // Without this header ngrok returns an HTML warning page instead of the image
    CURLOPT_HTTPHEADER     => ['ngrok-skip-browser-warning: true'],
    CURLOPT_PROTOCOLS      => CURLPROTO_HTTPS,
]);
$imageData = curl_exec($ch);
$dlCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
curl_close($ch);

if ($imageData === false || $dlCode !== 200 || $imageData === '') {
    fail("IMAGE_DOWNLOAD_FAILED");
}
if (strlen($imageData) > MAX_RESULT_BYTES) {
    fail("IMAGE_TOO_LARGE");
}

// Make sure the bytes really are an image
$info = @getimagesizefromstring($imageData);
$extByType = [IMAGETYPE_JPEG => 'jpg', IMAGETYPE_PNG => 'png', IMAGETYPE_WEBP => 'webp'];
if (!$info || !isset($extByType[$info[2]])) {
    fail("NOT_AN_IMAGE");
}

// ── Save with a unique name per request ───────────────────────────
$resultDir = __DIR__ . "/results/";
if (!is_dir($resultDir)) mkdir($resultDir, 0755, true);

$resultName = date('Ymd_His') . "_" . bin2hex(random_bytes(8)) . "." . $extByType[$info[2]];
if (file_put_contents($resultDir . $resultName, $imageData) === false) {
    fail("SAVE_FAILED");
}

echo json_encode([
    "success"   => true,
    "image_url" => "results/" . $resultName,
]);
