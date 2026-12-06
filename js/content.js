// Text shown on the product page that is the same for every product.
// Edit freely: nothing else needs to change.
window.FV_CONTENT = {
    // Offers. "percent" or "flat" (rupees) work out the "Best price" line;
    // "minOrder" is the smallest price the offer applies to.
    offers: [
        { code: "FVFIRST", title: "Extra 10% off your first order", percent: 10, maxOff: 300, minOrder: 499 },
        { code: "TRYON150", title: "Flat \u20B9150 off when you try it on first", flat: 150, minOrder: 999 },
        { code: "BANK5", title: "5% instant discount on UPI and cards", percent: 5, maxOff: 200, minOrder: 0 },
    ],

    returns: {
        title: "Easy 5-day return & exchange",
        points: [
            "Return or exchange within 5 days of delivery.",
            "Free pickup from your doorstep.",
            "Refund to your original payment method within 5 to 7 working days.",
            "Items must be unused, with tags attached.",
        ],
    },

};
