/* ============================================================
   Blissful Abodes - Frontend Interactivity & Validation
   ============================================================ */

document.addEventListener("DOMContentLoaded", () => {
    initScrollAnimations();
    initAutoDismissAlerts();
    initDateInputs();
    initBookingPriceCalculator();
    initPasswordToggles();
    initRegisterValidation();
    initTableSearchFilters();
    initDoubleSubmitProtection();
});

/**
 * Reveal cards smoothly as they enter the viewport.
 */
function initScrollAnimations() {
    const items = document.querySelectorAll(".fade-up");
    if (!items.length) return;

    if (!("IntersectionObserver" in window)) {
        items.forEach((el) => el.classList.add("visible"));
        return;
    }

    const observer = new IntersectionObserver(
        (entries) => {
            entries.forEach((entry) => {
                if (entry.isIntersecting) {
                    entry.target.classList.add("visible");
                    observer.unobserve(entry.target);
                }
            });
        },
        { threshold: 0.08 }
    );

    items.forEach((el) => observer.observe(el));
}

/**
 * Auto-dismiss non-error flash alerts after 5 seconds.
 */
function initAutoDismissAlerts() {
    const alerts = document.querySelectorAll(".alert[data-autoclose='true']");
    alerts.forEach((alertEl) => {
        setTimeout(() => {
            if (window.bootstrap && bootstrap.Alert) {
                const instance = bootstrap.Alert.getOrCreateInstance(alertEl);
                instance.close();
            }
        }, 5000);
    });
}

/**
 * Enforce valid check-in and check-out dates (today or later, check-out > check-in).
 */
function initDateInputs() {
    const today = new Date().toISOString().split("T")[0];
    const checkInInputs = document.querySelectorAll("input[name='check_in']");

    checkInInputs.forEach((checkInEl) => {
        checkInEl.setAttribute("min", today);
        const form = checkInEl.closest("form");
        if (!form) return;

        const checkOutEl = form.querySelector("input[name='check_out']");
        if (!checkOutEl) return;

        const syncCheckOutMin = () => {
            if (!checkInEl.value) {
                checkOutEl.setAttribute("min", today);
                return;
            }
            const nextDay = new Date(checkInEl.value);
            nextDay.setDate(nextDay.getDate() + 1);
            const minOut = nextDay.toISOString().split("T")[0];
            checkOutEl.setAttribute("min", minOut);

            if (checkOutEl.value && checkOutEl.value <= checkInEl.value) {
                checkOutEl.value = minOut;
            }
        };

        syncCheckOutMin();
        checkInEl.addEventListener("change", () => {
            syncCheckOutMin();
            checkOutEl.dispatchEvent(new Event("change"));
        });
    });
}

/**
 * Real-time booking cost & 12% luxury tax breakdown on room detail page.
 */
function initBookingPriceCalculator() {
    const calcBox = document.getElementById("booking-price-summary");
    if (!calcBox) return;

    const nightlyRate = parseFloat(calcBox.dataset.price || "0");
    const taxRate = parseFloat(calcBox.dataset.taxRate || "0.12");
    const currency = calcBox.dataset.currency || "₹";

    const checkInEl = document.getElementById("booking_check_in");
    const checkOutEl = document.getElementById("booking_check_out");
    const nightsEl = document.getElementById("calc-nights");
    const subtotalEl = document.getElementById("calc-subtotal");
    const taxEl = document.getElementById("calc-tax");
    const totalEl = document.getElementById("calc-total");
    const submitBtn = document.getElementById("confirm-booking-btn");

    const updateSummary = () => {
        if (!checkInEl || !checkOutEl || !checkInEl.value || !checkOutEl.value) {
            nightsEl.textContent = "0 nights";
            subtotalEl.textContent = `${currency}0.00`;
            taxEl.textContent = `${currency}0.00`;
            totalEl.textContent = `${currency}0.00`;
            return;
        }

        const start = new Date(checkInEl.value);
        const end = new Date(checkOutEl.value);
        const diffDays = Math.round((end - start) / (1000 * 60 * 60 * 24));

        if (diffDays <= 0 || Number.isNaN(diffDays)) {
            nightsEl.textContent = "Invalid dates";
            subtotalEl.textContent = `${currency}0.00`;
            taxEl.textContent = `${currency}0.00`;
            totalEl.textContent = `${currency}0.00`;
            if (submitBtn) submitBtn.disabled = true;
            return;
        }

        if (submitBtn) submitBtn.disabled = false;
        const subtotal = diffDays * nightlyRate;
        const tax = subtotal * taxRate;
        const total = subtotal + tax;

        nightsEl.textContent = `${diffDays} night${diffDays > 1 ? "s" : ""}`;
        subtotalEl.textContent = `${currency}${subtotal.toFixed(2)}`;
        taxEl.textContent = `${currency}${tax.toFixed(2)}`;
        totalEl.textContent = `${currency}${total.toFixed(2)}`;
    };

    if (checkInEl) checkInEl.addEventListener("change", updateSummary);
    if (checkOutEl) checkOutEl.addEventListener("change", updateSummary);
    updateSummary();
}

/**
 * Show/hide password toggle buttons on login and registration forms.
 */
function initPasswordToggles() {
    document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const targetId = btn.getAttribute("data-toggle-password");
            const input = document.getElementById(targetId);
            if (!input) return;

            const isHidden = input.type === "password";
            input.type = isHidden ? "text" : "password";
            const icon = btn.querySelector("i");
            if (icon) {
                icon.className = isHidden ? "bi bi-eye-slash" : "bi bi-eye";
            }
        });
    });
}

/**
 * Client-side confirm-password validation on registration form.
 */
function initRegisterValidation() {
    const form = document.getElementById("register-form");
    if (!form) return;

    const passwordEl = document.getElementById("password");
    const confirmEl = document.getElementById("confirm_password");
    const feedbackEl = document.getElementById("password-match-feedback");

    const validateMatch = () => {
        if (!passwordEl || !confirmEl || !feedbackEl) return true;
        if (!confirmEl.value) {
            feedbackEl.textContent = "";
            return true;
        }
        if (passwordEl.value !== confirmEl.value) {
            feedbackEl.textContent = "Passwords do not match.";
            feedbackEl.className = "form-text text-danger fw-semibold";
            return false;
        }
        feedbackEl.textContent = "Passwords match.";
        feedbackEl.className = "form-text text-success fw-semibold";
        return true;
    };

    if (passwordEl) passwordEl.addEventListener("input", validateMatch);
    if (confirmEl) confirmEl.addEventListener("input", validateMatch);

    form.addEventListener("submit", (event) => {
        if (!validateMatch()) {
            event.preventDefault();
            confirmEl.focus();
        }
    });
}

/**
 * Live search filter for Staff & Admin dashboard tables.
 */
function initTableSearchFilters() {
    document.querySelectorAll("[data-table-search]").forEach((input) => {
        const tableSelector = input.getAttribute("data-table-search");
        const table = document.querySelector(tableSelector);
        if (!table) return;

        input.addEventListener("input", () => {
            const query = input.value.trim().toLowerCase();
            const rows = table.querySelectorAll("tbody tr");
            rows.forEach((row) => {
                const text = row.textContent.toLowerCase();
                row.style.display = text.includes(query) ? "" : "none";
            });
        });
    });
}

/**
 * Prevent accidental double-clicks on reservation submission forms.
 */
function initDoubleSubmitProtection() {
    document.querySelectorAll("form[data-prevent-double-submit='true']").forEach((form) => {
        form.addEventListener("submit", () => {
            const btn = form.querySelector("button[type='submit']");
            if (!btn || btn.disabled) return;
            btn.disabled = true;
            btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>Confirming...';
        });
    });
}
