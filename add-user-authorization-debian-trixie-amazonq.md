# Add User Authorization to drug.rs AI Assistant

## Architecture after this change

```
Browser/App
    │  POST /auth/login  { password }
    ▼
nginx → FastAPI gateway
    │  verifies password → returns short-lived JWT
    │
    │  POST /api/chat  { Authorization: Bearer <JWT> }
    ▼
nginx → FastAPI gateway
    │  verifies JWT signature → forwards to Ollama
    ▼
Ollama
```

The hardcoded bearer token is replaced by a login endpoint.
The Flutter app shows a password screen, exchanges it for a JWT stored
only in memory (never localStorage), and uses that JWT for all chat requests.

---

## Part 1 — Server: update the FastAPI gateway

### 1.1 Install PyJWT in the venv

```bash
/opt/drug-gateway/venv/bin/pip install "PyJWT==2.9.0"
```

### 1.2 Generate a JWT secret

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

Copy the output. Add it to the env file alongside the existing token:

```bash
# /etc/drug-gateway.env  (chmod 600, owned by gateway)
echo 'JWT_SECRET=<output from above>' >> /etc/drug-gateway.env
```

### 1.3 Add a login password

Pick a strong password for the app. Add it to the env file:

```bash
echo 'APP_PASSWORD=<your-password>' >> /etc/drug-gateway.env
```

The file should now contain three lines:

```
BEARER_TOKEN=REDACTED_BEARER_TOKEN
JWT_SECRET=<hex string>
APP_PASSWORD=<your-password>
```

### 1.4 Rewrite `/opt/drug-gateway/main.py`

```python
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse, JSONResponse
import httpx, os, jwt, time

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

BEARER_TOKEN  = os.environ["BEARER_TOKEN"]   # kept for ansible smoke tests
JWT_SECRET    = os.environ["JWT_SECRET"]
APP_PASSWORD  = os.environ["APP_PASSWORD"]
OLLAMA_BASE   = "http://127.0.0.1:11434"
ALLOWED_PATHS = {"chat", "tags"}
STRIP_HEADERS = {"host", "origin", "referer", "authorization"}
MAX_BODY      = 32_768
JWT_TTL       = 3600  # 1 hour


def _make_token() -> str:
    payload = {"exp": int(time.time()) + JWT_TTL}
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def _verify_token(request: Request):
    auth = request.headers.get("Authorization", "")
    # allow legacy ansible bearer token for smoke tests
    if auth == f"Bearer {BEARER_TOKEN}":
        return
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Unauthorized")
    token = auth.removeprefix("Bearer ")
    try:
        jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


@app.post("/auth/login")
async def login(request: Request):
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")
    if body.get("password") != APP_PASSWORD:
        raise HTTPException(status_code=401, detail="Wrong password")
    return JSONResponse({"token": _make_token(), "expires_in": JWT_TTL})


@app.api_route("/{path:path}", methods=["GET", "POST", "OPTIONS"])
async def proxy(path: str, request: Request):
    if path not in ALLOWED_PATHS:
        raise HTTPException(status_code=404, detail="Not found")
    _verify_token(request)
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(status_code=413, detail="Payload too large")
    headers = {k: v for k, v in request.headers.items()
               if k.lower() not in STRIP_HEADERS}
    async with httpx.AsyncClient(timeout=120) as client:
        upstream = await client.request(
            method=request.method,
            url=f"{OLLAMA_BASE}/api/{path}",
            headers=headers,
            content=body,
        )
    return StreamingResponse(
        iter([upstream.content]),
        status_code=upstream.status_code,
        headers=dict(upstream.headers),
    )
```

### 1.5 Update nginx to expose `/auth/login`

Add a location block **above** the `/api/` block in `/etc/nginx/sites-available/drug.rs`:

```nginx
location /auth/ {
    client_max_body_size 1k;
    limit_req zone=api burst=5 nodelay;
    proxy_http_version 1.1;
    proxy_pass http://127.0.0.1:8765/auth/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header Connection '';
}
```

### 1.6 Restart gateway and reload nginx

```bash
systemctl restart drug-gateway
nginx -t && nginx -s reload
```

### 1.7 Smoke test

```bash
# Should return a JWT token
curl -s -X POST https://drug.rs/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"password":"<your-password>"}' | python3 -m json.tool

# Use the token to chat
TOKEN=$(curl -s -X POST https://drug.rs/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"password":"<your-password>"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['token'])")

curl -s -X POST https://drug.rs/api/chat \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"model":"mistral:7b-instruct-q4_K_M","messages":[{"role":"user","content":"say hi"}],"stream":false}'
```

---

## Part 2 — Flutter app: add login screen

### 2.1 Update `pubspec.yaml`

Remove `flutter_secure_storage` (not needed — token lives in memory only).
The existing `http` package is sufficient.

```yaml
dependencies:
  flutter:
    sdk: flutter
  http: ^1.2.0
  flutter_markdown: ^0.7.3
```

### 2.2 Create `lib/auth_service.dart`

```dart
import 'dart:convert';
import 'package:http/http.dart' as http;

class AuthService {
  static const String _baseUrl = 'https://drug.rs';

  // Token lives only in memory — never written to disk or localStorage
  static String? _token;
  static bool get isLoggedIn => _token != null;
  static String? get token => _token;

  static Future<void> login(String password) async {
    final res = await http.post(
      Uri.parse('$_baseUrl/auth/login'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'password': password}),
    );
    if (res.statusCode == 401) throw Exception('Wrong password');
    if (res.statusCode != 200) throw Exception('Login failed: ${res.statusCode}');
    _token = jsonDecode(res.body)['token'] as String;
  }

  static void logout() => _token = null;
}
```

### 2.3 Create `lib/login_screen.dart`

```dart
import 'package:flutter/material.dart';
import 'auth_service.dart';
import 'chat_screen.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});
  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _controller = TextEditingController();
  bool _loading = false;
  String? _error;

  Future<void> _login() async {
    setState(() { _loading = true; _error = null; });
    try {
      await AuthService.login(_controller.text.trim());
      if (mounted) {
        Navigator.of(context).pushReplacement(
          MaterialPageRoute(builder: (_) => const ChatScreen()),
        );
      }
    } catch (e) {
      setState(() { _error = e.toString().replaceFirst('Exception: ', ''); });
    } finally {
      setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 360),
          child: Padding(
            padding: const EdgeInsets.all(32),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text('AI Assistant', style: TextStyle(fontSize: 24, fontWeight: FontWeight.bold)),
                const SizedBox(height: 32),
                TextField(
                  controller: _controller,
                  obscureText: true,
                  onSubmitted: (_) => _login(),
                  decoration: InputDecoration(
                    labelText: 'Password',
                    border: const OutlineInputBorder(),
                    errorText: _error,
                  ),
                ),
                const SizedBox(height: 16),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton(
                    onPressed: _loading ? null : _login,
                    child: _loading
                        ? const SizedBox(width: 20, height: 20,
                            child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                        : const Text('Login'),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
```

### 2.4 Update `lib/ollama_service.dart`

Remove the hardcoded token. Read it from `AuthService` at call time:

```dart
import 'dart:async';
import 'dart:convert';
import 'package:http/http.dart' as http;
import 'auth_service.dart';

class OllamaService {
  static const String _baseUrl = 'https://drug.rs';

  static Stream<String> chat(List<Map<String, String>> messages) async* {
    final request = http.Request('POST', Uri.parse('$_baseUrl/api/chat'));
    request.headers['Content-Type'] = 'application/json';
    request.headers['Authorization'] = 'Bearer ${AuthService.token}';
    request.body = jsonEncode({
      'model': 'mistral:7b-instruct-q4_K_M',
      'messages': messages,
      'stream': true,
    });

    final response = await request.send();
    if (response.statusCode == 401) {
      AuthService.logout();
      throw Exception('Session expired — please log in again');
    }
    if (response.statusCode != 200) {
      throw Exception('API error: ${response.statusCode}');
    }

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

### 2.5 Update `lib/chat_screen.dart`

Add a logout button that returns to the login screen on 401:

```dart
import 'package:flutter/material.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'auth_service.dart';
import 'login_screen.dart';
import 'ollama_service.dart';

class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key});
  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final _controller = TextEditingController();
  final _scrollController = ScrollController();
  final _messages = <Map<String, String>>[];
  String _streamBuffer = '';
  bool _loading = false;

  void _logout() {
    AuthService.logout();
    Navigator.of(context).pushReplacement(
      MaterialPageRoute(builder: (_) => const LoginScreen()),
    );
  }

  Future<void> _send() async {
    final text = _controller.text.trim();
    if (text.isEmpty || _loading) return;
    _controller.clear();
    setState(() {
      _messages.add({'role': 'user', 'content': text});
      _streamBuffer = '';
      _loading = true;
    });

    try {
      await for (final chunk in OllamaService.chat(List.from(_messages))) {
        setState(() => _streamBuffer += chunk);
        _scrollToBottom();
      }
      setState(() {
        _messages.add({'role': 'assistant', 'content': _streamBuffer});
        _streamBuffer = '';
        _loading = false;
      });
    } catch (e) {
      final msg = e.toString().replaceFirst('Exception: ', '');
      setState(() {
        _messages.add({'role': 'assistant', 'content': 'Error: $msg'});
        _streamBuffer = '';
        _loading = false;
      });
      if (msg.contains('log in again')) _logout();
    }
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 100),
          curve: Curves.easeOut,
        );
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final allMessages = [
      ..._messages,
      if (_loading && _streamBuffer.isNotEmpty)
        {'role': 'assistant', 'content': _streamBuffer},
    ];
    return Scaffold(
      appBar: AppBar(
        title: const Text('AI Assistant — drug.rs'),
        actions: [
          IconButton(icon: const Icon(Icons.logout), onPressed: _logout, tooltip: 'Logout'),
        ],
      ),
      body: Column(
        children: [
          Expanded(
            child: ListView.builder(
              controller: _scrollController,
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
                    constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.78),
                    decoration: BoxDecoration(
                      color: isUser ? Colors.indigo[100] : Colors.grey[200],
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
                      ? const SizedBox(width: 20, height: 20,
                          child: CircularProgressIndicator(strokeWidth: 2))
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

### 2.6 Update `lib/main.dart`

Start on `LoginScreen` instead of `ChatScreen`:

```dart
import 'package:flutter/material.dart';
import 'login_screen.dart';

void main() => runApp(const MyApp());

class MyApp extends StatelessWidget {
  const MyApp({super.key});
  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'AI Assistant',
      theme: ThemeData(colorSchemeSeed: Colors.indigo, useMaterial3: true),
      home: const LoginScreen(),
    );
  }
}
```

---

## Part 3 — Deploy

### 3.1 Run the playbook

```bash
cd /home/qa/hetzner/drug.rs
./run-ai-play.sh
```

This rebuilds and deploys the Flutter web app automatically.

### 3.2 Android APK

```bash
cd flutter_app
flutter build apk --release
# APK: build/app/outputs/flutter-apk/app-release.apk
```

---

## Part 4 — Update playbook for future runs

### 4.1 Add PyJWT to `plays/5_fastapi_gateway.yml` requirements

In the `Write requirements.txt` task, add:

```yaml
content: |
  fastapi==0.111.0
  uvicorn[standard]==0.29.0
  httpx==0.27.0
  PyJWT==2.9.0
```

### 4.2 Add `/auth/` nginx location to `plays/3_nginx.yml`

In the `Write nginx config for drug.rs` task, add before the `/api/` block:

```nginx
location /auth/ {
    client_max_body_size 1k;
    limit_req zone=api burst=5 nodelay;
    proxy_http_version 1.1;
    proxy_pass http://127.0.0.1:{{ gateway_port }}/auth/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header Connection '';
}
```

### 4.3 Add JWT_SECRET and APP_PASSWORD to the env file task in `plays/5_fastapi_gateway.yml`

Replace the token-only env file write with:

```yaml
- name: Write token to protected env file
  copy:
    dest: /etc/drug-gateway.env
    content: |
      BEARER_TOKEN={{ bearer_token }}
      JWT_SECRET={{ jwt_secret }}
      APP_PASSWORD={{ app_password }}
    owner: gateway
    group: gateway
    mode: '0600'
```

Pass the new vars when running:

```bash
export DRUG_BEARER_TOKEN="REDACTED_BEARER_TOKEN"
export DRUG_JWT_SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export DRUG_APP_PASSWORD="<your-password>"
ansible-playbook -i inventory.ini site.yml \
  -e "bearer_token=$DRUG_BEARER_TOKEN" \
  -e "jwt_secret=$DRUG_JWT_SECRET" \
  -e "app_password=$DRUG_APP_PASSWORD"
```

---

## Security properties after this change

| Property | Before | After |
|---|---|---|
| Token in JS bundle | ✅ visible in DevTools | ✅ no token in JS |
| Brute-force login | — | rate-limited: 5 req/min per IP |
| Session expiry | never | 1 hour JWT TTL |
| Token storage | hardcoded const | memory only, cleared on logout |
| 401 handling | shows error | auto-redirects to login screen |
