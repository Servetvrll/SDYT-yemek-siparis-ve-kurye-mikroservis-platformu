# Yemek Sipariş ve Kurye Platformu — Mikroservis Mimarisi (SDYT)

Bu proje, **Servise Dayalı Yazılım Tasarımı (SDYT)** dersi kapsamında geliştirilmiş, olay güdümlü (event-driven), Saga telafi mekanizmalı, Serverless bileşenli ve API Gateway arkasında çalışan mikroservis tabanlı bir **Yemek Sipariş ve Kurye** sistemidir.

---

## Mimari Genel Bakış

Sistem, her biri kendi bağımsız PostgreSQL veritabanına sahip **4 çekirdek Django mikroservisi**, durumsuz (stateless) **1 FastAPI Serverless fonksiyonu**, **RabbitMQ** mesaj kuyruğu, **Seq** merkezi loglama sunucusu, **Nginx API Gateway** ve saf HTML/CSS/JS **Web Portalı**ndan oluşur.

| Bileşen | Teknoloji | Görev | Veritabanı / Port |
| :--- | :--- | :--- | :--- |
| **API Gateway + Web Portalı** | Nginx + HTML/CSS/JS | Tek giriş noktası, CORS, yönlendirme ve arayüz sunumu | `http://localhost:8000` |
| **auth-service** | Django + DRF + SimpleJWT | Kullanıcı kaydı, JWT üretimi ve 4 rollü RBAC (`ADMIN`, `CUSTOMER`, `RESTAURANT`, `COURIER`) | `auth_db` (`5433`) / `8001` |
| **order-service** + worker | Django + DRF + Pika | Restoran/menü yönetimi, sipariş durum makinesi (11 durum), `v1`/`v2` API, Saga koordinasyonu | `order_db` (`5434`) / `8002` |
| **payment-service** + worker | Django + DRF + Pika | Deterministik ödeme simülasyonu (`> 5000 TL` limit aşımı), idempotent tahsilat ve Saga iade | `payment_db` (`5435`) / `8003` |
| **courier-service** + worker | Django + DRF + Pika | Kurye müsaitlik yönetimi (`AVAILABLE`/`BUSY`/`OFFLINE`), otomatik atama ve teslimat akışı | `courier_db` (`5436`) / `8004` |
| **delivery-fee-fn** | FastAPI (Serverless) | Mesafe ve sepet tutarına göre dinamik teslimat ücreti (`>= 500 TL` ücretsiz, aksi halde `15 + 4 × km`) | Durumsuz / `8005` |
| **Mesaj Kuyruğu** | RabbitMQ (Management) | Servisler arası asenkron olay iletişimi (`topic` exchange) | `5672` / Panel: `15672` |
| **Merkezi Loglama** | Datalust Seq | JSON yapısal log toplama ve `X-Correlation-ID` ile dağıtık izleme | `5341` / Panel: `8081` |

---

## Temel Mimari Özellikler

- **API-First Tasarım:** Tüm servislerin OpenAPI 3.0 sözleşmeleri `Backend/specs/` altında tanımlanmıştır.
- **Stateless JWT & RBAC:** `auth-service` tarafından imzalanan JWT'ler, diğer servislerde ortak gizli anahtarla veritabanı sorgusu yapmadan doğrulanır.
- **API Versiyonlama (`v1` & `v2`):** `GET /api/v1/orders/{id}/` temel özeti, `GET /api/v2/orders/{id}/` ise ücret kırılımı ve tüm `state_history` zaman çizelgesini döner.
- **İki Ayrı Saga Telafi Akışı:**
  1. **Restoran Reddi:** `WAITING_RESTAURANT` -> `REFUNDING` -> `order.refund_requested` -> `payment.refunded` -> `CANCELLED_REFUNDED`
  2. **Müsait Kurye Yokluğu:** `PREPARING` -> `courier.not_available` -> `REFUNDING_NO_COURIER` -> `order.refund_requested` -> `payment.refunded` -> `CANCELLED_NO_COURIER`
- **Hata Toleransı (Fallback):** `delivery-fee-fn` erişilemez olursa `order-service` varsayılan `25.00 TL` ile çalışmayı sürdürür.
- **Dağıtık İzleme:** Her HTTP isteği ve RabbitMQ mesajı `X-Correlation-ID` taşır; Seq panelinde tek akış halinde filtrelenebilir.

---

## Proje Dizin Yapısı

```text
Api_tasarimi/
├── .github/workflows/ci.yml              # GitHub Actions (Docker + pytest + Newman CI)
├── Frontend/                             # Nginx üzerinden sunulan Web Portalı
│   ├── index.html
│   ├── styles.css
│   └── app.js
└── Backend/
    ├── docker-compose.yml                # Tüm sistemi tek komutla kaldıran yapılandırma
    ├── .env.example                      # Örnek ortam değişkenleri
    ├── common/sdyt_common/               # Ortak JWT, Correlation ID, Seq, RabbitMQ, hata zarfı paketi
    ├── gateway/nginx.conf                # Nginx API Gateway yönlendirme kuralları
    ├── specs/                            # OpenAPI (Swagger) YAML sözleşmeleri
    ├── services/
    │   ├── Dockerfile                    # Django servisleri ortak imajı
    │   ├── auth-service/
    │   ├── order-service/
    │   ├── payment-service/
    │   └── courier-service/
    ├── functions/delivery-fee-fn/        # FastAPI Serverless teslimat ücreti fonksiyonu
    ├── tests/test_e2e.py                 # 7 senaryoluk pytest uçtan uca test paketi
    └── postman/
        ├── SDYT_Food_Delivery.postman_collection.json
        ├── SDYT Local.postman_environment.json
        ├── Auth Service API.postman_collection.json
        ├── Order Service API.postman_collection.json
        ├── Payment Service API.postman_collection.json
        └── Courier Service API.postman_collection.json
```

---

## Kurulum ve Çalıştırma

### Ön Koşullar
- Docker ve Docker Compose
- (Yerel test çalıştırmak için isteğe bağlı) Python 3.12+ ve Node.js 18+

### 1. Ortam Dosyasını Hazırlayın ve Sistemi Başlatın

```bash
cd Backend
cp .env.example .env
docker compose up --build -d
```

### 2. Başlangıç Admin Hesabını Oluşturun

```bash
docker compose exec auth-service python manage.py shell -c "from django.contrib.auth import get_user_model; U = get_user_model(); U.objects.filter(email='admin@test.com').exists() or U.objects.create_superuser('admin@test.com', 'admin123', full_name='Sistem Admin')"
```

### 3. Erişim Adresleri

- **Web Portalı & API Gateway:** `http://localhost:8000`
- **Seq Merkezi Log Paneli:** `http://localhost:8081`
- **RabbitMQ Yönetim Paneli:** `http://localhost:15672` (`sdyt_rabbit` / `sdyt_rabbit_pass`)
- **Servis Swagger Dokümantasyonları:** `http://localhost:8001/api/docs/` (Auth), `8002` (Order), `8003` (Payment), `8004` (Courier), `http://localhost:8005/docs` (Serverless)

> **Hızlı Demo:** Web portalını (`http://localhost:8000`) açıp sağ üstteki **Demo Verisi Hazırla** butonuna tıklayarak 4 rol (`Müşteri`, `Restoran`, `Kurye`, `Admin`), örnek restoran, menü ve kurye profilini tek tıkla kurabilirsiniz.

---

## Testlerin Çalıştırılması

### 1. Uçtan Uca Entegrasyon Testleri (`pytest`)
```bash
cd Backend
pip install pytest requests
pytest -v
```

### 2. Postman Koleksiyon Testleri (`Newman`)
```bash
cd Backend
npx --yes newman run postman/SDYT_Food_Delivery.postman_collection.json
```

Her `push` ve `pull_request` işleminde GitHub Actions (`.github/workflows/ci.yml`), 15 konteyneri otomatik ayağa kaldırarak hem `pytest` (7/7) hem de `Newman` (46 istek / 80 assertion) testlerini çalıştırır.