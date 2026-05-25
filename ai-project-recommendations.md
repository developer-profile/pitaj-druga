Great project! Let me give you a comprehensive architecture and preparation guide.

## Architecture OverviewHere's a complete breakdown of everything you need to prepare.

---

## Home server setup (model API)

**Hardware assessment for your i5-10400 + 32 GB DDR4:**
- You have no dedicated GPU, so everything runs on CPU. This limits you to quantized models only.
- Realistically usable models: Mistral 7B Q4_K_M (~4.4 GB), Phi-3 Mini 3.8B Q4 (~2.3 GB), Llama 3.1 8B Q4_K_M (~4.7 GB).
- Expect 3–8 tokens/second — slow but functional for a personal assistant.

**Step 1 — Install Ollama (easiest path):**
```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull mistral        # or: phi3, llama3.1
ollama serve               # starts on http://localhost:11434
```
Ollama exposes an OpenAI-compatible API at `/v1/chat/completions` out of the box.

**Step 2 — Expose it securely via WireGuard or Tailscale** (never expose it raw to the internet):
```bash
# Tailscale is the zero-config option
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```
Your home server gets a stable Tailscale IP (e.g. `100.x.x.x`) reachable from your Hetzner VPS without opening any ports.

---

## Hetzner VPS setup (frontend + gateway)

A **CX21** (2 vCPU, 4 GB RAM, ~€5/mo) is sufficient since you're only serving static files and proxying API calls.

**Stack:**
- **Nginx** — serves Flutter web build + reverse proxies `/api/*` to your home server
- **Certbot** — free TLS via Let's Encrypt
- **Optional: lightweight FastAPI gateway** — adds JWT auth, rate limiting, and hides your home IP

**Nginx config skeleton:**
```nginx
server {
    listen 443 ssl;
    server_name yourdomain.com;

    # Flutter web
    root /var/www/flutter_app;
    index index.html;
    location / { try_files $uri $uri/ /index.html; }

    # Proxy AI API to home server via Tailscale
    location /api/ {
        proxy_pass http://100.x.x.x:11434/;
        proxy_set_header Authorization "Bearer $http_authorization";
    }
}
```

---

## Flutter app

Your Flutter project targets three outputs: **iOS, Android, Web**.

**Key packages:**
```yaml
dependencies:
  http: ^1.2.0           # or dio
  flutter_secure_storage: # store JWT token
  flutter_markdown: ^0.7  # render model output
  shared_preferences:     # settings persistence
```

**API client** — point to your Hetzner domain, use OpenAI-compatible format:
```dart
final response = await http.post(
  Uri.parse('https://yourdomain.com/api/v1/chat/completions'),
  headers: {'Authorization': 'Bearer $token', 'Content-Type': 'application/json'},
  body: jsonEncode({
    'model': 'mistral',
    'messages': conversationHistory,
    'stream': true,  // for streaming responses
  }),
);
```

Use SSE (Server-Sent Events) for streaming to get token-by-token output instead of waiting for the full response.

---

## Security essentials

| Layer | What to do |
|---|---|
| Home server | Never expose port 11434 publicly. Only via Tailscale/WireGuard |
| VPS Nginx | Rate limit `/api/` endpoint, add `auth_request` or JWT check |
| App | Store tokens in `flutter_secure_storage`, not SharedPreferences |
| Domain | HTTPS everywhere via Let's Encrypt |
| API key | Generate a static bearer token just for your app to authenticate to the gateway |

---

## Preparation checklist

1. **Home server**: Install Ollama, pull a model, verify it responds at `localhost:11434`
2. **Tunnel**: Set up Tailscale on both home server and Hetzner VPS, confirm connectivity
3. **Domain**: Register a domain, point A record to Hetzner VPS IP
4. **VPS**: Install Nginx + Certbot, configure reverse proxy to Tailscale IP
5. **Flutter**: Build for web (`flutter build web`), deploy `/build/web` to `/var/www/`
6. **Auth**: Add a simple bearer token check in Nginx or a thin FastAPI middleware
7. **Test**: Mobile → Hetzner → Tailscale → Home server → Model → back

The Tailscale tunnel is the key piece that makes this secure without VPN complexity — it handles NAT traversal automatically so your home server doesn't need a static IP or open ports.