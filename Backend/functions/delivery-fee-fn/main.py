import logging
from decimal import Decimal
from fastapi import FastAPI, Header, Response
from pydantic import BaseModel, Field

from sdyt_common.correlation import (
    JsonLogFormatter,
    SeqLogHandler,
    set_correlation_id,
)

# Seq + JSON konsol loglamasını bağla
logger = logging.getLogger("sdyt.delivery_fee_fn")
logger.setLevel(logging.INFO)
logger.propagate = False

if not logger.handlers:
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(JsonLogFormatter("delivery-fee-fn"))
    seq_handler = SeqLogHandler("delivery-fee-fn")
    logger.addHandler(console_handler)
    logger.addHandler(seq_handler)

app = FastAPI(
    title="Delivery Fee Serverless Function",
    version="1.0.0",
    description="Mesafe ve sepet tutarına göre teslimat ücreti hesaplayan durumsuz (stateless) fonksiyon",
)

BASE_FEE = Decimal("15.00")
PER_KM_RATE = Decimal("4.00")
FREE_DELIVERY_THRESHOLD = Decimal("500.00")


class FeeRequest(BaseModel):
    distance_km: float = Field(default=3.0, gt=0, le=50)
    subtotal: Decimal = Field(ge=0)


class FeeResponse(BaseModel):
    delivery_fee: str
    rule_applied: str
    distance_km: float


@app.get("/health")
def health():
    return {"status": "ok", "service": "delivery-fee-fn"}


@app.post("/calculate", response_model=FeeResponse)
def calculate_delivery_fee(
    payload: FeeRequest,
    response: Response,
    x_correlation_id: str | None = Header(default=None),
):
    cid = set_correlation_id(x_correlation_id)
    response.headers["X-Correlation-ID"] = cid

    if payload.subtotal >= FREE_DELIVERY_THRESHOLD:
        fee = Decimal("0.00")
        rule = "500 TL üzeri ücretsiz teslimat"
    else:
        distance_cost = (Decimal(str(payload.distance_km)) * PER_KM_RATE).quantize(
            Decimal("0.01")
        )
        fee = (BASE_FEE + distance_cost).quantize(Decimal("0.01"))
        rule = f"Taban ({BASE_FEE} TL) + {payload.distance_km} km x {PER_KM_RATE} TL"

    logger.info(
        "Teslimat ücreti hesaplandı: %s TL (%s | subtotal=%s)",
        fee,
        rule,
        payload.subtotal,
    )
    return FeeResponse(
        delivery_fee=f"{fee:.2f}",
        rule_applied=rule,
        distance_km=payload.distance_km,
    )