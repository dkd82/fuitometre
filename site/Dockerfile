FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html /usr/share/nginx/html/index.html
COPY securite.html pilote.html benchmark.html mentions-legales.html /usr/share/nginx/html/
COPY en /usr/share/nginx/html/en
COPY .well-known /usr/share/nginx/html/.well-known
COPY robots.txt /usr/share/nginx/html/robots.txt
COPY sitemap.xml /usr/share/nginx/html/sitemap.xml
COPY assets /usr/share/nginx/html/assets
