'use strict';

/* =====================================================================
 * Yapılandırma
 * ===================================================================== */

// Tüm istekler YALNIZCA API Gateway'e gider (mikroservislerin iç portlarına asla doğrudan gidilmez).
// Sayfa gateway'den (http://localhost:8000) sunuluyorsa aynı origin kullanılır; dosya doğrudan
// açılmışsa (file://) veya başka bir geliştirme sunucusundaysa yine gateway adresine düşülür.
const GATEWAY_FALLBACK = 'http://localhost:8000';
const API_BASE = /^https?:$/.test(window.location.protocol) && window.location.port === '8000'
  ? window.location.origin
  : GATEWAY_FALLBACK;

const SEQ_URL = 'http://localhost:8081';
const MONITOR_LIMIT = 10;
const STORAGE_KEYS = { token: 'sdyt.access_token', user: 'sdyt.user' };

// payment-service simüle kart limiti: tutar > 5000.00 TL ise ödeme FAILED olur.
const PAYMENT_LIMIT_CENTS = 500000;

// RabbitMQ Saga adımları asenkron (~100–300 ms) ilerler; durum değişimi bu kadar sorgulanır.
const POLL_INTERVAL_MS = 200;
const POLL_MAX_TRIES = 10;

const ROLE_LABELS = { CUSTOMER: 'Müşteri', RESTAURANT: 'Restoran', COURIER: 'Kurye', ADMIN: 'Admin' };

const ADMIN_ACCOUNT = { role: 'ADMIN', email: 'admin@test.com', password: 'admin123', full_name: 'Sistem Yöneticisi' };
const DEMO_ACCOUNTS = [
  { role: 'CUSTOMER', email: 'musteri@demo.com', password: 'demo123', full_name: 'Demo Müşteri' },
  { role: 'RESTAURANT', email: 'restoran@demo.com', password: 'demo123', full_name: 'Demo Restoran Sahibi' },
  { role: 'COURIER', email: 'kurye@demo.com', password: 'demo123', full_name: 'Demo Kurye' },
];
const QUICK_LOGIN = Object.fromEntries([...DEMO_ACCOUNTS, ADMIN_ACCOUNT].map((a) => [a.role, a]));

const DEMO_RESTAURANT = { name: 'Demo Lezzet Durağı', address: 'Bağdat Cad. No:10, Kadıköy / İstanbul' };
const DEMO_MENU = [
  { name: 'Adana Kebap', description: 'Közlenmiş biber ve domates ile', price: '180.00' },
  { name: 'Lahmacun', description: 'İnce hamur, bol yeşillik', price: '60.00' },
  { name: 'Ayran', description: '300 ml yayık ayranı', price: '20.00' },
];
const DEMO_COURIER = { full_name: 'Demo Kurye', vehicle_type: 'Motor' };

/* =====================================================================
 * Sipariş ve ödeme durumları
 * ===================================================================== */

// tone → rozet rengi; saga → Saga başarısızlık/telafi adımı (zaman çizelgesinde vurgulanır).
const ORDER_STATUS = {
  PENDING_PAYMENT: { label: 'Ödeme Bekleniyor', tone: 'neutral' },
  PAYMENT_FAILED: { label: 'Ödeme Başarısız', tone: 'fail', saga: 'SAGA · ÖDEME REDDİ' },
  WAITING_RESTAURANT: { label: 'Restoran Onayı Bekleniyor', tone: 'wait' },
  PREPARING: { label: 'Hazırlanıyor', tone: 'info' },
  REFUNDING: { label: 'İade Sürecinde (Restoran Reddi)', tone: 'refund', saga: 'SAGA · İADE BAŞLADI' },
  CANCELLED_REFUNDED: { label: 'İptal · Ücret İade Edildi', tone: 'cancel', saga: 'SAGA · TELAFİ TAMAMLANDI' },
  COURIER_ASSIGNED: { label: 'Kurye Atandı', tone: 'info' },
  REFUNDING_NO_COURIER: { label: 'İade Sürecinde (Kurye Yok)', tone: 'refund', saga: 'SAGA · İADE BAŞLADI' },
  CANCELLED_NO_COURIER: { label: 'İptal · Kurye Bulunamadı', tone: 'cancel', saga: 'SAGA · TELAFİ TAMAMLANDI' },
  ON_THE_WAY: { label: 'Yolda', tone: 'info' },
  DELIVERED: { label: 'Teslim Edildi', tone: 'ok' },
};

const SAGA_BANNERS = {
  PAYMENT_FAILED: {
    title: 'Ödeme reddedildi — sipariş iptal edildi',
    text: 'payment-service ödemeyi reddetti (payment.failed); sipariş PAYMENT_FAILED durumunda sonlandı.',
  },
  REFUNDING: {
    title: 'Restoran reddetti — iade sürüyor',
    text: 'Saga telafisi başladı (order.refund_requested); iade tamamlanınca sipariş CANCELLED_REFUNDED olur.',
  },
  CANCELLED_REFUNDED: {
    title: 'Restoran reddi sonrası ücret iade edildi',
    text: 'Saga telafisi tamamlandı: ödeme REFUNDED, sipariş CANCELLED_REFUNDED.',
  },
  REFUNDING_NO_COURIER: {
    title: 'Müsait kurye yok — iade sürüyor',
    text: 'courier-service kurye bulamadı (courier.not_available); iade tamamlanınca sipariş CANCELLED_NO_COURIER olur.',
  },
  CANCELLED_NO_COURIER: {
    title: 'Kurye bulunamadığı için ücret iade edildi',
    text: 'Saga telafisi tamamlandı: ödeme REFUNDED, sipariş CANCELLED_NO_COURIER.',
  },
};

// Saga'nın ara adımları: RabbitMQ olayı işlenince bir sonraki duruma kendiliğinden geçer.
const TRANSIENT_ORDER_STATUSES = new Set(['PENDING_PAYMENT', 'PREPARING', 'REFUNDING', 'REFUNDING_NO_COURIER']);

const PAYMENT_STATUS = {
  SUCCEEDED: { label: 'Başarılı', tone: 'ok' },
  FAILED: { label: 'Başarısız', tone: 'fail' },
  REFUNDED: { label: 'İade Edildi', tone: 'cancel' },
};

const COURIER_STATUS = {
  AVAILABLE: { label: 'Müsait', tone: 'ok' },
  BUSY: { label: 'Teslimatta', tone: 'wait' },
  OFFLINE: { label: 'Çevrimdışı', tone: 'neutral' },
};

const DELIVERY_STATUS = {
  ASSIGNED: { label: 'Kurye Atandı', tone: 'info' },
  PICKED_UP: { label: 'Restorandan Alındı', tone: 'wait' },
  DELIVERED: { label: 'Teslim Edildi', tone: 'ok' },
};

// Kurye aksiyonu → courier-service uç noktası ve siparişin varması beklenen durum.
const DELIVERY_ACTIONS = {
  ASSIGNED: { path: 'pickup', label: 'Restorandan Al', orderTarget: 'ON_THE_WAY' },
  PICKED_UP: { path: 'deliver', label: 'Teslim Et', orderTarget: 'DELIVERED' },
};

/* =====================================================================
 * Yardımcılar
 * ===================================================================== */

const $ = (selector) => document.querySelector(selector);
const sleep = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  node.append(...[].concat(children).filter((c) => c !== null && c !== undefined && c !== ''));
  return node;
}

function roleBadge(role) {
  const badge = el('span', { className: 'role-badge', textContent: role });
  badge.dataset.role = role;
  return badge;
}

function statusBadge(status, { map = ORDER_STATUS, showCode = false } = {}) {
  const meta = map[status] ?? { label: status || '—', tone: 'neutral' };
  return el('span', { className: `status-badge tone-${meta.tone}`, title: status }, [
    meta.label,
    showCode ? el('code', { textContent: status }) : null,
  ]);
}

function kvList(rows) {
  return el('dl', { className: 'kv' }, rows.flatMap(([key, value]) => [
    el('dt', { textContent: key }),
    el('dd', {}, value instanceof Node ? value : String(value ?? '—')),
  ]));
}

function emptyRow(colSpan, text) {
  return el('tr', { className: 'empty' }, el('td', { colSpan, className: 'muted', textContent: text }));
}

function formatDate(iso) {
  return iso ? new Date(iso).toLocaleString('tr-TR') : '—';
}

function formatTimeMs(iso) {
  const date = new Date(iso);
  return `${date.toLocaleTimeString('tr-TR')}.${String(date.getMilliseconds()).padStart(3, '0')}`;
}

function formatDuration(ms) {
  if (ms < 1000) return `${ms} ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1)} sn`;
  if (ms < 3600000) return `${Math.round(ms / 60000)} dk`;
  return `${(ms / 3600000).toFixed(1)} sa`;
}

// Para hesapları kuruş (tam sayı) üzerinden yapılır; kayan nokta hatası olmaz.
const toCents = (value) => Math.round(Number(value) * 100);
const centsToDecimal = (cents) => (cents / 100).toFixed(2);

function formatMoney(value) {
  return `${Number(value).toLocaleString('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} TL`;
}

// Liste uç noktaları dizi döner; sayfalama açılırsa { results: [...] } biçimini de karşıla.
function asList(data) {
  if (Array.isArray(data)) return data;
  return Array.isArray(data?.results) ? data.results : [];
}

function newCorrelationId() {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID().replace(/-/g, '');
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join('');
}

function seqLink(correlationId) {
  return `${SEQ_URL}/#/events?filter=${encodeURIComponent(`CorrelationId = '${correlationId}'`)}`;
}

async function withBusy(button, fn) {
  button.disabled = true;
  try {
    return await fn();
  } finally {
    button.disabled = false;
  }
}

// Olay işleyicilerini sarar: ApiError'lar apiFetch içinde zaten toast olarak gösterilir,
// beklenmeyen diğer hatalar burada gösterilir.
function handle(fn) {
  return async (...args) => {
    try {
      await fn(...args);
    } catch (err) {
      if (!(err instanceof ApiError)) {
        console.error(err);
        toast(err.message || 'Beklenmeyen hata', { type: 'error' });
      }
    }
  };
}

/* =====================================================================
 * Oturum (JWT → localStorage)
 * ===================================================================== */

const session = {
  get token() {
    return localStorage.getItem(STORAGE_KEYS.token);
  },
  get user() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEYS.user));
    } catch {
      return null;
    }
  },
  save(accessToken, user) {
    localStorage.setItem(STORAGE_KEYS.token, accessToken);
    localStorage.setItem(STORAGE_KEYS.user, JSON.stringify(user));
  },
  clear() {
    localStorage.removeItem(STORAGE_KEYS.token);
    localStorage.removeItem(STORAGE_KEYS.user);
  },
};

/* =====================================================================
 * Ortak API istemcisi
 * ===================================================================== */

class ApiError extends Error {
  constructor({ status, code, message, details, correlationId }) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
    this.correlationId = correlationId;
  }
}

// Standart zarf dışındaki hata gövdeleri (ör. Serverless FastAPI: { detail: ... }).
function parseNonEnvelopeError(data) {
  if (typeof data?.detail === 'string') return { message: data.detail, details: null };
  if (Array.isArray(data?.detail)) {
    return {
      message: 'Doğrulama hatası.',
      details: Object.fromEntries(data.detail.map((d) => [
        (d.loc ?? []).filter((part) => part !== 'body').join('.') || 'body',
        d.msg,
      ])),
    };
  }
  return null;
}

/**
 * API Gateway'e istek atar ve yanıt gövdesini (JSON) döner.
 * - Authorization: localStorage'daki JWT (veya `token` ile verilen başka bir token).
 * - Her isteğe X-Correlation-ID gönderir; yanıttaki başlığı okuyup izleyiciye kaydeder.
 * - Hata durumunda backend'in { error: { status, code, message, details, correlation_id } }
 *   zarfını ApiError olarak fırlatır ve `silent` değilse toast ile gösterir.
 *
 * @param {string} path  '/api/v1/...' gibi gateway yolu
 * @param {{method?: string, body?: any, token?: string, auth?: boolean, silent?: boolean}} [options]
 */
async function apiFetch(path, { method = 'GET', body, token, auth = true, silent = false } = {}) {
  const sentCid = newCorrelationId();
  const headers = { Accept: 'application/json', 'X-Correlation-ID': sentCid };
  if (body !== undefined) headers['Content-Type'] = 'application/json';

  const usesSessionToken = auth && token === undefined;
  const bearer = auth ? (token ?? session.token) : null;
  if (bearer) headers.Authorization = `Bearer ${bearer}`;

  const started = performance.now();
  let response;
  try {
    response = await fetch(API_BASE + path, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    recordRequest({ method, path, status: 0, cid: sentCid, ms: performance.now() - started });
    const err = new ApiError({
      status: 0,
      code: 'network_error',
      message: `API Gateway'e ulaşılamadı (${API_BASE}).`,
      details: null,
      correlationId: sentCid,
    });
    if (!silent) toastError(err);
    throw err;
  }

  const cid = response.headers.get('X-Correlation-ID') || sentCid;
  recordRequest({ method, path, status: response.status, cid, ms: performance.now() - started });

  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null; // HTML hata sayfası vb. (ör. gateway 502)
    }
  }

  if (response.ok) return data;

  const envelope = data?.error ?? null;
  const fallback = envelope ? null : parseNonEnvelopeError(data);
  const err = new ApiError({
    status: response.status,
    code: envelope?.code ?? 'http_error',
    message: envelope?.message ?? fallback?.message ?? `HTTP ${response.status} ${response.statusText}`.trim(),
    details: envelope?.details ?? fallback?.details ?? null,
    correlationId: envelope?.correlation_id || cid,
  });

  // Oturum token'ı geçersiz/süresi dolmuşsa oturumu kapat.
  if (response.status === 401 && usesSessionToken && bearer && bearer === session.token) {
    session.clear();
    renderSession();
  }

  if (!silent) toastError(err);
  throw err;
}

// RabbitMQ Saga adımları asenkron ilerler: `isDone(order)` sağlanana kadar v2 detayını kısa aralıklarla sorgular.
async function waitForOrder(orderId, isDone, { interval = POLL_INTERVAL_MS, maxTries = POLL_MAX_TRIES } = {}) {
  let order = null;
  for (let attempt = 1; attempt <= maxTries; attempt += 1) {
    await sleep(interval);
    order = await apiFetch(`/api/v2/orders/${orderId}/`);
    if (isDone(order)) break;
  }
  return order;
}

// Sipariş Saga'nın ara adımlarından (ödeme bekleniyor, hazırlanıyor, iade sürüyor) çıkana kadar bekler.
function waitForOrderSettled(orderId) {
  return waitForOrder(orderId, (order) => !TRANSIENT_ORDER_STATUSES.has(order.status));
}

function announceOrderStatus(order) {
  const meta = ORDER_STATUS[order.status] ?? { label: order.status, tone: 'neutral' };
  if (TRANSIENT_ORDER_STATUSES.has(order.status)) {
    toast(`Sipariş #${order.id}: ${meta.label}`, {
      detail: 'Saga adımı henüz tamamlanmadı; detay penceresindeki Yenile ile tekrar bakabilirsiniz.',
    });
    return;
  }
  let type = 'success';
  if (meta.tone === 'fail') type = 'error';
  else if (meta.saga) type = 'info';
  toast(`Sipariş #${order.id} → ${meta.label}`, { type, detail: order.state_history?.at(-1)?.note ?? '' });
}

/* =====================================================================
 * Toast bildirimleri
 * ===================================================================== */

function toast(title, { type = 'info', detail = '', cid = '', timeout = 5000 } = {}) {
  const node = el('div', { className: `toast ${type}`, title: 'Kapatmak için tıklayın' }, [
    el('div', { className: 'toast-title', textContent: title }),
    detail ? el('div', { className: 'toast-detail', textContent: detail }) : null,
    cid ? el('div', { className: 'toast-cid', textContent: `X-Correlation-ID: ${cid}` }) : null,
  ]);
  node.setAttribute('role', type === 'error' ? 'alert' : 'status');
  node.addEventListener('click', () => node.remove());
  $('#toasts').append(node);
  setTimeout(() => node.remove(), timeout);
}

function toastError(err) {
  const title = err.status ? `${err.status} · ${err.message}` : err.message;
  toast(title, { type: 'error', detail: formatDetails(err.details, err.message), cid: err.correlationId, timeout: 8000 });
}

// error.details alan bazlı doğrulama hatalarını kısa, okunur satırlara çevirir.
function formatDetails(details, message) {
  if (!details || typeof details !== 'object') return '';
  if (Array.isArray(details)) {
    return details.map(String).filter((m) => m !== message).slice(0, 3).join('\n');
  }
  return Object.entries(details).slice(0, 4).map(([field, value]) => {
    const text = Array.isArray(value)
      ? value.map((v) => (typeof v === 'object' ? JSON.stringify(v) : String(v))).join(' ')
      : (typeof value === 'object' ? JSON.stringify(value) : String(value));
    return field === 'non_field_errors' ? text : `${field}: ${text}`;
  }).join('\n');
}

/* =====================================================================
 * İstek izleyici (son 10 istek)
 * ===================================================================== */

const requestLog = [];

function recordRequest({ method, path, status, cid, ms }) {
  requestLog.unshift({ method, path, status, cid, ms: Math.round(ms), at: new Date() });
  if (requestLog.length > MONITOR_LIMIT) requestLog.length = MONITOR_LIMIT;
  renderMonitor();
}

function renderMonitor() {
  const tbody = $('#monitor-rows');
  if (!requestLog.length) {
    tbody.replaceChildren(emptyRow(5, 'Henüz istek yok.'));
    return;
  }
  tbody.replaceChildren(...requestLog.map((r) => {
    const statusClass = r.status ? `s${String(r.status)[0]}` : 'sx';
    const cidCell = el('td', { className: 'cid', textContent: r.cid, title: 'Kopyalamak için tıklayın' });
    cidCell.addEventListener('click', () => copyText(r.cid));
    return el('tr', {}, [
      el('td', { textContent: r.at.toLocaleTimeString('tr-TR') }),
      el('td', {}, el('span', { className: `status-pill ${statusClass}`, textContent: r.status || 'ERR' })),
      el('td', { className: 'path' }, [`${r.method} ${r.path} `, el('span', { className: 'muted', textContent: `· ${r.ms} ms` })]),
      cidCell,
      el('td', {}, el('a', { href: seqLink(r.cid), target: '_blank', rel: 'noopener', textContent: "Seq'te aç ↗" })),
    ]);
  }));
}

function copyText(text) {
  if (!navigator.clipboard) return;
  navigator.clipboard.writeText(text).then(
    () => toast('Correlation ID kopyalandı', { detail: text, timeout: 2000 }),
    () => {},
  );
}

function toggleMonitor() {
  const monitor = $('#monitor');
  const collapsed = monitor.classList.toggle('collapsed');
  document.body.classList.toggle('monitor-collapsed', collapsed);
  const button = $('#btn-monitor-toggle');
  button.textContent = collapsed ? 'Göster' : 'Gizle';
  button.setAttribute('aria-expanded', String(!collapsed));
}

/* =====================================================================
 * Görünüm: oturum ve rol panelleri
 * ===================================================================== */

let activePanelKey = null;

function renderSession() {
  const user = session.token ? session.user : null;
  $('#auth-view').hidden = Boolean(user);
  $('#app-view').hidden = !user;
  $('#session-box').hidden = !user;

  document.querySelectorAll('.btn-role').forEach((button) => {
    button.classList.toggle('active', Boolean(user) && QUICK_LOGIN[button.dataset.role]?.email === user.email);
  });

  if (user) {
    $('#session-name').textContent = user.full_name || user.email;
    $('#session-role').replaceWith(Object.assign(roleBadge(user.role), { id: 'session-role' }));
    renderProfile(user);
  }
  syncPanels(user);
}

// Her rolün paneli ve panele girildiğinde verisini yükleyen fonksiyon.
const PANELS = {
  CUSTOMER: { selector: '#customer-panel', enter: enterCustomerPanel },
  RESTAURANT: { selector: '#restaurant-panel', enter: enterRestaurantPanel },
  COURIER: { selector: '#courier-panel', enter: enterCourierPanel },
  ADMIN: { selector: '#admin-panel', enter: enterAdminPanel },
};

// Rolün panelini gösterir; kullanıcı/rol değiştiğinde paneli sıfırlayıp verisini yükler.
function syncPanels(user) {
  const role = user?.role ?? null;
  for (const [panelRole, panel] of Object.entries(PANELS)) $(panel.selector).hidden = panelRole !== role;

  const key = user ? `${user.id}:${role}` : null;
  if (key === activePanelKey) return;
  activePanelKey = key;

  closeOrderModal();
  resetCustomerState();
  PANELS[role]?.enter();
}

function refreshActivePanel() {
  const user = session.token ? session.user : null;
  PANELS[user?.role]?.enter();
}

function renderProfile(user) {
  $('#profile').replaceWith(Object.assign(kvList([
    ['Kullanıcı ID', user.id],
    ['Ad Soyad', user.full_name || '—'],
    ['E-posta', user.email],
    ['Rol', roleBadge(user.role)],
    ['Kayıt tarihi', formatDate(user.created_at)],
    ['API Gateway', API_BASE],
  ]), { id: 'profile' }));
}

function renderDemoAccounts() {
  $('#demo-accounts').replaceChildren(...[...DEMO_ACCOUNTS, ADMIN_ACCOUNT].map((acc) => el('tr', {}, [
    el('td', {}, roleBadge(acc.role)),
    el('td', { className: 'mono', textContent: acc.email }),
    el('td', { className: 'mono', textContent: acc.password }),
  ])));
}

/* =====================================================================
 * Kimlik doğrulama
 * ===================================================================== */

function login(email, password, options = {}) {
  return apiFetch('/api/v1/auth/login/', { method: 'POST', body: { email, password }, auth: false, ...options });
}

async function signIn(email, password) {
  const data = await login(email, password);
  session.save(data.access, data.user);
  renderSession();
  toast(`Hoş geldiniz, ${data.user.full_name || data.user.email}`, {
    type: 'success',
    detail: `Rol: ${ROLE_LABELS[data.user.role] ?? data.user.role}`,
  });
}

async function refreshProfile() {
  const user = await apiFetch('/api/v1/auth/me/');
  session.save(session.token, user);
  renderSession();
}

function readForm(form) {
  const values = Object.fromEntries(new FormData(form));
  for (const key of Object.keys(values)) {
    if (key !== 'password') values[key] = values[key].trim();
  }
  return values;
}

async function onLoginSubmit(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const { email, password } = readForm(form);
  await withBusy(form.querySelector('[type=submit]'), () => signIn(email, password));
  form.reset();
}

async function onRegisterSubmit(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const body = readForm(form);
  await withBusy(form.querySelector('[type=submit]'), async () => {
    const user = await apiFetch('/api/v1/auth/register/', { method: 'POST', body, auth: false });
    toast('Kayıt başarılı', { type: 'success', detail: `${user.email} (${user.role}) oluşturuldu.` });
    form.reset();
    await signIn(body.email, body.password);
  });
}

async function quickLogin(event) {
  const button = event.currentTarget;
  const account = QUICK_LOGIN[button.dataset.role];
  try {
    await withBusy(button, () => signIn(account.email, account.password));
  } catch (err) {
    if (err instanceof ApiError && err.status === 401 && account.role !== 'ADMIN') {
      toast('Demo hesabı henüz yok', { detail: "Önce üst çubuktaki 'Demo Verisi Hazırla' düğmesine basın." });
    }
    throw err;
  }
}

function logout() {
  session.clear();
  renderSession();
  toast('Çıkış yapıldı');
}

/* =====================================================================
 * Demo verisi (idempotent)
 * Mevcut oturuma dokunmaz: her adım ilgili rolün kendi token'ıyla yapılır.
 * ===================================================================== */

function createSeedLog() {
  const list = $('#seed-log');
  list.replaceChildren();
  $('#seed-panel').hidden = false;
  return {
    async step(label, fn) {
      const item = el('li', { className: 'run', textContent: label });
      list.append(item);
      try {
        const { result, note } = await fn();
        item.className = 'ok';
        item.textContent = note ? `${label} — ${note}` : label;
        return result;
      } catch (err) {
        item.className = 'err';
        item.textContent = `${label} — ${err.message}`;
        throw err;
      }
    },
  };
}

// Hesap varsa giriş yapar; yoksa admin token'ıyla oluşturup giriş yapar.
async function ensureAccount(account, adminToken) {
  let created = false;
  let auth;
  try {
    auth = await login(account.email, account.password, { silent: true });
  } catch (err) {
    if (!(err instanceof ApiError) || err.status !== 401) throw err;
    const { email, password, full_name, role } = account;
    await apiFetch('/api/v1/auth/admin/users/', {
      method: 'POST',
      token: adminToken,
      body: { email, password, full_name, role },
    });
    created = true;
    auth = await login(account.email, account.password);
  }
  if (auth.user.role !== account.role) {
    throw new Error(`${account.email} hesabı ${auth.user.role} rolünde, beklenen ${account.role}.`);
  }
  return { result: auth, note: `#${auth.user.id} ${created ? 'oluşturuldu' : 'zaten mevcut'}` };
}

async function ensureRestaurant(owner) {
  const restaurants = asList(await apiFetch('/api/v1/restaurants/', { auth: false }));
  let restaurant = restaurants.find(
    (r) => Number(r.owner_user_id) === Number(owner.user.id) && r.name === DEMO_RESTAURANT.name,
  );
  if (restaurant) return { result: restaurant, note: `#${restaurant.id} zaten mevcut` };

  restaurant = await apiFetch('/api/v1/restaurants/', { method: 'POST', token: owner.access, body: DEMO_RESTAURANT });
  return { result: restaurant, note: `#${restaurant.id} oluşturuldu` };
}

async function ensureMenuItems(restaurant, owner) {
  const existing = new Set((restaurant.menu_items ?? []).map((m) => m.name));
  let added = 0;
  for (const item of DEMO_MENU) {
    if (existing.has(item.name)) continue;
    await apiFetch(`/api/v1/restaurants/${restaurant.id}/menu-items/`, { method: 'POST', token: owner.access, body: item });
    added += 1;
  }
  const kept = DEMO_MENU.length - added;
  return { result: added, note: added ? `${added} yeni eklendi, ${kept} zaten mevcut` : 'tümü zaten mevcut' };
}

async function ensureCourierProfile(courier) {
  const profiles = asList(await apiFetch('/api/v1/couriers/', { token: courier.access }));
  if (profiles.length) {
    return { result: profiles[0], note: `#${profiles[0].id} zaten mevcut (${profiles[0].status})` };
  }
  const profile = await apiFetch('/api/v1/couriers/', { method: 'POST', token: courier.access, body: DEMO_COURIER });
  return { result: profile, note: `#${profile.id} oluşturuldu (${profile.status})` };
}

async function seedDemoData(event) {
  const button = event.currentTarget;
  await withBusy(button, async () => {
    const log = createSeedLog();
    try {
      const adminAuth = await log.step(`Admin girişi (${ADMIN_ACCOUNT.email})`, async () => ({
        result: await login(ADMIN_ACCOUNT.email, ADMIN_ACCOUNT.password),
      }));

      const auths = {};
      for (const account of DEMO_ACCOUNTS) {
        auths[account.role] = await log.step(
          `${ROLE_LABELS[account.role]} hesabı (${account.email})`,
          () => ensureAccount(account, adminAuth.access),
        );
      }

      const restaurant = await log.step(`Restoran: ${DEMO_RESTAURANT.name}`, () => ensureRestaurant(auths.RESTAURANT));
      await log.step('Menü ürünleri (3 adet)', () => ensureMenuItems(restaurant, auths.RESTAURANT));
      await log.step(`Kurye profili: ${DEMO_COURIER.full_name}`, () => ensureCourierProfile(auths.COURIER));
    } catch (err) {
      toast('Demo kurulumu yarıda kaldı', { type: 'error', detail: 'Ayrıntılar kurulum panelinde ve istek izleyicide.' });
      throw err;
    }
    toast('Demo verisi hazır', { type: 'success', detail: 'Rol düğmeleriyle tek tıkla giriş yapabilirsiniz.' });
    refreshActivePanel();
  });
}

/* =====================================================================
 * Müşteri paneli: restoranlar, sepet, canlı teslimat ücreti, sipariş
 * ===================================================================== */

const customer = {
  restaurants: [],
  cart: { restaurant: null, lines: new Map() }, // menuItemId → { item, qty }
  fee: { state: 'idle' }, // idle | loading | ok | error
  feeTimer: null,
  feeSeq: 0,
  ordering: false,
};

function enterCustomerPanel() {
  handle(loadRestaurants)();
  handle(loadCustomerOrders)();
}

function resetCustomerState() {
  clearTimeout(customer.feeTimer);
  customer.feeSeq += 1;
  customer.restaurants = [];
  customer.cart.restaurant = null;
  customer.cart.lines.clear();
  customer.fee = { state: 'idle' };
  renderCart();
}

async function loadRestaurants() {
  const list = $('#restaurant-list');
  list.replaceChildren(el('p', { className: 'muted', textContent: 'Yükleniyor…' }));
  try {
    customer.restaurants = asList(await apiFetch('/api/v1/restaurants/', { auth: false }));
  } catch (err) {
    list.replaceChildren(el('p', { className: 'error-text', textContent: `Restoranlar yüklenemedi: ${err.message}` }));
    throw err;
  }
  renderRestaurants();
}

function renderRestaurants() {
  const list = $('#restaurant-list');
  if (!customer.restaurants.length) {
    list.replaceChildren(el('p', {
      className: 'muted',
      textContent: "Henüz restoran yok. Üst çubuktaki 'Demo Verisi Hazırla' ile örnek restoran oluşturabilirsiniz.",
    }));
    return;
  }
  list.replaceChildren(...customer.restaurants.map((restaurant) => el('article', { className: 'restaurant' }, [
    el('header', { className: 'restaurant-head' }, [
      el('h3', { textContent: restaurant.name }),
      el('span', { className: 'muted', textContent: restaurant.address }),
    ]),
    restaurant.menu_items?.length
      ? el('ul', { className: 'menu' }, restaurant.menu_items.map((item) => menuItemRow(restaurant, item)))
      : el('p', { className: 'muted restaurant-empty', textContent: 'Menüde ürün yok.' }),
  ])));
}

function menuItemRow(restaurant, item) {
  const button = el('button', {
    type: 'button',
    className: 'btn btn-primary btn-sm',
    textContent: item.is_available ? 'Sepete ekle' : 'Tükendi',
    disabled: !item.is_available,
  });
  button.addEventListener('click', () => addToCart(restaurant, item));
  return el('li', { className: 'menu-item' }, [
    el('div', {}, [el('b', { textContent: item.name }), item.description ? el('small', { textContent: item.description }) : null]),
    el('span', { className: 'price', textContent: formatMoney(item.price) }),
    button,
  ]);
}

function addToCart(restaurant, item) {
  const { cart } = customer;
  if (cart.restaurant && cart.restaurant.id !== restaurant.id) {
    const proceed = window.confirm(
      `Sepetinizde "${cart.restaurant.name}" ürünleri var; bir sipariş tek restorandan verilebilir.\n`
      + `Sepet boşaltılıp "${restaurant.name}" ile devam edilsin mi?`,
    );
    if (!proceed) return;
    cart.lines.clear();
  }
  cart.restaurant = restaurant;
  const line = cart.lines.get(item.id);
  if (line) line.qty += 1;
  else cart.lines.set(item.id, { item, qty: 1 });
  cartChanged();
}

function changeQty(itemId, delta) {
  const { cart } = customer;
  const line = cart.lines.get(itemId);
  if (!line) return;
  line.qty += delta;
  if (line.qty <= 0) cart.lines.delete(itemId);
  if (!cart.lines.size) cart.restaurant = null;
  cartChanged();
}

function clearCart() {
  customer.cart.restaurant = null;
  customer.cart.lines.clear();
  cartChanged();
}

function cartChanged() {
  renderCart();
  scheduleFeeUpdate();
}

function cartSubtotalCents() {
  let total = 0;
  for (const { item, qty } of customer.cart.lines.values()) total += toCents(item.price) * qty;
  return total;
}

function renderCart() {
  const { cart } = customer;
  $('#cart-restaurant').textContent = cart.restaurant ? `Restoran: ${cart.restaurant.name}` : '';

  const list = $('#cart-items');
  if (!cart.lines.size) {
    list.replaceChildren(el('li', { className: 'empty', textContent: 'Sepetiniz boş. Menüden ürün ekleyin.' }));
  } else {
    list.replaceChildren(...[...cart.lines.values()].map(({ item, qty }) => {
      const decrease = el('button', { type: 'button', className: 'btn btn-ghost btn-icon', textContent: '−', title: 'Azalt' });
      const increase = el('button', { type: 'button', className: 'btn btn-ghost btn-icon', textContent: '+', title: 'Artır' });
      decrease.addEventListener('click', () => changeQty(item.id, -1));
      increase.addEventListener('click', () => changeQty(item.id, 1));
      return el('li', { className: 'cart-line' }, [
        el('span', { textContent: item.name }),
        el('span', { className: 'qty' }, [decrease, el('span', { textContent: String(qty) }), increase]),
        el('span', { className: 'price line-total', textContent: formatMoney(centsToDecimal(toCents(item.price) * qty)) }),
      ]);
    }));
  }
  $('#btn-order').disabled = !cart.lines.size || customer.ordering;
  renderFee();
}

function renderFee() {
  const subtotal = cartSubtotalCents();
  const { fee } = customer;
  const rule = $('#cart-fee-rule');
  $('#cart-subtotal').textContent = formatMoney(centsToDecimal(subtotal));
  rule.classList.toggle('error', fee.state === 'error');

  if (fee.state === 'ok') {
    $('#cart-fee').textContent = formatMoney(fee.deliveryFee);
    $('#cart-total').textContent = formatMoney(centsToDecimal(subtotal + toCents(fee.deliveryFee)));
    rule.textContent = `Uygulanan kural: ${fee.rule}`;
    return;
  }
  $('#cart-fee').textContent = fee.state === 'loading' ? 'hesaplanıyor…' : '—';
  $('#cart-total').textContent = '—';
  rule.textContent = fee.state === 'error' ? fee.message : '';
}

function readDistance() {
  const value = Number($('#order-form').elements.distance_km.value);
  return Number.isFinite(value) && value >= 0.1 && value <= 50 ? value : null;
}

// Adet veya mesafe değiştikçe Serverless ücret fonksiyonunu (kısa gecikmeyle) yeniden çağırır.
function scheduleFeeUpdate() {
  clearTimeout(customer.feeTimer);
  customer.feeSeq += 1; // uçuştaki eski yanıtları geçersiz kıl
  const subtotal = cartSubtotalCents();
  const distance = readDistance();

  if (!subtotal) {
    customer.fee = { state: 'idle' };
  } else if (distance === null) {
    customer.fee = { state: 'error', message: 'Mesafe 0.1 – 50 km arasında olmalı.' };
  } else {
    customer.fee = { state: 'loading' };
    customer.feeTimer = setTimeout(() => updateFee(subtotal, distance), 250);
  }
  renderFee();
}

async function updateFee(subtotalCents, distance) {
  const seq = customer.feeSeq;
  try {
    const result = await apiFetch('/api/fn/delivery-fee/calculate', {
      method: 'POST',
      auth: false,
      silent: true,
      body: { subtotal: centsToDecimal(subtotalCents), distance_km: distance },
    });
    if (seq !== customer.feeSeq) return;
    customer.fee = { state: 'ok', deliveryFee: result.delivery_fee, rule: result.rule_applied };
  } catch (err) {
    if (seq !== customer.feeSeq) return;
    customer.fee = { state: 'error', message: `Teslimat ücreti hesaplanamadı: ${err.message}` };
  }
  renderFee();
}

// En pahalı ürünle sepeti 5000 TL limitinin hemen üstüne doldurur (PAYMENT_FAILED senaryosu).
function fillLimitTestCart() {
  const candidates = customer.restaurants.filter((r) => r.menu_items?.some((m) => m.is_available));
  const restaurant = candidates.find((r) => r.name === DEMO_RESTAURANT.name) ?? candidates[0];
  if (!restaurant) {
    toast('Test sepeti oluşturulamadı', {
      type: 'error',
      detail: "Menüsü olan restoran yok; önce 'Demo Verisi Hazırla' düğmesine basın.",
    });
    return;
  }
  const item = restaurant.menu_items
    .filter((m) => m.is_available)
    .reduce((best, m) => (Number(m.price) > Number(best.price) ? m : best));
  const qty = Math.floor(PAYMENT_LIMIT_CENTS / toCents(item.price)) + 1;

  customer.cart.restaurant = restaurant;
  customer.cart.lines = new Map([[item.id, { item, qty }]]);
  cartChanged();
  toast('Limit aşımı test sepeti hazır', {
    detail: `${qty} × ${item.name} = ${formatMoney(centsToDecimal(qty * toCents(item.price)))}. `
      + "'Siparişi Oluştur' ile gönderin; ödeme 5000 TL limitini aştığı için reddedilecek.",
  });
  $('#btn-order').focus();
}

async function onOrderSubmit(event) {
  event.preventDefault();
  const { cart } = customer;
  if (!cart.lines.size || customer.ordering) return;

  const form = event.currentTarget;
  const body = {
    restaurant_id: cart.restaurant.id,
    delivery_address: form.elements.delivery_address.value.trim(),
    distance_km: Number(form.elements.distance_km.value),
    items: [...cart.lines.values()].map(({ item, qty }) => ({ menu_item_id: item.id, quantity: qty })),
  };

  const button = $('#btn-order');
  customer.ordering = true;
  renderCart();
  button.textContent = 'Sipariş gönderiliyor…';
  try {
    const created = await apiFetch('/api/v1/orders/', { method: 'POST', body });
    button.textContent = 'Ödeme sonucu bekleniyor…';
    // Ödeme RabbitMQ üzerinden asenkron işlenir: PENDING_PAYMENT değişene kadar kısa polling.
    const order = await waitForOrderSettled(created.id);
    clearCart();
    announceOrderResult(order);
    await Promise.all([loadCustomerOrders(), openOrderModal(order.id)]);
  } finally {
    customer.ordering = false;
    button.textContent = 'Siparişi Oluştur';
    renderCart();
  }
}

function announceOrderResult(order) {
  if (order.status === 'PAYMENT_FAILED') {
    toast(`Sipariş #${order.id}: ödeme reddedildi`, {
      type: 'error',
      detail: order.state_history?.at(-1)?.note || 'PAYMENT_FAILED',
    });
  } else if (order.status === 'PENDING_PAYMENT') {
    toast(`Sipariş #${order.id} oluşturuldu`, {
      detail: 'Ödeme sonucu henüz gelmedi; detay penceresindeki Yenile ile tekrar bakabilirsiniz.',
    });
  } else {
    toast(`Sipariş #${order.id} oluşturuldu`, {
      type: 'success',
      detail: `Ödeme onaylandı → ${ORDER_STATUS[order.status]?.label ?? order.status}`,
    });
  }
}

function loadCustomerOrders() {
  return loadOrdersInto('#customer-orders', {}, 'Henüz siparişiniz yok.');
}

/* =====================================================================
 * Ortak sipariş tablosu (Müşteri, Restoran, Admin)
 * GET /api/v1/orders/ backend'de role göre filtrelenir.
 * ===================================================================== */

// `rowOptions`: sabit seçenekler veya siparişe göre seçenek döndüren fonksiyon.
async function loadOrdersInto(tbodySelector, rowOptions, emptyText) {
  const tbody = $(tbodySelector);
  const colSpan = tbody.closest('table').tHead.rows[0].cells.length;
  let orders;
  try {
    orders = asList(await apiFetch('/api/v1/orders/'));
  } catch (err) {
    tbody.replaceChildren(emptyRow(colSpan, `Siparişler yüklenemedi: ${err.message}`));
    throw err;
  }
  const optionsFor = typeof rowOptions === 'function' ? rowOptions : () => rowOptions;
  tbody.replaceChildren(...(orders.length
    ? orders.map((order) => orderRow(order, optionsFor(order)))
    : [emptyRow(colSpan, emptyText)]));
  return orders;
}

function orderRow(order, { showCustomer = false, actions = null } = {}) {
  const row = el('tr', { tabIndex: 0, title: 'Ayrıntı için tıklayın' }, [
    el('td', {}, el('b', { textContent: `#${order.id}` })),
    showCustomer ? el('td', { textContent: `#${order.customer_id}` }) : null,
    el('td', { textContent: order.restaurant_name }),
    el('td', { textContent: (order.items ?? []).map((i) => `${i.quantity}× ${i.item_name}`).join(', ') }),
    el('td', { className: 'price', textContent: formatMoney(order.total_amount) }),
    el('td', {}, statusBadge(order.status)),
    el('td', { textContent: formatDate(order.created_at) }),
    actions ? el('td', { className: 'actions' }, actions) : null,
  ]);
  row.dataset.orderId = order.id;
  const open = handle(() => openOrderModal(order.id));
  row.addEventListener('click', (event) => {
    if (!event.target.closest('button')) open();
  });
  row.addEventListener('keydown', (event) => {
    if (event.target !== row) return; // satırdaki düğmelerin klavye kullanımı bozulmasın
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      open();
    }
  });
  return row;
}

/* =====================================================================
 * Restoran paneli: gelen siparişler (onay / ret), restoran ve menü yönetimi
 * ===================================================================== */

const restaurantPanel = { restaurants: [] };

function enterRestaurantPanel() {
  handle(loadRestaurantOrders)();
  handle(loadMyRestaurants)();
}

function loadRestaurantOrders() {
  return loadOrdersInto(
    '#restaurant-orders',
    (order) => ({ actions: restaurantOrderActions(order) }),
    'Restoranlarınıza henüz sipariş gelmedi.',
  );
}

function restaurantOrderActions(order) {
  if (order.status !== 'WAITING_RESTAURANT') return el('span', { className: 'muted', textContent: '—' });
  const accept = el('button', { type: 'button', className: 'btn btn-primary btn-sm', textContent: 'Onayla' });
  const reject = el('button', { type: 'button', className: 'btn btn-danger btn-sm', textContent: 'Reddet / Saga İade' });
  accept.addEventListener('click', handle(() => decideOrder(order, 'accept', [accept, reject])));
  reject.addEventListener('click', handle(async () => {
    const proceed = window.confirm(`Sipariş #${order.id} reddedilsin mi?\nMüşterinin ödemesi Saga telafisiyle iade edilecek.`);
    if (proceed) await decideOrder(order, 'reject', [accept, reject]);
  }));
  return [accept, reject];
}

// Onay → PREPARING → (kurye atanır | kurye yok → iade); Ret → REFUNDING → CANCELLED_REFUNDED.
async function decideOrder(order, action, buttons) {
  buttons.forEach((button) => { button.disabled = true; });
  try {
    const updated = await apiFetch(`/api/v1/orders/${order.id}/${action}/`, { method: 'POST' });
    toast(`Sipariş #${order.id} ${action === 'accept' ? 'onaylandı' : 'reddedildi'}`, {
      detail: `${updated.status} · Saga sonucu bekleniyor…`,
    });
    const settled = await waitForOrderSettled(order.id);
    announceOrderStatus(settled);
    await Promise.all([loadRestaurantOrders(), openOrderModal(order.id)]);
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
  }
}

async function loadMyRestaurants() {
  const container = $('#my-restaurants');
  let all;
  try {
    all = asList(await apiFetch('/api/v1/restaurants/', { auth: false }));
  } catch (err) {
    container.replaceChildren(el('p', { className: 'error-text', textContent: `Restoranlar yüklenemedi: ${err.message}` }));
    throw err;
  }
  const userId = Number(session.user?.id);
  restaurantPanel.restaurants = all.filter((r) => Number(r.owner_user_id) === userId);
  renderMyRestaurants();
}

function renderMyRestaurants(selectId) {
  const { restaurants } = restaurantPanel;
  const container = $('#my-restaurants');
  if (!restaurants.length) {
    container.replaceChildren(el('p', { className: 'muted', textContent: 'Henüz restoranınız yok; yandaki formdan ekleyebilirsiniz.' }));
  } else {
    container.replaceChildren(...restaurants.map((r) => el('article', { className: 'restaurant' }, [
      el('header', { className: 'restaurant-head' }, [
        el('h3', { textContent: `${r.name} · #${r.id}` }),
        el('span', { className: 'muted', textContent: r.address }),
      ]),
      r.menu_items?.length
        ? el('ul', { className: 'menu' }, r.menu_items.map((m) => el('li', { className: 'menu-item' }, [
          el('div', {}, [el('b', { textContent: m.name }), m.description ? el('small', { textContent: m.description }) : null]),
          el('span', { className: 'price', textContent: formatMoney(m.price) }),
          m.is_available ? null : el('span', { className: 'muted', textContent: 'Tükendi' }),
        ])))
        : el('p', { className: 'muted restaurant-empty', textContent: 'Menüde ürün yok.' }),
    ])));
  }

  const select = $('#menu-item-form').elements.restaurant_id;
  const keep = selectId ?? select.value;
  select.replaceChildren(...restaurants.map((r) => el('option', { value: String(r.id), textContent: `${r.name} (#${r.id})` })));
  if (restaurants.some((r) => String(r.id) === String(keep))) select.value = String(keep);
  $('#menu-item-form').querySelector('[type=submit]').disabled = !restaurants.length;
}

async function onRestaurantSubmit(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const body = readForm(form);
  await withBusy(form.querySelector('[type=submit]'), async () => {
    const restaurant = await apiFetch('/api/v1/restaurants/', { method: 'POST', body });
    toast('Restoran eklendi', { type: 'success', detail: `#${restaurant.id} ${restaurant.name}` });
    form.reset();
    await loadMyRestaurants();
    renderMyRestaurants(restaurant.id); // yeni restoranı menü formunda seçili getir
  });
}

async function onMenuItemSubmit(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const { restaurant_id: restaurantId, ...body } = readForm(form);
  if (!restaurantId) {
    toast('Önce bir restoran ekleyin', { type: 'error' });
    return;
  }
  await withBusy(form.querySelector('[type=submit]'), async () => {
    const item = await apiFetch(`/api/v1/restaurants/${restaurantId}/menu-items/`, { method: 'POST', body });
    toast('Menü ürünü eklendi', { type: 'success', detail: `${item.name} · ${formatMoney(item.price)}` });
    for (const name of ['name', 'description', 'price']) form.elements[name].value = '';
    await loadMyRestaurants();
  });
}

/* =====================================================================
 * Kurye paneli: profil / müsaitlik ve teslimatlar
 * ===================================================================== */

const courierPanel = { profile: null };

function enterCourierPanel() {
  courierPanel.profile = null;
  $('#courier-profile-view').hidden = true; // profil yüklenene kadar ikisini de gizle
  $('#courier-create-form').hidden = true;
  handle(loadCourierProfile)();
  handle(loadDeliveries)();
}

function updateCourierStatus(courierId, status) {
  return apiFetch(`/api/v1/couriers/${courierId}/status/`, { method: 'PATCH', body: { status } });
}

async function loadCourierProfile() {
  const profiles = asList(await apiFetch('/api/v1/couriers/'));
  courierPanel.profile = profiles[0] ?? null;
  renderCourierProfile();
}

function renderCourierProfile() {
  const { profile } = courierPanel;
  $('#courier-profile-view').hidden = !profile;
  $('#courier-create-form').hidden = Boolean(profile);

  if (!profile) {
    const nameInput = $('#courier-create-form').elements.full_name;
    if (!nameInput.value) nameInput.value = session.user?.full_name ?? '';
    return;
  }
  $('#courier-profile-kv').replaceWith(Object.assign(kvList([
    ['Kurye ID', `#${profile.id}`],
    ['Ad Soyad', profile.full_name],
    ['Araç', profile.vehicle_type],
    ['Durum', statusBadge(profile.status, { map: COURIER_STATUS, showCode: true })],
    ['Güncellenme', formatDate(profile.updated_at)],
  ]), { id: 'courier-profile-kv' }));

  const busy = profile.status === 'BUSY';
  $('#btn-courier-available').disabled = busy || profile.status === 'AVAILABLE';
  $('#btn-courier-offline').disabled = busy || profile.status === 'OFFLINE';
  $('#courier-busy-hint').hidden = !busy;
}

async function setOwnCourierStatus(status) {
  const { profile } = courierPanel;
  if (!profile) return;
  $('#btn-courier-available').disabled = true;
  $('#btn-courier-offline').disabled = true;
  try {
    courierPanel.profile = await updateCourierStatus(profile.id, status);
    toast(`Durumunuz: ${COURIER_STATUS[status].label}`, { type: 'success', detail: status });
  } finally {
    renderCourierProfile();
  }
}

async function onCourierCreateSubmit(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const body = readForm(form);
  await withBusy(form.querySelector('[type=submit]'), async () => {
    courierPanel.profile = await apiFetch('/api/v1/couriers/', { method: 'POST', body });
    toast('Kurye profili oluşturuldu', { type: 'success', detail: `#${courierPanel.profile.id} · ${courierPanel.profile.status}` });
    renderCourierProfile();
  });
}

async function loadDeliveries() {
  const tbody = $('#courier-deliveries');
  let deliveries;
  try {
    deliveries = asList(await apiFetch('/api/v1/deliveries/'));
  } catch (err) {
    tbody.replaceChildren(emptyRow(7, `Teslimatlar yüklenemedi: ${err.message}`));
    throw err;
  }
  tbody.replaceChildren(...(deliveries.length ? deliveries.map(deliveryRow) : [emptyRow(7, 'Size atanmış teslimat yok.')]));
}

function deliveryRow(delivery) {
  const orderButton = el('button', {
    type: 'button',
    className: 'btn btn-ghost btn-sm',
    textContent: `#${delivery.order_id}`,
    title: 'Sipariş detayını aç',
  });
  orderButton.addEventListener('click', handle(() => openOrderModal(delivery.order_id)));

  const action = DELIVERY_ACTIONS[delivery.status];
  let actionCell = el('span', { className: 'muted', textContent: '—' });
  if (action) {
    actionCell = el('button', { type: 'button', className: 'btn btn-primary btn-sm', textContent: action.label });
    actionCell.addEventListener('click', handle(() => runDeliveryAction(delivery, action, actionCell)));
  }

  const time = (iso) => (iso ? new Date(iso).toLocaleTimeString('tr-TR') : null);
  return el('tr', {}, [
    el('td', {}, el('b', { textContent: `#${delivery.id}` })),
    el('td', {}, orderButton),
    el('td', { textContent: delivery.restaurant_name }),
    el('td', { textContent: delivery.delivery_address }),
    el('td', {}, statusBadge(delivery.status, { map: DELIVERY_STATUS, showCode: true })),
    el('td', { className: 'times' }, [
      el('span', { textContent: `Atandı: ${time(delivery.assigned_at)}` }),
      delivery.picked_up_at ? el('span', { textContent: `Alındı: ${time(delivery.picked_up_at)}` }) : null,
      delivery.delivered_at ? el('span', { textContent: `Teslim: ${time(delivery.delivered_at)}` }) : null,
    ]),
    el('td', { className: 'actions' }, actionCell),
  ]);
}

// Pickup/deliver sonrası sipariş durumu RabbitMQ ile güncellenir: hedef duruma kadar kısa polling.
async function runDeliveryAction(delivery, action, button) {
  button.disabled = true;
  try {
    await apiFetch(`/api/v1/deliveries/${delivery.id}/${action.path}/`, { method: 'POST' });
    const order = await waitForOrder(delivery.order_id, (o) => o.status === action.orderTarget);
    await Promise.all([loadCourierProfile(), loadDeliveries()]);
    const reached = order.status === action.orderTarget;
    const courierStatus = courierPanel.profile?.status;
    toast(`Sipariş #${order.id} → ${ORDER_STATUS[order.status]?.label ?? order.status}`, {
      type: reached ? 'success' : 'info',
      detail: reached
        ? `Kurye durumunuz: ${COURIER_STATUS[courierStatus]?.label ?? courierStatus} (${courierStatus})`
        : 'Sipariş durumu henüz güncellenmedi; detaydan Yenile ile bakabilirsiniz.',
    });
  } finally {
    button.disabled = false;
  }
}

/* =====================================================================
 * Admin paneli: hesap oluşturma ve sekmeler (siparişler, ödemeler, kuryeler)
 * ===================================================================== */

const ADMIN_TABS = {
  orders: () => loadOrdersInto('#admin-orders', { showCustomer: true }, 'Sistemde sipariş yok.'),
  payments: loadAdminPayments,
  couriers: loadAdminCouriers,
};
const adminPanel = { tab: 'orders' };

function enterAdminPanel() {
  selectAdminTab(adminPanel.tab);
}

function selectAdminTab(tab) {
  adminPanel.tab = tab;
  document.querySelectorAll('#admin-panel .tab').forEach((button) => {
    const active = button.dataset.tab === tab;
    button.classList.toggle('active', active);
    button.setAttribute('aria-selected', String(active));
  });
  document.querySelectorAll('#admin-panel .tab-panel').forEach((panel) => {
    panel.hidden = panel.dataset.panel !== tab;
  });
  handle(ADMIN_TABS[tab])();
}

async function onAdminUserSubmit(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const body = readForm(form);
  await withBusy(form.querySelector('[type=submit]'), async () => {
    const user = await apiFetch('/api/v1/auth/admin/users/', { method: 'POST', body });
    const courierNote = user.role === 'COURIER' ? '\nKurye, ilk girişinde panelinden kurye profilini oluşturabilir.' : '';
    toast('Hesap oluşturuldu', { type: 'success', detail: `#${user.id} ${user.email} (${user.role})${courierNote}` });
    form.reset();
  });
}

async function loadAdminPayments() {
  const tbody = $('#admin-payments');
  let payments;
  try {
    payments = asList(await apiFetch('/api/v1/payments/'));
  } catch (err) {
    tbody.replaceChildren(emptyRow(8, `Ödemeler yüklenemedi: ${err.message}`));
    throw err;
  }
  tbody.replaceChildren(...(payments.length ? payments.map(paymentRow) : [emptyRow(8, 'Ödeme kaydı yok.')]));
}

function paymentRow(payment) {
  const openButton = el('button', { type: 'button', className: 'btn btn-ghost btn-sm', textContent: 'Siparişi Aç' });
  openButton.addEventListener('click', handle(() => openOrderModal(payment.order_id)));
  const reasons = [
    payment.failure_reason ? ['Hata', payment.failure_reason] : null,
    payment.refund_reason ? ['İade', payment.refund_reason] : null,
  ].filter(Boolean);
  return el('tr', {}, [
    el('td', {}, el('b', { textContent: `#${payment.id}` })),
    el('td', { textContent: `#${payment.order_id}` }),
    el('td', { textContent: `#${payment.customer_id}` }),
    el('td', { className: 'price', textContent: formatMoney(payment.amount) }),
    el('td', {}, statusBadge(payment.status, { map: PAYMENT_STATUS, showCode: true })),
    el('td', { className: 'reason' }, reasons.length
      ? reasons.map(([kind, text]) => el('small', { textContent: `${kind}: ${text}` }))
      : el('span', { className: 'muted', textContent: '—' })),
    el('td', { textContent: formatDate(payment.created_at) }),
    el('td', { className: 'actions' }, openButton),
  ]);
}

async function loadAdminCouriers() {
  const tbody = $('#admin-couriers');
  let couriers;
  try {
    couriers = asList(await apiFetch('/api/v1/couriers/'));
  } catch (err) {
    tbody.replaceChildren(emptyRow(7, `Kuryeler yüklenemedi: ${err.message}`));
    throw err;
  }
  tbody.replaceChildren(...(couriers.length ? couriers.map(adminCourierRow) : [emptyRow(7, 'Kayıtlı kurye yok.')]));
}

function adminCourierRow(courier) {
  const busy = courier.status === 'BUSY';
  const busyTitle = busy ? 'Teslimattaki kuryenin durumu değiştirilemez' : '';
  const makeButton = (status, label) => {
    const button = el('button', {
      type: 'button',
      className: 'btn btn-ghost btn-sm',
      textContent: label,
      title: busyTitle,
      disabled: busy || courier.status === status,
    });
    button.addEventListener('click', handle(async () => {
      button.disabled = true;
      try {
        await updateCourierStatus(courier.id, status);
        toast(`Kurye #${courier.id} → ${COURIER_STATUS[status].label}`, { type: 'success', detail: `${courier.full_name} · ${status}` });
      } finally {
        await loadAdminCouriers();
      }
    }));
    return button;
  };
  return el('tr', {}, [
    el('td', {}, el('b', { textContent: `#${courier.id}` })),
    el('td', { textContent: `#${courier.user_id}` }),
    el('td', { textContent: courier.full_name }),
    el('td', { textContent: courier.vehicle_type }),
    el('td', {}, statusBadge(courier.status, { map: COURIER_STATUS, showCode: true })),
    el('td', { textContent: formatDate(courier.updated_at) }),
    el('td', { className: 'actions' }, [makeButton('AVAILABLE', 'Müsait Yap'), makeButton('OFFLINE', 'Çevrimdışı Yap')]),
  ]);
}

/* =====================================================================
 * Ortak Sipariş Detay Modalı (v1 + v2 + ödeme, Saga tarihçesi)
 * ===================================================================== */

const orderModal = { orderId: null, seq: 0, returnFocus: null };

async function openOrderModal(orderId) {
  const overlay = $('#order-modal');
  if (overlay.hidden) orderModal.returnFocus = document.activeElement;
  orderModal.orderId = orderId;
  overlay.hidden = false;
  document.body.classList.add('modal-open');
  $('#order-modal-title').textContent = `Sipariş #${orderId}`;
  $('#btn-modal-close').focus();
  await loadOrderModal();
}

function closeOrderModal() {
  const overlay = $('#order-modal');
  if (overlay.hidden) return;
  overlay.hidden = true;
  document.body.classList.remove('modal-open');
  orderModal.orderId = null;
  orderModal.seq += 1; // uçuştaki yüklemeleri geçersiz kıl
  orderModal.returnFocus?.focus?.();
}

async function loadOrderModal() {
  const orderId = orderModal.orderId;
  if (orderId === null) return;
  const seq = ++orderModal.seq;
  const body = $('#order-modal-body');
  body.replaceChildren(el('p', { className: 'muted', textContent: 'Yükleniyor…' }));
  $('#order-modal-status').replaceChildren();

  // v1, v2 ve ödeme kaydı aynı anda istenir.
  const paymentRequest = apiFetch(`/api/v1/payments/by-order/${orderId}/`, { silent: true })
    .then((payment) => ({ payment }), (error) => ({ error }));
  let v1;
  let v2;
  try {
    [v1, v2] = await Promise.all([
      apiFetch(`/api/v1/orders/${orderId}/`),
      apiFetch(`/api/v2/orders/${orderId}/`),
    ]);
  } catch (err) {
    if (seq === orderModal.seq) {
      body.replaceChildren(el('p', { className: 'error-text', textContent: `Sipariş yüklenemedi: ${err.message}` }));
    }
    throw err;
  }
  const paymentResult = await paymentRequest;
  if (seq !== orderModal.seq) return;

  $('#order-modal-status').replaceChildren(statusBadge(v2.status, { showCode: true }));
  body.replaceChildren(...[
    sagaBanner(v2, paymentResult.payment),
    el('div', { className: 'modal-grid' }, [orderSummarySection(v2), paymentSection(orderId, paymentResult)]),
    timelineSection(v2.state_history ?? []),
    compareSection(orderId, v1, v2),
  ].filter(Boolean));
}

function sagaBanner(order, payment) {
  const banner = SAGA_BANNERS[order.status];
  if (!banner) return null;
  const reason = payment?.failure_reason || payment?.refund_reason;
  return el('div', { className: `saga-banner tone-${ORDER_STATUS[order.status].tone}` }, [
    el('strong', { textContent: banner.title }),
    el('span', { textContent: banner.text }),
    reason ? el('div', { textContent: `Neden: ${reason}` }) : null,
  ]);
}

function orderSummarySection(order) {
  return el('section', { className: 'modal-section box' }, [
    el('h3', { textContent: 'Sipariş Özeti' }),
    kvList([
      ['Restoran', order.restaurant_name],
      ['Teslimat adresi', order.delivery_address],
      ['Ara toplam', formatMoney(order.subtotal)],
      ['Teslimat ücreti', formatMoney(order.delivery_fee)],
      ['Toplam', formatMoney(order.total_amount)],
      ['Ödeme ID', order.payment_id ?? '—'],
      ['Kurye (user) ID', order.courier_id ?? '—'],
      ['Oluşturulma', formatDate(order.created_at)],
      ['Güncellenme', formatDate(order.updated_at)],
    ]),
    el('table', { className: 'table table-compact items-table' }, [
      el('thead', {}, el('tr', {}, ['Ürün', 'Adet', 'Birim', 'Tutar'].map((h) => el('th', { textContent: h })))),
      el('tbody', {}, (order.items ?? []).map((i) => el('tr', {}, [
        el('td', { textContent: i.item_name }),
        el('td', { textContent: String(i.quantity) }),
        el('td', { className: 'price', textContent: formatMoney(i.unit_price) }),
        el('td', { className: 'price', textContent: formatMoney(centsToDecimal(toCents(i.unit_price) * i.quantity)) }),
      ]))),
    ]),
  ]);
}

function paymentSection(orderId, { payment, error }) {
  const section = el('section', { className: 'modal-section box' }, el('h3', { textContent: 'Ödeme / İade Kaydı' }));
  if (payment) {
    section.append(kvList([
      ['Ödeme ID', `#${payment.id}`],
      ['Tutar', formatMoney(payment.amount)],
      ['Durum', statusBadge(payment.status, { map: PAYMENT_STATUS, showCode: true })],
      payment.failure_reason ? ['Hata nedeni', payment.failure_reason] : null,
      payment.refund_reason ? ['İade nedeni', payment.refund_reason] : null,
      ['Oluşturulma', formatDate(payment.created_at)],
      ['Güncellenme', formatDate(payment.updated_at)],
    ].filter(Boolean)));
  } else {
    let message = `Ödeme kaydı alınamadı: ${error?.message}`;
    if (error?.status === 404) message = 'Bu sipariş için henüz ödeme kaydı yok (ödeme işleniyor olabilir).';
    if (error?.status === 403) message = 'Bu rol, bu siparişin ödeme kaydını görüntüleyemez.';
    section.append(el('p', { className: 'muted', textContent: message }));
  }
  section.append(el('p', { className: 'hint mono', textContent: `GET /api/v1/payments/by-order/${orderId}/` }));
  return section;
}

function timelineSection(history) {
  const items = history.map((entry, index) => {
    const meta = ORDER_STATUS[entry.to_status] ?? { tone: 'neutral' };
    const previous = history[index - 1];
    const delta = previous ? new Date(entry.created_at) - new Date(previous.created_at) : null;
    return el('li', { className: `tl-item tl-${meta.tone}${meta.saga ? ' saga' : ''}` }, [
      el('div', { className: 'tl-time', title: formatDate(entry.created_at) }, [
        formatTimeMs(entry.created_at),
        el('small', { textContent: delta === null ? 'başlangıç' : `+${formatDuration(delta)}` }),
      ]),
      el('div', {}, [
        el('div', { className: 'tl-flow' }, [
          entry.from_status
            ? statusBadge(entry.from_status, { showCode: true })
            : el('span', { className: 'muted', textContent: 'yeni sipariş' }),
          el('span', { className: 'muted', textContent: '→' }),
          statusBadge(entry.to_status, { showCode: true }),
          meta.saga ? el('span', { className: 'saga-tag', textContent: meta.saga }) : null,
        ]),
        entry.note ? el('div', { className: 'tl-note', textContent: entry.note }) : null,
      ]),
    ]);
  });
  return el('section', { className: 'modal-section' }, [
    el('h3', { textContent: 'Saga Durum Tarihçesi (v2 · state_history)' }),
    items.length
      ? el('ol', { className: 'timeline' }, items)
      : el('p', { className: 'muted', textContent: 'Tarihçe kaydı yok.' }),
  ]);
}

function compareSection(orderId, v1, v2) {
  const v1Keys = new Set(Object.keys(v1));
  const added = Object.keys(v2).filter((key) => !v1Keys.has(key));
  return el('section', { className: 'modal-section' }, [
    el('h3', { textContent: 'v1 / v2 Yanıt Karşılaştırması' }),
    el('p', { className: 'hint' }, [
      "v2'de eklenen alanlar (yeşil): ",
      el('span', { className: 'mono', textContent: added.join(', ') || '—' }),
    ]),
    el('div', { className: 'compare' }, [
      el('div', { className: 'compare-col' }, [el('h4', { textContent: `GET /api/v1/orders/${orderId}/` }), jsonView(v1)]),
      el('div', { className: 'compare-col' }, [el('h4', { textContent: `GET /api/v2/orders/${orderId}/` }), jsonView(v2, new Set(added))]),
    ]),
  ]);
}

// Üst düzey alanları satır satır basar; `highlight` içindeki alanları vurgular.
function jsonView(obj, highlight = new Set()) {
  const keys = Object.keys(obj);
  const lines = keys.map((key, index) => {
    const value = JSON.stringify(obj[key], null, 2).replace(/\n/g, '\n  ');
    const comma = index < keys.length - 1 ? ',' : '';
    return el('span', {
      className: `json-line${highlight.has(key) ? ' added' : ''}`,
      textContent: `  ${JSON.stringify(key)}: ${value}${comma}`,
    });
  });
  return el('pre', { className: 'json' }, [
    el('span', { className: 'json-line', textContent: '{' }),
    ...lines,
    el('span', { className: 'json-line', textContent: '}' }),
  ]);
}

/* =====================================================================
 * Başlangıç
 * ===================================================================== */

function init() {
  // Oturum ve demo
  $('#login-form').addEventListener('submit', handle(onLoginSubmit));
  $('#register-form').addEventListener('submit', handle(onRegisterSubmit));
  document.querySelectorAll('.btn-role').forEach((b) => b.addEventListener('click', handle(quickLogin)));
  $('#btn-seed').addEventListener('click', handle(seedDemoData));
  $('#btn-seed-close').addEventListener('click', () => { $('#seed-panel').hidden = true; });
  $('#btn-logout').addEventListener('click', logout);
  $('#btn-me').addEventListener('click', handle(refreshProfile));

  // Müşteri paneli
  $('#btn-restaurants-refresh').addEventListener('click', handle(loadRestaurants));
  $('#btn-orders-refresh').addEventListener('click', handle(loadCustomerOrders));
  $('#btn-cart-clear').addEventListener('click', clearCart);
  $('#btn-limit-test').addEventListener('click', fillLimitTestCart);
  $('#order-form').addEventListener('submit', handle(onOrderSubmit));
  $('#order-form').elements.distance_km.addEventListener('input', scheduleFeeUpdate);

  // Restoran paneli
  $('#btn-restaurant-orders-refresh').addEventListener('click', handle(loadRestaurantOrders));
  $('#btn-my-restaurants-refresh').addEventListener('click', handle(loadMyRestaurants));
  $('#restaurant-form').addEventListener('submit', handle(onRestaurantSubmit));
  $('#menu-item-form').addEventListener('submit', handle(onMenuItemSubmit));

  // Kurye paneli
  $('#btn-courier-refresh').addEventListener('click', handle(() => Promise.all([loadCourierProfile(), loadDeliveries()])));
  $('#btn-deliveries-refresh').addEventListener('click', handle(loadDeliveries));
  $('#btn-courier-available').addEventListener('click', handle(() => setOwnCourierStatus('AVAILABLE')));
  $('#btn-courier-offline').addEventListener('click', handle(() => setOwnCourierStatus('OFFLINE')));
  $('#courier-create-form').addEventListener('submit', handle(onCourierCreateSubmit));

  // Admin paneli
  $('#admin-user-form').addEventListener('submit', handle(onAdminUserSubmit));
  document.querySelectorAll('#admin-panel .tab').forEach((tab) => {
    tab.addEventListener('click', () => selectAdminTab(tab.dataset.tab));
  });
  $('#btn-admin-refresh').addEventListener('click', handle(() => ADMIN_TABS[adminPanel.tab]()));

  // Sipariş detay modalı
  $('#btn-modal-close').addEventListener('click', closeOrderModal);
  $('#btn-modal-refresh').addEventListener('click', handle(loadOrderModal));
  $('#order-modal').addEventListener('click', (event) => {
    if (event.target === event.currentTarget) closeOrderModal();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeOrderModal();
  });

  // İstek izleyici
  $('#btn-monitor-clear').addEventListener('click', () => { requestLog.length = 0; renderMonitor(); });
  $('#btn-monitor-toggle').addEventListener('click', toggleMonitor);

  renderDemoAccounts();
  renderMonitor();
  renderSession();

  // Kayıtlı token hâlâ geçerli mi? (401 gelirse apiFetch oturumu kapatır.)
  if (session.token) handle(refreshProfile)();
}

init();
