// Where the FashionVistar API is running.
// Change API_BASE if the Render service gets a different URL (also in upload.php).
// For local testing use "http://127.0.0.1:8000".
window.FV_CONFIG = {
    API_BASE: "https://fashionvistar-api.onrender.com",
    // Google Sign-In: the OAuth "Web client" ID from Google Cloud Console.
    // Must be the same value as GOOGLE_CLIENT_ID on Render. Empty = no Google button.
    GOOGLE_CLIENT_ID: "",
    // Customers must sign in before a try-on (keep in sync with upload.php).
    REQUIRE_SIGNIN_FOR_TRYON: true,
};
