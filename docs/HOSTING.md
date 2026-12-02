# Hosting Apta

Apta runs on a small AWS EC2 server (`apta`, Ireland, t4g.small) so the worker never misses a run. Nothing is published to the internet: the containers listen on 127.0.0.1, and Tailscale makes the server reachable from your own devices only, over HTTPS. On top of that, every page and API route needs a Google sign-in (see "Sign-in"), so a device on your tailnet still sees nothing without an invited account:

- Web: https://apta.taild1646a.ts.net
- API: https://apta.taild1646a.ts.net:8443
- SSH: `ssh ubuntu@apta`

**It runs on AWS Free plan credits, which are time-limited.** The Free plan ends after 6 months (opened 1 Dec 2026, so by about 1 Jun 2027) or when the credits run out. Before then, upgrade to a paid plan or move Apta (see "Moving to another server"). The server costs about $20 a month in credits. Keep an eye on the credits on the Billing page.

Oracle Cloud Always Free would be free with no time limit, but it rejected a prepaid card. The same steps work there with a bank debit card: an Ubuntu 24.04 VM.Standard.A1.Flex (Arm) server, then sections 2 and 3.

## 1. AWS account and server

1. Sign up at aws.amazon.com and choose the Free plan. New accounts get $100 in credits, plus up to $100 more for trying listed services (a cost budget and an EC2 instance count).
   - If the SMS code doesn't arrive, try the voice-call option or another phone number.
2. Billing and Cost Management → Budgets → create a monthly cost budget with an email alert.
3. Region (top right): **Europe (Ireland)**.
4. EC2 → Key Pairs → Actions → **Import key pair**. Paste `~/.ssh/id_ed25519.pub` (the public key only).
5. EC2 → **Launch instance**:
   - Ubuntu Server 24.04 LTS, 64-bit (Arm), **t4g.small**.
   - Key pair: the imported one.
   - SSH from **My IP** only, with HTTP and HTTPS unticked.
   - 30 GB gp3 storage.
6. Once Tailscale works (section 2), delete the SSH inbound rule from the instance's security group. The server then has no public ports, and SSH goes over Tailscale. If you need the public SSH path again, set the rule back to My IP.

## 2. Swap, Docker and Tailscale on the server

```bash
ssh ubuntu@<public-ip>
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab   # 2 GB of RAM needs swap for the Next.js build
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker ubuntu        # then log out and back in
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --hostname apta     # open the printed link and log in
```

In the Tailscale admin console (DNS tab), make sure **MagicDNS** and **HTTPS Certificates** are on. The server's name is then `apta.<tailnet>.ts.net`; `tailscale status` on any of your devices shows it.

Install Tailscale on this machine and your phone too, and log in to the same account.

Point Tailscale at the containers. This setting survives reboots:

```bash
sudo tailscale serve --bg --https=443 http://127.0.0.1:3000
sudo tailscale serve --bg --https=8443 http://127.0.0.1:8000
```

## 3. First deploy (with data)

Run this from this machine, at the repo root:

```bash
deploy/deploy.sh ubuntu@apta apta.taild1646a.ts.net --with-data
```

It does the following:

1. Sends the committed code to `~/apta` on the server.
2. Copies `.env`, the first time only.
3. Sets `PUBLIC_API_URL`, `PUBLIC_WEB_URL` and `CORS_ORIGINS` in the server's `.env` to the Tailscale address. It warns if the sign-in keys are missing.
4. Builds the production images on the server. The server is Arm, so they're built there and not here.
5. Stops the local worker, then copies the data files: `master_cv.json`, `search.json` and `companies.json` (whichever exist), `data/eval/` and `data/alert_samples/`.
6. Copies the database: `pg_dump` here, restored on the server. This replaces the server's database.
7. Copies the PDF volume.
8. Starts the stack.

Then:

1. Open https://apta.taild1646a.ts.net and check the Queue, Applications and Settings pages.
2. After the next scheduled run (00:00, 06:00, 12:00 or 18:00, UTC+3), check the worker log:

   ```bash
   ssh ubuntu@apta 'cd apta && docker compose logs worker --tail 50'
   ```

3. Stop the local stack with `docker compose stop`. From now on the server holds the data, so don't use the local one for real work.

## Later deploys

```bash
deploy/deploy.sh ubuntu@apta apta.taild1646a.ts.net
```

This sends the committed code only, then rebuilds and restarts. It doesn't touch the server's database, PDFs, `.env` or data files. To change a setting in `.env`, edit it on the server (`~/apta/.env`) and run the deploy again. To update `master_cv.json` or `search.json`, copy them over with `scp`.

## Sign-in

Apta uses Google sign-in, and only invited accounts get in. Sessions last 30 days (`SESSION_DAYS`).

**The Google client** (Google Cloud project `Apta`, APIs & Services):

- Consent screen: External, in **Testing**, scopes `openid`, `userinfo.email` and `userinfo.profile`. In Testing mode Google lets in only the accounts listed under **Audience > Test users**, so add each person there as well as inviting them in Apta (up to 100). Publishing the app removes that list; basic scopes need no Google review.
- Client (Web application). **Authorized redirect URIs**, not JavaScript origins:
  - `http://localhost:8000/auth/google/callback`
  - `https://apta.taild1646a.ts.net:8443/auth/google/callback`

  The API sends `PUBLIC_API_URL` + `/auth/google/callback`, and Google refuses anything not on this list (`redirect_uri_mismatch`). A new server name needs its URI added here.

**Keys in `~/apta/.env`:** `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `ADMIN_EMAIL` (your Google account, made an admin each time the API starts, so you can't lock yourself out). The deploy script sets `PUBLIC_API_URL` and `PUBLIC_WEB_URL`. After editing `.env`, run the deploy again, or `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d api`.

**Inviting someone:** signed in as the admin, open https://apta.taild1646a.ts.net:8443/docs, then **auth > POST /auth/users** with `{"email": "their.google@gmail.com"}`. `GET /auth/users` lists everyone and when they last signed in; `DELETE /auth/users/{id}` removes someone and ends their sessions at once. It also deletes everything of theirs (CV, jobs, drafts, applications, settings, saved keys and PDFs), and can't be undone. They also need Tailscale access to the server (share the machine from the Tailscale admin console).

**Groq and their mailbox:** everyone uses your `GROQ_API_KEY`, so people don't need a key of their own (they can still save one in Settings, Connections). For alert emails, each person adds a mailbox with an app password there. They are encrypted with `SECRETS_KEY`, which the deploy script makes in `~/apta/.env` the first time; keep it, since a new one makes the saved keys unreadable and everyone re-enters theirs. A database copied over with `--with-data` was encrypted with your local `SECRETS_KEY`, so re-enter any saved there, or use the same key in both. There's no per-user cap on your key unless you set `GROQ_SHARED_TOKENS_PER_USER` above 0 (tokens a day each); `GROQ_DAILY_TOKEN_LIMIT` caps auto-tailoring across everyone. Your `ALERTS_IMAP_*` mailbox is yours only.

**If sign-in fails,** the sign-in page says why: not invited, cancelled, expired (took over 10 minutes, or started in another tab) or failed. For "failed", the API log has the reason:

```bash
ssh ubuntu@apta 'cd apta && docker compose logs api --tail 50 | grep sign-in'
```

## Recordings for Day 28

The worker on the server writes to `~/apta/backend/data/eval/postings/`. To label them here, fetch them first:

```bash
rsync -a ubuntu@apta:apta/backend/data/eval/postings/ backend/data/eval/postings/
```

## Backups

The server's database is the only copy of your applications. To pull a dump to this machine (`backups/` is gitignored):

```bash
mkdir -p backups
ssh ubuntu@apta "cd apta && docker compose exec -T db sh -c 'pg_dump -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -Fc'" > backups/apta-$(date +%F).dump
```

## Moving to another server

`deploy/deploy.sh --with-data` copies from this machine, so bring the data here first:

1. Set up the new server with sections 1–2, with Tailscale hostname `apta2` (the serve commands then answer on `apta2.<tailnet>.ts.net`).
2. Stop the old server's worker: `ssh ubuntu@apta 'cd apta && docker compose stop worker'`.
3. Pull a backup (above) and fetch the recordings (Recordings for Day 28).
4. Load the backup into this machine's database:

   ```bash
   docker compose up -d --wait db
   docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < backups/<file>.dump
   ```

5. Run `deploy/deploy.sh ubuntu@apta2 apta2.<tailnet>.ts.net --with-data`. The server's `.env` is copied from this machine's, so check `~/apta/.env` on the new server afterwards.
6. Check the pages and the worker log, then stop the old server.
