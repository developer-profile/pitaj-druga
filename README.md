# drug.rs — AI Assistant Setup

## Structure

```
drug.rs/
├── site.yml                  # master playbook (imports all plays)
├── inventory.ini             # target: hel.molokov.de
├── plays/
│   ├── 1_backup.yml          # backup existing configs
│   ├── 2_ollama.yml          # install ollama + mistral:7b-instruct-q4_K_M
│   ├── 3_nginx.yml           # configure nginx for drug.rs
│   ├── 4_flutter.yml         # deploy flutter web build
│   └── 5_fastapi_gateway.yml # bearer-token FastAPI proxy (nginx → ollama)
└── flutter_app/              # Flutter source (iOS / Android / Web)
    ├── pubspec.yaml
    └── lib/
        ├── main.dart
        ├── chat_screen.dart
        └── ollama_service.dart
```

## Prerequisites

- Ansible installed locally
- SSH access to `hel.molokov.de` as root
- SSL cert for `drug.rs` already issued (or certbot will issue it in play 3)

## Run

```bash
# Set a strong bearer token (required for production)
export DRUG_BEARER_TOKEN="your-secret-token-here"

# Full setup
ansible-playbook -i inventory.ini site.yml

# Or run individual plays
ansible-playbook -i inventory.ini plays/2_ollama.yml
```

## Flutter — build before deploying

```bash
cd flutter_app

# Update bearer token in lib/ollama_service.dart to match DRUG_BEARER_TOKEN

flutter build web --release
# Then run play 4:
ansible-playbook -i inventory.ini plays/4_flutter.yml
```

## Security notes

- Ollama binds to `127.0.0.1:11434` only — never exposed publicly
- FastAPI gateway on `127.0.0.1:8765` — only reachable via nginx
- Nginx rate-limits `/api/` to 10 req/min per IP
- Bearer token required for every API call
- HTTPS enforced via Let's Encrypt
