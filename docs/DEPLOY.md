# Deploying docint on Oracle Cloud Always Free (Ampere A1)

Target: a free **VM.Standard.A1.Flex** instance (4 OCPU, 24 GB RAM, 200 GB disk, Ubuntu
22.04 ARM64) running the API, worker, Postgres + pgvector, Redis, the Next.js UI and a local
open-weight model via Ollama.

Memory budget: Postgres ~0.5 GB, Redis ~0.1 GB, API ~0.5 GB, worker ~0.5 GB, Ollama qwen2.5:7b
Q4 ~5–6 GB → fits comfortably in 24 GB. Keep worker concurrency at 1.

## 0. Create the instance

1. Oracle Cloud → Compute → Instances → Create. Shape **Ampere A1 Flex**, 4 OCPU / 24 GB,
   image **Ubuntu 22.04** (aarch64), boot volume 100–200 GB.
   - If you see "Out of host capacity", retry another availability domain or change the
     region's home region; A1 capacity appears in waves.
2. Add your SSH key. After boot, note the public IP.
3. VCN security list / NSG ingress rules (public subnet):
   - TCP 22 (SSH) from your IP
   - TCP 80, 443 (if using a domain + Caddy) **or** TCP 3000 and 8000 for a quick IP-based demo
4. On the VM, open the same ports in the OS firewall (Oracle Ubuntu images ship iptables rules):

```bash
sudo iptables -I INPUT -p tcp --dport 3000 -j ACCEPT
sudo iptables -I INPUT -p tcp --dport 8000 -j ACCEPT
# if you plan to use 80/443 instead:
# sudo iptables -I INPUT -p tcp --dport 80 -j ACCEPT
# sudo iptables -I INPUT -p tcp --dport 443 -j ACCEPT
sudo apt-get install -y iptables-persistent && sudo netfilter-persistent save
```

Add swap as a safety net (recommended on 24 GB when loading a 7B model):

```bash
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## 1. Install Docker and clone the repo

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && newgrp docker
sudo apt-get update && sudo apt-get install -y git
git clone <your-repo-url> docint && cd docint
```

## 2. Configure `.env`

```bash
cp .env.prod.example .env
nano .env
```

Set at minimum:

```dotenv
POSTGRES_PASSWORD=<strong-password>
API_KEY=<long-random-token>                 # required if the API is reachable from the internet
CORS_ORIGINS=http://<VM_PUBLIC_IP>:3000
NEXT_PUBLIC_API_URL=http://<VM_PUBLIC_IP>:8000/api/v1

LLM_PROVIDER=openai_compat
LLM_BASE_URL=http://ollama:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=qwen2.5:7b-instruct-q4_K_M
LLM_MODEL_ESCALATE=
```

> `NEXT_PUBLIC_API_URL` is baked into the Next.js bundle at build time by
> `docker-compose.prod.yml` (build arg), so rebuild the frontend after changing it.

## 3. Start the stack

```bash
docker compose -f docker-compose.prod.yml up -d --build
```

First boot applies `backend/migrations/001_init.sql` + `002_extraction_recon.sql` via the
Postgres entrypoint.

Pull the open-weight model (one-time, ~4–5 GB):

```bash
docker compose -f docker-compose.prod.yml exec ollama ollama pull qwen2.5:7b-instruct-q4_K_M
docker compose -f docker-compose.prod.yml exec ollama ollama list
```

## 4. Verify

```bash
curl http://localhost:8000/health
curl http://localhost:8000/health/ready
curl -H "X-API-Key: <API_KEY>" http://localhost:8000/api/v1/stats
```

- UI: `http://<VM_PUBLIC_IP>:3000`
- API: `http://<VM_PUBLIC_IP>:8000/api/v1`
- Swagger: `http://<VM_PUBLIC_IP>:8000/docs`

Upload a sample invoice from the UI. The first extraction is slower while Ollama loads the
model into RAM; later extractions reuse it.

Measure the deployed model with the same harness:

```bash
docker compose -f docker-compose.prod.yml exec \
  -e LLM_PROVIDER=openai_compat -e LLM_BASE_URL=http://ollama:11434/v1 \
  -e LLM_API_KEY=ollama -e LLM_MODEL=qwen2.5:7b-instruct-q4_K_M \
  api python -m eval.run_eval --split test --out eval/results/deployed-ollama.md
```

Copy `eval/results/deployed-ollama.md` into `docs/` for your portfolio/report.

## 5. Optional: HTTPS with a domain (Caddy)

Put Caddy on the host (ports 80/443) and stop publishing 3000/8000 publicly:

```bash
sudo apt-get install -y caddy
```

`/etc/caddy/Caddyfile`:

```caddyfile
app.example.com {
    reverse_proxy 127.0.0.1:3000
}
api.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Then set `NEXT_PUBLIC_API_URL=https://api.example.com/api/v1`,
`CORS_ORIGINS=https://app.example.com`, rebuild the frontend, and only open 22/80/443 in the
VCN security list.

## 6. Optional: use Groq instead of Ollama (faster, free tier)

Remove/stop the `ollama` service and set:

```dotenv
LLM_PROVIDER=groq
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=gsk_...
LLM_MODEL=llama-3.3-70b-versatile
LLM_MODEL_ESCALATE=llama-3.1-8b-instant
```

This keeps document text leaving the VM to a third party — disclose it per your privacy
policy. Ollama keeps everything on the VM.

## 7. Optional: serve your fine-tuned adapter

After LoRA fine-tuning (see `docs/FINETUNING.md`), convert the merged model to GGUF, copy it
to the VM and register it with Ollama (`ollama create qwen-invoice -f Modelfile`), then set
`LLM_MODEL=qwen-invoice`. The provider code and evaluation pipeline need no changes.

## Operating notes

- **Logs:** `docker compose -f docker-compose.prod.yml logs -f api worker`
- **Restart:** containers use `restart: unless-stopped`.
- **Backup:** `docker compose -f docker-compose.prod.yml exec -T postgres pg_dump -U docint docint > backup.sql`
- **Update:** `git pull && docker compose -f docker-compose.prod.yml up -d --build`
- **Migrations on an existing volume:** the SQL files only run on first boot. Recreate the
  volume (`down -v`) or apply new SQL manually.
- **Troubleshooting:** if Ollama is unreachable from api/worker, confirm the service is on the
  compose network and `LLM_BASE_URL` is `http://ollama:11434/v1` (inside Docker, not
  localhost). If the model is slow/OOM, use `qwen2.5:3b-instruct-q4_K_M` or add swap.
