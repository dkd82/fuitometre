# Deployment guide

This guide lists the actions to perform, in order. Deployment files are already in the repository. French version: [`DEPLOIEMENT.md`](../DEPLOIEMENT.md).

## 1. Create the Git repository now

The repository is named **`fuitometre`** (lowercase, no accent). It contains the code, the tool and the showcase website. Create it private at first.

On GitHub: **New repository** -> name `fuitometre` -> Private -> do not tick "Add a README", `.gitignore` or a license, because they already exist locally.

Then in the local folder:

```bash
cd ~/dev/fuitometre
git init -b main
git add .
git commit -m "chore: rebrand Fuitomètre and add the showcase website"
git remote add origin https://github.com/dkd82/fuitometre.git
git push -u origin main
```

If push asks for authentication, run `gh auth setup-git` first (GitHub CLI already logged in on this machine). An SSH key can also be used with `git@github.com:dkd82/fuitometre.git`.

Replace `dkd82` with your account or organization if needed. Never commit `.env`, `.venv`, `demo-fuitometre/`, `espace-fuitometre/` or a JSONL export: they are already listed in `.gitignore`.

## 2. Test the website locally before DNS

```bash
python -m http.server 8210 --directory site
# open http://127.0.0.1:8210/
```

Or with Docker:

```bash
docker compose up -d --build site
curl -I http://127.0.0.1:8210/
```

Check mobile navigation, demo tabs, opening the sample report and the PDF guide, and that no remote resource is loaded.

## 3. Create the DNS record when the local site is validated

In the `optidata-services.com` DNS zone, create a record:

| Type | Name | Value | TTL |
|---|---|---|---|
| A | `fuitometre` | `91.134.136.207` | 300 or 3600 |

This gives `fuitometre.optidata-services.com`. You can create it now: until Nginx is configured, the subdomain simply does not answer. Check:

```bash
dig +short fuitometre.optidata-services.com
# should display 91.134.136.207
```

## 4. Deploy on the VPS like Valora

The VPS already hosts Nginx and Valora. Add a separate Nginx site and a container listening only on `127.0.0.1:8210`.

```bash
ssh <user>@91.134.136.207
cd /home/ubuntu
git clone https://github.com/dkd82/fuitometre.git   # or git pull if already cloned
cd fuitometre
docker compose up -d --build site
curl -I http://127.0.0.1:8210/
```

Install the Nginx site and reload:

```bash
sudo cp deploy/nginx-fuitometre.conf /etc/nginx/sites-available/fuitometre
sudo ln -s /etc/nginx/sites-available/fuitometre /etc/nginx/sites-enabled/fuitometre
sudo nginx -t && sudo systemctl reload nginx
```

## 5. Enable HTTPS with Certbot

```bash
sudo certbot --nginx -d fuitometre.optidata-services.com
```

Certbot adds the 443 listener and the HTTP -> HTTPS redirect. Then check:

```bash
curl -I https://fuitometre.optidata-services.com/
curl -I https://fuitometre.optidata-services.com/assets/og-image.png
curl -I https://fuitometre.optidata-services.com/assets/guide-annotateur.pdf
curl -s https://fuitometre.optidata-services.com/robots.txt
```

## 6. Update the website later

```bash
cd /home/ubuntu/fuitometre
git pull --ff-only
docker compose up -d --build site
```

No Nginx restart is needed if `deploy/nginx-fuitometre.conf` has not changed.

## 7. Troubleshooting

- `502 Bad Gateway`: the `site` container is not listening. Check `docker compose ps` and `docker compose logs site`.
- The domain does not resolve: wait for DNS propagation then test `dig` again.
- Certbot fails: check that the A record points to `91.134.136.207` and that port 80 is reachable.
- To remove the site: delete the link in `/etc/nginx/sites-enabled/`, reload Nginx, then `docker compose stop site`.

## What must never be published

- A client's documents, annotations, JSONL exports, `espace-fuitometre/` and `demo-fuitometre/`.
- `.env`, API keys, backups.
- The showcase website receives no document: the contact form is a simple `mailto:` link and no cookie is set.
