# Mise en ligne de Fuitomètre

Ce guide décrit les actions à faire de ton côté, dans l'ordre. Les fichiers de déploiement sont déjà prêts dans le dépôt.

## 1. Créer le dépôt Git maintenant

Le dépôt s'appelle **`fuitometre-`** (minuscules, sans accent). Il contient le code, l'outil et le site vitrine. Le créer privé au départ.

Sur GitHub : **New repository** → name `fuitometre-` → Private → ne pas cocher « Add a README », `.gitignore` ou licence, car ils existent déjà localement.

Puis dans le dossier local :

```bash
cd /home/daoudadiop/dev/fuitometre
git init -b main
git add .
git commit -m "chore: rebrand Fuitomètre et site vitrine"
git remote add origin https://github.com/dkd82/fuitometre-.git
git push -u origin main
```

Si le push demande une authentification, lance d'abord `gh auth setup-git` (GitHub CLI déjà connecté sur cette machine). Une clé SSH peut aussi être utilisée avec l'URL `git@github.com:dkd82/fuitometre-.git`.

Remplace `dkd82` par ton compte ou ton organisation si besoin. Ne commite jamais `.env`, `.venv`, `demo-fuitometre/`, `espace-fuitometre/` ni un export JSONL : ils sont déjà dans `.gitignore`.

## 2. Tester le site en local avant le DNS

```bash
python -m http.server 8210 --directory site
# ouvrir http://127.0.0.1:8210/
```

Ou avec Docker :

```bash
docker compose up -d --build site
curl -I http://127.0.0.1:8210/
```

Vérifier : navigation mobile, onglets de la démo, ouverture du rapport d'exemple et du guide PDF, absence de ressource distante.

## 3. Créer le DNS quand le site local est validé

Dans la zone DNS de `optidata-services.com`, créer un enregistrement :

| Type | Nom | Valeur | TTL |
|---|---|---|---|
| A | `fuitometre` | `91.134.136.207` | 300 ou 3600 |

Cela donne `fuitometre.optidata-services.com`. Tu peux le créer dès maintenant : tant que Nginx n'est pas configuré, le sous-domaine ne répond simplement pas. Vérification :

```bash
dig +short fuitometre.optidata-services.com
# doit afficher 91.134.136.207
```

## 4. Déployer sur le VPS comme pour Valora

Le VPS héberge déjà Nginx et Valora. On ajoute un site Nginx séparé et un conteneur qui écoute uniquement sur `127.0.0.1:8210`.

```bash
ssh <utilisateur>@91.134.136.207
cd /home/ubuntu
git clone https://github.com/dkd82/fuitometre-.git   # ou git pull si déjà cloné
cd fuitometre
docker compose up -d --build site
curl -I http://127.0.0.1:8210/
```

Installer le site Nginx et recharger :

```bash
sudo cp deploy/nginx-fuitometre.conf /etc/nginx/sites-available/fuitometre
sudo ln -s /etc/nginx/sites-available/fuitometre /etc/nginx/sites-enabled/fuitometre
sudo nginx -t && sudo systemctl reload nginx
```

## 5. Activer HTTPS avec Certbot

```bash
sudo certbot --nginx -d fuitometre.optidata-services.com
```

Certbot ajoute l'écoute 443 et la redirection HTTP → HTTPS. Vérifier ensuite :

```bash
curl -I https://fuitometre.optidata-services.com/
curl -I https://fuitometre.optidata-services.com/assets/og-image.png
curl -I https://fuitometre.optidata-services.com/assets/guide-annotateur.pdf
curl -s https://fuitometre.optidata-services.com/robots.txt
```

## 6. Mettre à jour le site plus tard

```bash
cd /home/ubuntu/fuitometre
git pull --ff-only
docker compose up -d --build site
```

Aucun redémarrage de Nginx n'est nécessaire si `deploy/nginx-fuitometre.conf` n'a pas changé.

## 7. En cas de souci

- `502 Bad Gateway` : le conteneur `site` n'écoute pas. Vérifier `docker compose ps` et `docker compose logs site`.
- Le domaine ne résout pas : attendre la propagation DNS puis retester `dig`.
- Certbot échoue : vérifier que l'enregistrement A pointe bien vers `91.134.136.207` et que le port 80 est accessible.
- Pour retirer le site : supprimer le lien dans `/etc/nginx/sites-enabled/`, recharger Nginx, puis `docker compose stop site`.

## Ce qui ne doit jamais être publié

- Documents d'un client, annotations, exports JSONL, espaces `espace-fuitometre/` et `demo-fuitometre/`.
- `.env`, clés d'API, sauvegardes.
- Le site vitrine ne reçoit aucun document : le formulaire de contact est un simple lien `mailto:` et aucun cookie n'est déposé.
