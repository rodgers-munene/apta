# Hosting Apta

Apta runs on a small AWS EC2 server (`apta`, US East (N. Virginia), us-east-1, t4g.small) so the worker never misses a run. It can be reached two ways; every page and API route needs a Google sign-in from an invited account either way (see "Sign-in"):

- **Public (from Day 35):** `https://<name>.duckdns.org`, with Caddy in front for HTTPS (section 4). People just open the address; nobody needs Tailscale. The API is on port 8443 of the same name.
- **Private (before):** only devices on your tailnet, through `tailscale serve`, at https://apta.taild1646a.ts.net (API on :8443). Sections 2 and 3 set this up first.

SSH always goes over Tailscale: `ssh ubuntu@apta`. The database, the web app and the API listen on 127.0.0.1 only; in public mode Caddy alone answers on ports 80, 443 and 8443.

**It runs on AWS Free plan credits, which are time-limited.** The Free plan ends after 6 months (opened 1 Dec 2026, so by about 1 Jun 2027) or when the credits run out. Before then, upgrade to a paid plan or move Apta (see "Moving to another server"). The server costs about $20 a month in credits. Keep an eye on the credits on the Billing page.

Oracle Cloud Always Free would be free with no time limit, but it rejected a prepaid card. The same steps work there with a bank debit card: an Ubuntu 24.04 VM.Standard.A1.Flex (Arm) server, then sections 2 and 3.

## 1. AWS account and server

1. Sign up at aws.amazon.com and choose the Free plan. New accounts get $100 in credits, plus up to $100 more for trying listed services (a cost budget and an EC2 instance count).
   - If the SMS code doesn't arrive, try the voice-call option or another phone number.
2. Billing and Cost Management → Budgets → create a monthly cost budget with an email alert.
3. Region (top right): **US East (N. Virginia)**. Everything below (Elastic IP, security group, IAM role) is in this region; only the backup bucket is elsewhere.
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

## 4. Public address (Caddy and DuckDNS)

Once this is done, people reach Apta without Tailscale. Do it once:

1. **A fixed public IP.** EC2 → Elastic IPs → Allocate, then Actions → Associate with the `apta` instance. (About $3.60 a month in credits.)
2. **A name.** Sign in at duckdns.org, add a subdomain (e.g. `apta-<something>`), and set its IP to the Elastic IP. The IP never changes, so no updater is needed.
3. **Open the ports.** In the instance's security group, add inbound rules from anywhere (0.0.0.0/0 and ::/0) for TCP 80, TCP 443, UDP 443 and TCP 8443. SSH stays closed; it goes over Tailscale.
4. **Free the ports Tailscale was using**, on the server: `sudo tailscale serve reset`. (Afterwards the `.ts.net` address stops working; SSH over Tailscale still works.)
5. **Google:** in the Google Cloud console, add `https://<name>.duckdns.org:8443/auth/google/callback` to the client's authorized redirect URIs (see "Sign-in").
6. **Deploy with the new name.** The script sees it isn't a `.ts.net` name, sets `APTA_DOMAIN` and the public URLs in `~/apta/.env`, and starts Caddy (`docker-compose.public.yml`, `deploy/Caddyfile`), which gets a Let's Encrypt certificate on first start:

   ```bash
   deploy/deploy.sh ubuntu@apta <name>.duckdns.org
   ```

7. Open `https://<name>.duckdns.org` and sign in. If the certificate fails: `ssh ubuntu@apta 'cd apta && docker compose logs caddy --tail 50'` (usually port 80 closed, or the name not yet pointing at the IP).

What public mode adds against abuse:

- Caddy sets HSTS, `nosniff`, a referrer policy, and blocks framing by other sites; request bodies are capped at 10 MB.
- Sign-in is rate limited per address: `AUTH_RATE_LIMIT` requests (default 30, two per sign-in) per 10 minutes; past that the sign-in page says to wait. The API sees each visitor's real address through Caddy (`FORWARDED_ALLOW_IPS`).
- Only health and sign-in are open without a session; the rest answers 401. `/docs` shows the API's shape (it's in the public repo anyway), not data.
- Instance metadata: set it so containers can't reach the server's AWS role. EC2 → the instance → Actions → Instance settings → **Modify instance metadata options**: IMDSv2 **Required**, hop limit **1**. The backup (below) runs on the server itself, so it still can.

To go back to private: `deploy/deploy.sh ubuntu@apta apta.taild1646a.ts.net` (Caddy is removed), run the two `tailscale serve` commands from section 2 again, and remove the inbound rules.

## Later deploys

```bash
deploy/deploy.sh ubuntu@apta <name>.duckdns.org     # or the .ts.net name while private
```

This sends the committed code only, then rebuilds and restarts. It doesn't touch the server's database, PDFs, `.env` or data files. To change a setting in `.env`, edit it on the server (`~/apta/.env`) and run the deploy again. To update `master_cv.json` or `search.json`, copy them over with `scp`.

## Sign-in

Apta uses Google sign-in, and only invited accounts get in. Sessions last 30 days (`SESSION_DAYS`).

**The Google client** (Google Cloud project `Apta`, APIs & Services):

- Consent screen: External, in **Testing**, scopes `openid`, `userinfo.email` and `userinfo.profile`. In Testing mode Google lets in only the accounts listed under **Audience > Test users**, so add each person there as well as inviting them in Apta (up to 100). Publishing the app removes that list; basic scopes need no Google review.
- Client (Web application). **Authorized redirect URIs**, not JavaScript origins:
  - `http://localhost:8000/auth/google/callback`
  - `https://apta.taild1646a.ts.net:8443/auth/google/callback`
  - `https://<name>.duckdns.org:8443/auth/google/callback` (the public address)

  The API sends `PUBLIC_API_URL` + `/auth/google/callback`, and Google refuses anything not on this list (`redirect_uri_mismatch`). A new server name needs its URI added here.

**Keys in `~/apta/.env`:** `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `ADMIN_EMAIL` (your Google account, made an admin each time the API starts, so you can't lock yourself out). The deploy script sets `PUBLIC_API_URL` and `PUBLIC_WEB_URL`. After editing `.env`, run the deploy again, or `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d api`.

**Inviting someone:** signed in as the admin, open **Settings > People** and invite the email of their Google account. The list shows everyone and when they last signed in. **Remove** (you type their email to confirm) ends their sessions at once. It also deletes everything of theirs (CV, jobs, drafts, applications, settings, saved keys and PDFs), and can't be undone; their data then leaves the backups as those expire (30 days). While Apta is private, they also need Tailscale access to the server (share the machine from the Tailscale admin console); on the public address they don't. In both cases, while the Google consent screen is in Testing, add them under Audience > Test users. The same is possible through the API (`/docs`: **auth > POST /auth/users**, `GET /auth/users`, `DELETE /auth/users/{id}`), and the People section shows only to admins.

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

The server's database is the only copy of everyone's applications. `deploy/backup.sh` dumps the database and packs the PDFs, checks the dump can be read back, and sends both to S3 in another region. Cron runs it every night.

**Set up once** (AWS console):

1. **S3 → Create bucket**, e.g. `apta-backups-<something>`, in another region than the server (e.g. US West (Oregon), us-west-2). Leave "Block all public access" on and default encryption on. Turn **Bucket Versioning** on, so nothing on the server can overwrite an older backup for good.
2. The bucket → Management → **Create lifecycle rule**, for all objects: expire current versions after **30 days**, and permanently delete noncurrent versions after **1 day**.
3. **IAM → Roles → Create role** for EC2, named `apta-backup`, with this inline policy (put only: the server can add backups but not read, list or delete them):

   ```json
   {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "s3:PutObject", "Resource": "arn:aws:s3:::apta-backups-<something>/*"}]}
   ```

4. EC2 → the instance → Actions → Security → **Modify IAM role** → `apta-backup`. Then set the metadata options as in section 4 (IMDSv2 required, hop limit 1).
5. On the server, install the AWS CLI and the nightly job (02:30 UTC, 05:30 in Nairobi, away from the worker's runs):

   ```bash
   ssh ubuntu@apta
   sudo snap install aws-cli --classic
   ~/apta/deploy/backup.sh s3://apta-backups-<something>      # the first one, by hand
   echo '30 2 * * * ubuntu /home/ubuntu/apta/deploy/backup.sh s3://apta-backups-<something> >> /home/ubuntu/backup.log 2>&1' | sudo tee /etc/cron.d/apta-backup
   ```

**Check it:** `ssh ubuntu@apta tail -3 backup.log` shows one line per night, and the bucket shows a folder per night in the S3 console.

**Restore test** (do it once now, and after big changes). Download the newest `apta.dump` and `pdfs.tar.gz` from the S3 console into `backups/` here (gitignored), then:

```bash
deploy/restore-test.sh backups/apta.dump backups/pdfs.tar.gz
```

It restores into a scratch database next to the local one, prints the row count of each table beside the live one (counts only, no data), checks the PDF archive unpacks, and drops the scratch database. Run here, "live" is this machine's database; to compare with the server's, copy the files there and run it in `~/apta`.

**A real restore** (the server's database lost or broken), on the server:

```bash
cd ~/apta && compose="docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.public.yml"
$compose stop api worker
$compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < apta.dump
docker run --rm -i -v apta_pdfs:/v alpine tar -xzf - -C /v < pdfs.tar.gz
$compose up -d
```

(Leave out `-f docker-compose.public.yml` while private.) Saved Groq keys and mailbox passwords are encrypted with `SECRETS_KEY` from `~/apta/.env`, which isn't in the backup: **keep a copy of the server's `.env` in your password manager**, or everyone re-enters theirs after a restore onto a new server.

To pull a copy to this machine by hand as well:

```bash
ssh ubuntu@apta "cd apta && docker compose exec -T db sh -c 'pg_dump -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -Fc'" > backups/apta-$(date +%F).dump
```

## Server size

The t4g.small has 2 GB of RAM and 2 vCPUs, plus 4 GB of swap. The heavy work (the AI) happens at Groq, so a few people fit; what uses memory here is Postgres, Next.js, the API (WeasyPrint while making a PDF) and the worker's runs. Check it after a week with the second person, at a busy moment (just after a worker run, 00:00/06:00/12:00/18:00 UTC+3):

```bash
ssh ubuntu@apta 'free -m; echo; docker stats --no-stream --format "{{.Name}} {{.MemUsage}} {{.CPUPerc}}"; echo; df -h /; uptime'
```

- Fine: "available" memory above ~300 MB and swap used under ~1 GB, disk under 70 %, load average under 2.
- Too small: swap keeps growing, pages feel slow, or containers restart (`docker compose ps` shows a recent "Up" time). Then stop the instance and change its type to **t4g.medium** (4 GB, about twice the cost), and start it again; the Elastic IP and data stay.
- Disk: the database is a few MB per person and PDFs are tens of KB each, so 30 GB is plenty; Docker images take the most (`docker system prune` after deploys frees old ones).
- Credits: the server (~$20 a month), the Elastic IP (~$3.60) and S3 (cents) come out of the AWS credits. Billing → Credits shows what's left; the budget alert from section 1 warns before you pay.

## Moving to another server

`deploy/deploy.sh --with-data` copies from this machine, so bring the data here first:

1. Set up the new server with sections 1–2, with Tailscale hostname `apta2` (the serve commands then answer on `apta2.<tailnet>.ts.net`). For the public address, move the Elastic IP to it afterwards and do section 4.
2. Stop the old server's worker: `ssh ubuntu@apta 'cd apta && docker compose stop worker'`.
3. Pull a backup (above) and fetch the recordings (Recordings for Day 28).
4. Load the backup into this machine's database:

   ```bash
   docker compose up -d --wait db
   docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < backups/<file>.dump
   ```

5. Run `deploy/deploy.sh ubuntu@apta2 apta2.<tailnet>.ts.net --with-data`. The server's `.env` is copied from this machine's, so check `~/apta/.env` on the new server afterwards.
6. Check the pages and the worker log, then stop the old server.
