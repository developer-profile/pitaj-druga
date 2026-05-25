# Private AI Assistant — Full Stack Guide

## Architecture Overview

```
[User Browser / Flutter App]
         │
         ▼
[Hetzner VPS — Nginx + Frontend only]
         │  HTTPS API calls
         ▼
[Home Server — Intel i5-10400, 32GB DDR4, SSD]
  └── Ollama (serves Mistral via REST API)
  └── Exposed via public IP or tunnel
```

Your home server runs the LLM. Hetzner VPS serves only the web frontend and Flutter web build. The frontend calls the home server API directly (or via a reverse proxy on Hetzner for CORS/SSL handling).

---

## Part 1 — Home Server Setup (LLM Backend)

### 1.1 Install Ollama

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

### 1.2 Pull Mistral model

```bash
ollama pull mistral
# or for better quality on your RAM:
ollama pull mistral:7b-instruct
```

### 1.3 Configure Ollama to listen on all interfaces

By default Ollama binds to `127.0.0.1:11434`. Change it:

```bash
# /etc/systemd/system/ollama.service.d/override.conf
mkdir -p /etc/systemd/system/ollama.service.d
cat > /etc/systemd/system/ollama.service.d/override.conf << EOF
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
EOF

systemctl daemon-reload
systemctl restart ollama
```

### 1.4 Router / Firewall

- Forward port `11434` (TCP) on your home router to the home server's local IP.
- Note your home public IP (or use a DDNS service like `duckdns.org` for a stable hostname).
- On the server firewall allow the Hetzner VPS IP only:

```bash
ufw allow from <HETZNER_VPS_IP> to any port 11434
ufw deny 11434
```

### 1.5 Verify from Hetzner VPS

```bash
curl http://<HOME_SERVER_IP>:11434/api/tags
```

Should return JSON with available models.

---

## Part 2 — Hetzner VPS Setup (Frontend + API Proxy)

The VPS acts as a secure HTTPS entry point. It proxies `/api/` calls to your home server so the frontend never exposes the home IP to the browser.

### 2.1 Nginx config for drug.rs

```nginx
# /etc/nginx/sites-available/drug.rs
server {
    server_name drug.rs www.drug.rs;

    # Serve Flutter web build
    root /var/www/drug.rs;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
    }

    # Proxy AI API calls to home server
    location /api/ {
        proxy_pass http://<HOME_SERVER_IP>:11434/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 120s;
        proxy_buffering off;  # important for streaming responses
    }

    listen 443 ssl;
    ssl_certificate /etc/letsencrypt/live/drug.rs/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/drug.rs/privkey.pem;
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;
}

server {
    listen 80;
    server_name drug.rs www.drug.rs;
    return 301 https://$host$request_uri;
}
```

```bash
ln -sf /etc/nginx/sites-available/drug.rs /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx
```

### 2.2 Deploy Flutter web build

```bash
# On your dev machine after flutter build web
rsync -avz build/web/ root@<HETZNER_VPS_IP>:/var/www/drug.rs/
```

---

## Part 3 — Flutter Project

### 3.1 Project structure

```
ai_assistant/
├── lib/
│   ├── main.dart
│   ├── chat_screen.dart
│   └── ollama_service.dart
├── pubspec.yaml
```

### 3.2 pubspec.yaml dependencies

```yaml
dependencies:
  flutter:
    sdk: flutter
  http: ^1.2.0
  flutter_markdown: ^0.7.3
```

### 3.3 ollama_service.dart

```dart
import 'dart:async';
import 'dart:convert';
import 'package:http/http.dart' as http;

class OllamaService {
  // On web/mobile: use the Hetzner VPS proxy URL
  // On local dev: use http://localhost:11434
  static const String _baseUrl = 'https://drug.rs/api';

  static Stream<String> chat(List<Map<String, String>> messages) async* {
    final request = http.Request(
      'POST',
      Uri.parse('$_baseUrl/api/chat'),
    );
    request.headers['Content-Type'] = 'application/json';
    request.body = jsonEncode({
      'model': 'mistral',
      'messages': messages,
      'stream': true,
    });

    final response = await request.send();
    await for (final chunk in response.stream.transform(utf8.decoder)) {
      for (final line in chunk.split('\n')) {
        if (line.trim().isEmpty) continue;
        try {
          final data = jsonDecode(line);
          final content = data['message']?['content'];
          if (content != null && content.isNotEmpty) yield content;
        } catch (_) {}
      }
    }
  }
}
```

### 3.4 chat_screen.dart

```dart
import 'package:flutter/material.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'ollama_service.dart';

class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key});
  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final _controller = TextEditingController();
  final _messages = <Map<String, String>>[];
  String _streamBuffer = '';
  bool _loading = false;

  Future<void> _send() async {
    final text = _controller.text.trim();
    if (text.isEmpty) return;
    _controller.clear();
    setState(() {
      _messages.add({'role': 'user', 'content': text});
      _streamBuffer = '';
      _loading = true;
    });

    final stream = OllamaService.chat(List.from(_messages));
    await for (final chunk in stream) {
      setState(() => _streamBuffer += chunk);
    }
    setState(() {
      _messages.add({'role': 'assistant', 'content': _streamBuffer});
      _streamBuffer = '';
      _loading = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    final allMessages = [
      ..._messages,
      if (_loading) {'role': 'assistant', 'content': _streamBuffer},
    ];
    return Scaffold(
      appBar: AppBar(title: const Text('AI Assistant')),
      body: Column(
        children: [
          Expanded(
            child: ListView.builder(
              padding: const EdgeInsets.all(12),
              itemCount: allMessages.length,
              itemBuilder: (_, i) {
                final msg = allMessages[i];
                final isUser = msg['role'] == 'user';
                return Align(
                  alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
                  child: Container(
                    margin: const EdgeInsets.symmetric(vertical: 4),
                    padding: const EdgeInsets.all(12),
                    constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.75),
                    decoration: BoxDecoration(
                      color: isUser ? Colors.blue[100] : Colors.grey[200],
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: MarkdownBody(data: msg['content'] ?? ''),
                  ),
                );
              },
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(8),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _controller,
                    onSubmitted: (_) => _send(),
                    decoration: const InputDecoration(
                      hintText: 'Ask anything...',
                      border: OutlineInputBorder(),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                IconButton(
                  icon: _loading
                      ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.send),
                  onPressed: _loading ? null : _send,
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
```

### 3.5 main.dart

```dart
import 'package:flutter/material.dart';
import 'chat_screen.dart';

void main() => runApp(const MyApp());

class MyApp extends StatelessWidget {
  const MyApp({super.key});
  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'AI Assistant',
      theme: ThemeData(colorSchemeSeed: Colors.blue, useMaterial3: true),
      home: const ChatScreen(),
    );
  }
}
```

### 3.6 Build and deploy web

```bash
flutter build web --release
rsync -avz build/web/ root@<HETZNER_VPS_IP>:/var/www/drug.rs/
```

### 3.7 Build Android APK

```bash
flutter build apk --release
# APK at: build/app/outputs/flutter-apk/app-release.apk
```

---

## Part 4 — Hardware Expectations (i5-10400, 32GB DDR4)

| Model | RAM Usage | Tokens/sec (CPU) |
|---|---|---|
| mistral:7b (Q4) | ~5 GB | ~8–12 t/s |
| mistral:7b (Q8) | ~9 GB | ~4–6 t/s |
| mistral:7b-instruct (Q4) | ~5 GB | ~8–12 t/s |

The i5-10400 has no GPU. All inference runs on CPU. Q4 quantization is the best balance of speed and quality for your setup. Responses will feel slightly slow (~5–15 seconds for first token) but fully functional.

---

## Part 5 — Security Checklist

- [ ] Home server firewall: only allow Hetzner VPS IP on port 11434
- [ ] Nginx proxy on Hetzner: add HTTP Basic Auth or JWT if the site is public
- [ ] Use HTTPS everywhere (Certbot on Hetzner VPS)
- [ ] Do not expose Ollama port directly to the internet
- [ ] Consider Cloudflare Tunnel as alternative to port forwarding (no open ports at home)

### Optional: Cloudflare Tunnel (no port forwarding needed)

```bash
# On home server
curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared
chmod +x /usr/local/bin/cloudflared
cloudflared tunnel login
cloudflared tunnel create ollama-home
cloudflared tunnel route dns ollama-home ollama.yourdomain.com
cloudflared tunnel run ollama-home
```

Then in Nginx on Hetzner replace `http://<HOME_SERVER_IP>:11434` with `https://ollama.yourdomain.com`.

---

## Part 6 — Quick Start Checklist

```
Home server:
  [ ] Install Ollama
  [ ] Pull mistral model
  [ ] Set OLLAMA_HOST=0.0.0.0:11434
  [ ] Open port 11434 on router (or set up Cloudflare Tunnel)
  [ ] Restrict firewall to Hetzner VPS IP only

Hetzner VPS:
  [ ] Create /var/www/drug.rs directory
  [ ] Add nginx config with /api/ proxy to home server
  [ ] Reload nginx
  [ ] Certbot SSL for drug.rs

Flutter:
  [ ] Set _baseUrl to https://drug.rs/api in ollama_service.dart
  [ ] flutter build web && rsync to VPS
  [ ] flutter build apk for mobile
```
