"""
Customer-facing wording for bills, airtime and data.

`public_errors.public_message` is a blocklist: it removes text that LOOKS technical and lets everything else through,
which is how "Biller product not supported" and "not found in the supplier's history" reached customers. This module is an
allowlist. Whatever a supplier or an exception says, the customer only ever sees one of the sentences below. The raw text is
for logs and operators and never leaves the server.
"""
from __future__ import annotations

import re

# Customer-facing sentences (the only text a failed or held payment can show).
CHECK_NUMBER = "Please check the number and try again."
SERVICE_UNAVAILABLE = "This service isn't available right now. Please try again shortly or choose another plan."
DUPLICATE = "This looks like a repeat of a recent purchase. Please check your history before trying again."
NOT_CONFIRMED = "We couldn't confirm this purchase with the network. Your money has been returned to your wallet."
NOT_SENT = "This purchase didn't go through. Your money has been returned to your wallet."
DEFAULT_FAILED = "We couldn't complete this purchase. Any money taken has been returned to your wallet."
PENDING_CHECKING = ("We're confirming this with the network. You'll get a notification as soon as it's done. "
                    "If it can't be completed, your money goes back to your wallet within 24 hours.")
SUPPLIER_INCIDENT = ("Our data supplier is having a technical problem, so we're confirming this purchase with them. You'll get a notification "
                     "when it's settled. If it wasn't delivered, your money goes back to your wallet automatically, within 72 hours at the latest.")
REFUND_ON_HOLD = "We couldn't return your money automatically. Our team has been told and will sort it out. Please contact support."

_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"invalid (phone|number|mobile|meter|account|smart ?card|customer|decoder|iuc)|not a valid|wrong (number|network)|"
                r"incorrect (number|phone|meter)|does not (match|belong)|meter .*not found|customer .*not found|account .*not found", re.I), CHECK_NUMBER),
    (re.compile(r"duplicate|already (processed|exists|used)|same (transaction|reference)", re.I), DUPLICATE),
    (re.compile(r"not found in (the )?supplier|not confirmed|could not be confirmed", re.I), NOT_CONFIRMED),
    (re.compile(r"never sent|not sent|was not started", re.I), NOT_SENT),
]


def failure_text(raw) -> str:
    """The sentence a customer sees when a payment failed. Never returns supplier text."""
    text = raw if isinstance(raw, str) else ""
    for pattern, message in _RULES:
        if pattern.search(text):
            return message
    # Catalogue / supplier / float / maintenance / unsupported product and anything unrecognised.
    if text and re.search(r"not supported|unsupported|product|biller|unavailable|maintenance|disabled|suspended|insufficient|"
                          r"balance|float|inactive|temporar|service", text, re.I):
        return SERVICE_UNAVAILABLE
    return DEFAULT_FAILED


def is_catalogue_error(raw) -> bool:
    """True when the supplier says the PRODUCT is wrong or retired. That is a catalogue problem, not an outage: it must not
    count towards switching the whole supplier off."""
    return bool(re.search(r"not supported|unsupported|invalid product|product (code )?(not found|invalid|does not exist)|unknown product|no such product",
                          raw if isinstance(raw, str) else "", re.I))
