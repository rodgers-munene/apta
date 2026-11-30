# Hosting Apta on Oracle Cloud Always Free

Apta runs on a free Oracle Cloud Arm VM so the worker never misses a run. Apta has no login, so nothing is published to the internet. The containers listen on 127.0.0.1, and Tailscale makes the VM reachable from your own devices only, over HTTPS:

- Web: `https://<name>.ts.net`
- API: `https://<name>.ts.net:8443`

## 1. Oracle account and VM

1. Sign up at cloud.oracle.com. A card is needed for verification; Always Free resources aren't charged.
   - **Pick the home region carefully.** It can't be changed, and free Arm VMs can only be created there.
2. **Upgrade the account to Pay As You Go** (Billing → Upgrade). This is still free within the Always Free limits. Oracle can reclaim idle free-tier VMs, and Apta is idle most of the time. Paid accounts are exempt.
   - Then add a budget alert (Billing → Budgets) of, say, $1, so anything that isn't free shows up at once.
3. Create the instance (Compute → Instances → Create):
   - Image: **Ubuntu 24.04**.
   - Shape: **VM.Standard.A1.Flex** (Ampere, Arm). Use 2 OCPU and 12 GB RAM; the free limit is 4 OCPU and 24 GB in total.
   - Boot volume: 50–100 GB. The free limit is 200 GB of block storage in total.
   - SSH keys: paste your public key (`~/.ssh/id_ed25519.pub`).
   - If you get "Out of capacity", try another availability domain, or retry later. Free Arm capacity comes and goes.
4. Leave the network security list as it is (SSH, port 22, only). Apta needs no inbound ports.

## 2. Docker and Tailscale on the VM

```bash
ssh ubuntu@<public-ip>
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker ubuntu        # then log out and back in
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --hostname apta     # open the printed link and log in
```

In the Tailscale admin console (DNS tab), make sure **MagicDNS** and **HTTPS Certificates** are on. The VM's name is then `apta.<tailnet>.ts.net`; `tailscale status` on any of your devices shows it.

Install Tailscale on this machine and your phone too, and log in to the same account.

Point Tailscale at the containers. This setting survives reboots:

```bash
sudo tailscale serve --bg --https=443 http://127.0.0.1:3000
sudo tailscale serve --bg --https=8443 http://127.0.0.1:8000
```

Once SSH over Tailscale works (`ssh ubuntu@apta`), you can remove port 22 from the Oracle security list, so the VM has no public ports at all.

## 3. First deploy (with data)

Run this from this machine, at the repo root:

```bash
deploy/deploy.sh ubuntu@apta apta.<tailnet>.ts.net --with-data
```

It does the following:

1. Sends the committed code to `~/apta` on the VM.
2. Copies `.env`, the first time only.
3. Sets `PUBLIC_API_URL` and `CORS_ORIGINS` in the VM's `.env` to the Tailscale address.
4. Builds the production images on the VM. The VM is Arm, so they're built there and not here.
5. Stops the local worker, then copies the data files: `master_cv.json`, `search.json` and `companies.json` (whichever exist), `data/eval/` and `data/alert_samples/`.
6. Copies the database: `pg_dump` here, restored on the VM. This replaces the VM's database.
7. Copies the PDF volume.
8. Starts the stack.

Then:

1. Open `https://apta.<tailnet>.ts.net` and check the Queue, Applications and Settings pages.
2. After the next scheduled run (00:00, 06:00, 12:00 or 18:00, UTC+3), check the worker log:

   ```bash
   ssh ubuntu@apta 'cd apta && docker compose logs worker --tail 50'
   ```

3. Stop the local stack with `docker compose stop`. From now on the VM holds the data, so don't use the local one for real work.

## Later deploys

```bash
deploy/deploy.sh ubuntu@apta apta.<tailnet>.ts.net
```

This sends the committed code only, then rebuilds and restarts. It doesn't touch the VM's database, PDFs, `.env` or data files. To change a setting in `.env`, edit it on the VM (`~/apta/.env`) and run the deploy again. To update `master_cv.json` or `search.json`, copy them over with `scp`.

## Recordings for Day 28

The worker on the VM writes to `~/apta/backend/data/eval/postings/`. To label them here, fetch them first:

```bash
rsync -a ubuntu@apta:apta/backend/data/eval/postings/ backend/data/eval/postings/
```

## Backups

The VM's database is the only copy of your applications. To pull a dump to this machine (`backups/` is gitignored):

```bash
mkdir -p backups
ssh ubuntu@apta "cd apta && docker compose exec -T db sh -c 'pg_dump -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -Fc'" > backups/apta-$(date +%F).dump
```
