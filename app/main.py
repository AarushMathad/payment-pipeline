from fastapi import FastAPI

from app.ledger.routes import router as ledger_router
from app.ops.routes import router as ops_router
from app.payments.routes import router as payments_router
from app.webhooks.routes import router as webhooks_router

app = FastAPI(title="Payment Pipeline", version="0.1.0")
app.include_router(ledger_router)
app.include_router(payments_router)
app.include_router(webhooks_router)
app.include_router(ops_router)


@app.get("/health")
def health():
    return {"status": "ok"}
