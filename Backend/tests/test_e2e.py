import time
import uuid
import pytest
import requests

GATEWAY = "http://localhost:8000"


def _auth_headers(token: str, cid: str | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    if cid:
        headers["X-Correlation-ID"] = cid
    return headers


def _login(email: str, password: str) -> tuple[str, dict]:
    resp = requests.post(
        f"{GATEWAY}/api/v1/auth/login/",
        json={"email": email, "password": password},
        timeout=5,
    )
    assert resp.status_code == 200, f"Login başarısız ({email}): {resp.text}"
    data = resp.json()
    return data["access"], data["user"]


def _wait_order_status(order_id: int, token: str, expected: str, timeout: float = 10.0) -> dict:
    """RabbitMQ asenkron akışının hedef duruma ulaşmasını bekler."""
    deadline = time.time() + timeout
    last_data = {}
    while time.time() < deadline:
        resp = requests.get(
            f"{GATEWAY}/api/v2/orders/{order_id}/",
            headers=_auth_headers(token),
            timeout=5,
        )
        assert resp.status_code == 200, resp.text
        last_data = resp.json()
        if last_data["status"] == expected:
            return last_data
        time.sleep(0.25)
    pytest.fail(
        f"Sipariş #{order_id} '{expected}' durumuna geçmedi. Son durum: {last_data.get('status')} | {last_data}"
    )


@pytest.fixture(scope="module")
def ctx():
    """Tüm senaryolar için 4 rolde kullanıcı, restoran ve menü hazırlar."""
    tag = uuid.uuid4().hex[:6]
    admin_token, admin_user = _login("admin@test.com", "admin123")

    # 1. Herkese açık müşteri kaydı (otomatik CUSTOMER rolü)
    cust_email = f"customer_{tag}@test.com"
    r_cust = requests.post(
        f"{GATEWAY}/api/v1/auth/register/",
        json={"email": cust_email, "password": "Password123!", "full_name": f"Müşteri {tag}"},
        timeout=5,
    )
    assert r_cust.status_code == 201, r_cust.text
    assert r_cust.json()["role"] == "CUSTOMER"
    customer_token, customer_user = _login(cust_email, "Password123!")

    # 2. Admin üzerinden RESTAURANT ve COURIER hesapları oluştur
    rest_email = f"restaurant_{tag}@test.com"
    r_rest = requests.post(
        f"{GATEWAY}/api/v1/auth/admin/users/",
        headers=_auth_headers(admin_token),
        json={
            "email": rest_email,
            "password": "Password123!",
            "full_name": f"Restoran Sahibi {tag}",
            "role": "RESTAURANT",
        },
        timeout=5,
    )
    assert r_rest.status_code == 201, r_rest.text
    restaurant_token, restaurant_user = _login(rest_email, "Password123!")

    cour_email = f"courier_{tag}@test.com"
    r_cour = requests.post(
        f"{GATEWAY}/api/v1/auth/admin/users/",
        headers=_auth_headers(admin_token),
        json={
            "email": cour_email,
            "password": "Password123!",
            "full_name": f"Kurye {tag}",
            "role": "COURIER",
        },
        timeout=5,
    )
    assert r_cour.status_code == 201, r_cour.text
    courier_token, courier_user = _login(cour_email, "Password123!")

    # 3. Restoran ve menü ürünü oluştur
    rest_resp = requests.post(
        f"{GATEWAY}/api/v1/restaurants/",
        headers=_auth_headers(restaurant_token),
        json={"name": f"Sakarya Burger {tag}", "address": "Serdivan"},
        timeout=5,
    )
    assert rest_resp.status_code == 201, rest_resp.text
    restaurant_id = rest_resp.json()["id"]

    item_resp = requests.post(
        f"{GATEWAY}/api/v1/restaurants/{restaurant_id}/menu-items/",
        headers=_auth_headers(restaurant_token),
        json={"name": "Cheeseburger", "description": "Özel soslu", "price": "200.00"},
        timeout=5,
    )
    assert item_resp.status_code == 201, item_resp.text
    menu_item_id = item_resp.json()["id"]

    return {
        "admin_token": admin_token,
        "customer_token": customer_token,
        "customer_id": customer_user["id"],
        "restaurant_token": restaurant_token,
        "courier_token": courier_token,
        "courier_user_id": courier_user["id"],
        "restaurant_id": restaurant_id,
        "menu_item_id": menu_item_id,
    }


def test_01_gateway_health_and_serverless_fn():
    r_gw = requests.get(f"{GATEWAY}/health", timeout=5)
    assert r_gw.status_code == 200
    assert r_gw.json()["status"] == "ok"

    r_fn = requests.get(f"{GATEWAY}/api/fn/delivery-fee/health", timeout=5)
    assert r_fn.status_code == 200
    assert r_fn.json()["service"] == "delivery-fee-fn"


def test_02_rbac_standard_error_and_correlation_id(ctx):
    cid = f"test-cid-{uuid.uuid4().hex[:8]}"

    # Tokensız erişim -> 401 + standart hata zarfı + aynı Correlation ID
    r_401 = requests.get(
        f"{GATEWAY}/api/v1/auth/me/",
        headers={"X-Correlation-ID": cid},
        timeout=5,
    )
    assert r_401.status_code == 401
    assert r_401.headers.get("X-Correlation-ID") == cid
    err = r_401.json()["error"]
    assert err["status"] == 401
    assert err["correlation_id"] == cid

    # CUSTOMER rolüyle ADMIN ucuna erişim -> 403 Forbidden
    r_403 = requests.post(
        f"{GATEWAY}/api/v1/auth/admin/users/",
        headers=_auth_headers(ctx["customer_token"], cid),
        json={"email": "x@test.com", "password": "Password123!", "full_name": "X", "role": "ADMIN"},
        timeout=5,
    )
    assert r_403.status_code == 403
    assert r_403.json()["error"]["status"] == 403

    # CUSTOMER rolüyle restoran ekleme -> 403 Forbidden
    r_rest_403 = requests.post(
        f"{GATEWAY}/api/v1/restaurants/",
        headers=_auth_headers(ctx["customer_token"]),
        json={"name": "Yetkisiz", "address": "Yok"},
        timeout=5,
    )
    assert r_rest_403.status_code == 403


def test_03_serverless_fee_and_v1_v2_versioning(ctx):
    # 1) 500 TL altı: 1x200 TL + 5 km -> 15 + 5*4 = 35 TL teslimat, toplam 235 TL
    r1 = requests.post(
        f"{GATEWAY}/api/v1/orders/",
        headers=_auth_headers(ctx["customer_token"]),
        json={
            "restaurant_id": ctx["restaurant_id"],
            "delivery_address": "SUBÜ Kampüs",
            "distance_km": 5,
            "items": [{"menu_item_id": ctx["menu_item_id"], "quantity": 1}],
        },
        timeout=5,
    )
    assert r1.status_code == 201, r1.text
    order1_id = r1.json()["id"]

    # v1 temel özet, v2 tarihçe + kırılım içerir
    v1 = requests.get(f"{GATEWAY}/api/v1/orders/{order1_id}/", headers=_auth_headers(ctx["customer_token"]), timeout=5).json()
    v2 = _wait_order_status(order1_id, ctx["customer_token"], "WAITING_RESTAURANT")

    assert "state_history" not in v1
    assert v2["api_version"] == "v2"
    assert v2["subtotal"] == "200.00"
    assert v2["delivery_fee"] == "35.00"
    assert v2["total_amount"] == "235.00"
    assert len(v2["state_history"]) >= 2

    # 2) 500 TL ve üzeri: 3x200 = 600 TL -> ücretsiz teslimat (0.00 TL)
    r2 = requests.post(
        f"{GATEWAY}/api/v1/orders/",
        headers=_auth_headers(ctx["customer_token"]),
        json={
            "restaurant_id": ctx["restaurant_id"],
            "delivery_address": "SUBÜ Kampüs",
            "distance_km": 5,
            "items": [{"menu_item_id": ctx["menu_item_id"], "quantity": 3}],
        },
        timeout=5,
    )
    assert r2.status_code == 201, r2.text
    v2_free = _wait_order_status(r2.json()["id"], ctx["customer_token"], "WAITING_RESTAURANT")
    assert v2_free["delivery_fee"] == "0.00"
    assert v2_free["total_amount"] == "600.00"


def test_04_payment_failed_over_limit(ctx):
    # 30 x 200 = 6000 TL > 5000 TL limit -> otomatik PAYMENT_FAILED
    r = requests.post(
        f"{GATEWAY}/api/v1/orders/",
        headers=_auth_headers(ctx["customer_token"]),
        json={
            "restaurant_id": ctx["restaurant_id"],
            "delivery_address": "Merkez",
            "distance_km": 2,
            "items": [{"menu_item_id": ctx["menu_item_id"], "quantity": 30}],
        },
        timeout=5,
    )
    assert r.status_code == 201, r.text
    order_id = r.json()["id"]

    order = _wait_order_status(order_id, ctx["customer_token"], "PAYMENT_FAILED")
    assert order["payment_id"] is not None

    pay = requests.get(
        f"{GATEWAY}/api/v1/payments/by-order/{order_id}/",
        headers=_auth_headers(ctx["customer_token"]),
        timeout=5,
    ).json()
    assert pay["status"] == "FAILED"


def test_05_saga_1_restaurant_reject_refund(ctx):
    r = requests.post(
        f"{GATEWAY}/api/v1/orders/",
        headers=_auth_headers(ctx["customer_token"]),
        json={
            "restaurant_id": ctx["restaurant_id"],
            "delivery_address": "Akyazı",
            "distance_km": 3,
            "items": [{"menu_item_id": ctx["menu_item_id"], "quantity": 1}],
        },
        timeout=5,
    )
    assert r.status_code == 201, r.text
    order_id = r.json()["id"]

    _wait_order_status(order_id, ctx["customer_token"], "WAITING_RESTAURANT")

    # Restoran reddeder -> REFUNDING -> payment.refunded -> CANCELLED_REFUNDED
    rej = requests.post(
        f"{GATEWAY}/api/v1/orders/{order_id}/reject/",
        headers=_auth_headers(ctx["restaurant_token"]),
        timeout=5,
    )
    assert rej.status_code == 200, rej.text

    final_order = _wait_order_status(order_id, ctx["customer_token"], "CANCELLED_REFUNDED")
    statuses = [h["to_status"] for h in final_order["state_history"]]
    assert statuses == ["PENDING_PAYMENT", "WAITING_RESTAURANT", "REFUNDING", "CANCELLED_REFUNDED"]

    pay = requests.get(
        f"{GATEWAY}/api/v1/payments/by-order/{order_id}/",
        headers=_auth_headers(ctx["customer_token"]),
        timeout=5,
    ).json()
    assert pay["status"] == "REFUNDED"


def test_06_saga_2_no_courier_available_refund(ctx):
    # Önce varsa tüm müsait kuryeleri OFFLINE yap ki test tekrarlanabilir olsun
    couriers = requests.get(
        f"{GATEWAY}/api/v1/couriers/",
        headers=_auth_headers(ctx["admin_token"]),
        timeout=5,
    ).json()
    for c in couriers:
        if c["status"] == "AVAILABLE":
            requests.patch(
                f"{GATEWAY}/api/v1/couriers/{c['id']}/status/",
                headers=_auth_headers(ctx["admin_token"]),
                json={"status": "OFFLINE"},
                timeout=5,
            )

    r = requests.post(
        f"{GATEWAY}/api/v1/orders/",
        headers=_auth_headers(ctx["customer_token"]),
        json={
            "restaurant_id": ctx["restaurant_id"],
            "delivery_address": "Serdivan",
            "distance_km": 2,
            "items": [{"menu_item_id": ctx["menu_item_id"], "quantity": 1}],
        },
        timeout=5,
    )
    assert r.status_code == 201, r.text
    order_id = r.json()["id"]

    _wait_order_status(order_id, ctx["customer_token"], "WAITING_RESTAURANT")

    # Restoran onaylar -> kurye yok -> REFUNDING_NO_COURIER -> payment.refunded -> CANCELLED_NO_COURIER
    acc = requests.post(
        f"{GATEWAY}/api/v1/orders/{order_id}/accept/",
        headers=_auth_headers(ctx["restaurant_token"]),
        timeout=5,
    )
    assert acc.status_code == 200, acc.text

    final_order = _wait_order_status(order_id, ctx["customer_token"], "CANCELLED_NO_COURIER")
    statuses = [h["to_status"] for h in final_order["state_history"]]
    assert statuses == [
        "PENDING_PAYMENT",
        "WAITING_RESTAURANT",
        "PREPARING",
        "REFUNDING_NO_COURIER",
        "CANCELLED_NO_COURIER",
    ]

    pay = requests.get(
        f"{GATEWAY}/api/v1/payments/by-order/{order_id}/",
        headers=_auth_headers(ctx["customer_token"]),
        timeout=5,
    ).json()
    assert pay["status"] == "REFUNDED"


def test_07_happy_path_full_delivery_and_state_guard(ctx):
    # Müsait kurye profili oluştur (gerçek COURIER rolü token'ıyla)
    c_resp = requests.post(
        f"{GATEWAY}/api/v1/couriers/",
        headers=_auth_headers(ctx["courier_token"]),
        json={"full_name": "Hızlı Kurye", "vehicle_type": "Motor"},
        timeout=5,
    )
    assert c_resp.status_code == 201, c_resp.text
    courier_id = c_resp.json()["id"]

    # Sipariş oluştur -> ödeme onayı -> restoran onayı -> kurye ataması
    r = requests.post(
        f"{GATEWAY}/api/v1/orders/",
        headers=_auth_headers(ctx["customer_token"]),
        json={
            "restaurant_id": ctx["restaurant_id"],
            "delivery_address": "SUBÜ Mühendislik",
            "distance_km": 4,
            "items": [{"menu_item_id": ctx["menu_item_id"], "quantity": 2}],
        },
        timeout=5,
    )
    assert r.status_code == 201, r.text
    order_id = r.json()["id"]

    _wait_order_status(order_id, ctx["customer_token"], "WAITING_RESTAURANT")

    acc = requests.post(
        f"{GATEWAY}/api/v1/orders/{order_id}/accept/",
        headers=_auth_headers(ctx["restaurant_token"]),
        timeout=5,
    )
    assert acc.status_code == 200, acc.text

    assigned_order = _wait_order_status(order_id, ctx["customer_token"], "COURIER_ASSIGNED")
    assert assigned_order["courier_id"] == ctx["courier_user_id"]

    # Kurye kendi teslimatını bulur
    deliveries = requests.get(
        f"{GATEWAY}/api/v1/deliveries/",
        headers=_auth_headers(ctx["courier_token"]),
        timeout=5,
    ).json()
    delivery = next(d for d in deliveries if d["order_id"] == order_id)
    delivery_id = delivery["id"]

    # Durum makinesi koruması: pickup yapılmadan deliver denemesi -> 400
    bad_deliver = requests.post(
        f"{GATEWAY}/api/v1/deliveries/{delivery_id}/deliver/",
        headers=_auth_headers(ctx["courier_token"]),
        timeout=5,
    )
    assert bad_deliver.status_code == 400

    # Pickup -> ON_THE_WAY
    p_resp = requests.post(
        f"{GATEWAY}/api/v1/deliveries/{delivery_id}/pickup/",
        headers=_auth_headers(ctx["courier_token"]),
        timeout=5,
    )
    assert p_resp.status_code == 200, p_resp.text
    _wait_order_status(order_id, ctx["customer_token"], "ON_THE_WAY")

    # Deliver -> DELIVERED
    d_resp = requests.post(
        f"{GATEWAY}/api/v1/deliveries/{delivery_id}/deliver/",
        headers=_auth_headers(ctx["courier_token"]),
        timeout=5,
    )
    assert d_resp.status_code == 200, d_resp.text
    delivered = _wait_order_status(order_id, ctx["customer_token"], "DELIVERED")

    statuses = [h["to_status"] for h in delivered["state_history"]]
    assert statuses == [
        "PENDING_PAYMENT",
        "WAITING_RESTAURANT",
        "PREPARING",
        "COURIER_ASSIGNED",
        "ON_THE_WAY",
        "DELIVERED",
    ]

    # Teslimat sonrası kurye tekrar AVAILABLE olmalı
    c_list = requests.get(
        f"{GATEWAY}/api/v1/couriers/",
        headers=_auth_headers(ctx["courier_token"]),
        timeout=5,
    ).json()
    me_courier = next(c for c in c_list if c["id"] == courier_id)
    assert me_courier["status"] == "AVAILABLE"