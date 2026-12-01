# Hosting Apta

Apta runs on a small AWS EC2 server (`apta`, Ireland, t4g.small) so the worker never misses a run. Apta has no login, so nothing is published to the internet. The containers listen on 127.0.0.1, and Tailscale makes the server reachable from your own devices only, over HTTPS:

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
3. Sets `PUBLIC_API_URL` and `CORS_ORIGINS` in the server's `.env` to the Tailscale address.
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
