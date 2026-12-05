<?php
ini_set('max_execution_time', 300);
header('Content-Type: application/json');

// FastAPI try-on endpoint (exposed through ngrok)
const BACKEND_URL = "https://lustiness-patriarch-figure.ngrok-free.dev/tryon";
// Result images may only be downloaded from this host
const BACKEND_HOST = "lustiness-patriarch-figure.ngrok-free.dev";
const MAX_RESULT_BYTES = 20 * 1024 * 1024;

function fail($code, $httpStatus = 200) {
    http_response_code($httpStatus);
    echo json_encode(["success" => false, "error" => $code]);
    exit;
}

// Accept only plain file names like "shirt1.jpg" (no paths)
function safeName($name) {
    $name = basename((string)$name);
    return preg_match('/^[A-Za-z0-9._-]+\.(jpe?g|png|webp)$/i', $name) ? $name : null;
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
} elseif (!empty($_POST['default_image'])) {
    $defaultImage = safeName($_POST['default_image']);
    $defaultPath = $defaultImage ? __DIR__ . "/assets/person/" . $defaultImage : null;
    if (!$defaultPath || !is_file($defaultPath)) {
        fail("DEFAULT_IMAGE_NOT_FOUND");
    }
    $personFile = new CURLFile($defaultPath);
} else {
    fail("NO_IMAGE");
}

// ── Cloth ─────────────────────────────────────────────────────────
$shirt = safeName($_POST['shirt'] ?? "");
if (!$shirt) fail("NO_SHIRT");
$clothFolder = $gender === 'female' ? 'women' : 'man';
if (!is_file(__DIR__ . "/assets/$clothFolder/$shirt")) fail("CLOTH_NOT_FOUND");

// ── Call the backend ──────────────────────────────────────────────
$ch = curl_init();
curl_setopt_array($ch, [
    CURLOPT_URL            => BACKEND_URL,
    CURLOPT_POST           => true,
    CURLOPT_POSTFIELDS     => ['person' => $personFile, 'shirt' => $shirt, 'gender' => $gender],
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_TIMEOUT        => 300,
    CURLOPT_HTTPHEADER     => ['ngrok-skip-browser-warning: true'],
]);
$response = curl_exec($ch);
$httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
curl_close($ch);

if ($uploadedTmp) @unlink($uploadedTmp);

if ($response === false || $httpCode !== 200) {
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
