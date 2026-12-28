"""
Minimal bKash Tokenized Checkout (sandbox) client.

Used ONLY when BKASH_APP_KEY / BKASH_APP_SECRET / BKASH_USERNAME / BKASH_PASSWORD are set
in the environment. Without them NEH uses the clearly-labelled simulated payment page.
"""
import json
import urllib.request

from django.conf import settings


class BkashError(Exception):
    pass


def _post(path, body, headers):
    url = f"{settings.BKASH_SANDBOX_BASE_URL}/{path}"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode())
    except Exception as exc:  # network / HTTP errors
        raise BkashError(f"bKash request failed: {exc}") from exc


def grant_token():
    data = _post("token/grant",
                 {"app_key": settings.BKASH_APP_KEY, "app_secret": settings.BKASH_APP_SECRET},
                 {"username": settings.BKASH_USERNAME, "password": settings.BKASH_PASSWORD})
    if "id_token" not in data:
        raise BkashError(data.get("statusMessage") or data.get("msg") or "Could not get bKash token")
    return data["id_token"]


def create_payment(amount, invoice, payer_reference, callback_url):
    token = grant_token()
    data = _post("create", {
        "mode": "0011", "payerReference": payer_reference, "callbackURL": callback_url,
        "amount": f"{amount:.2f}", "currency": "BDT", "intent": "sale", "merchantInvoiceNumber": invoice,
    }, {"Authorization": token, "X-App-Key": settings.BKASH_APP_KEY})
    if not data.get("bkashURL"):
        raise BkashError(data.get("statusMessage") or "Could not create bKash payment")
    return token, data["paymentID"], data["bkashURL"]


def execute_payment(token, payment_id):
    data = _post("execute", {"paymentID": payment_id}, {"Authorization": token, "X-App-Key": settings.BKASH_APP_KEY})
    if data.get("transactionStatus") != "Completed":
        raise BkashError(data.get("statusMessage") or "Payment was not completed")
    return data["trxID"], data.get("customerMsisdn", "")
