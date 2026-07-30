import os
import httpx

def notify_processor(payment_id: int, amount_cents: int) -> None:
    url = os.getenv("PROCESSOR_URL", "http://127.0.0.1:8001/charge")
    response = httpx.post(
        url,
        json={"payment_id": payment_id, "amount_cents": amount_cents},
        timeout=5.0,
    )
    response.raise_for_status()
