#!/bin/sh
# build-repo.sh OUT - builds the Northstar team's apt mirror: real .deb packages, two versions of each, and the
# index apt reads. Runs inside the image build (needs dpkg-deb and dpkg-scanpackages).
#
#   northstar-web        2.3.0 -> 2.4.0  the storefront pages and /healthz
#   northstar-nginx-conf 1.4.0 -> 1.5.0  the storefront's nginx server block; restarts nginx when installed.
#                                        1.5.0 adds "http2 on;", which needs nginx 1.25.1 or later: the hosts run
#                                        Ubuntu 24.04's nginx 1.24, so nginx does not start again (the planted fault)
#   northstar-baseline   3.1.0 -> 3.1.1  host settings; asks for a reboot when installed, as kernel and libc
#                                        updates do on Ubuntu (/var/run/reboot-required)
set -eu
OUT="$1"
WORK="$(mktemp -d)"
mkdir -p "$OUT"

control() {  # control NAME VERSION DEPENDS DESCRIPTION LONG
  cat <<EOF
Package: $1
Version: $2
Architecture: all
Maintainer: Northstar platform team <platform@northstar.invalid>
Depends: $3
Section: web
Priority: optional
Description: $4
 $5
EOF
}

build() {  # build NAME VERSION (the tree is in $WORK/NAME_VERSION)
  d="$WORK/$1_$2"
  chmod 0755 "$d/DEBIAN"
  for s in postinst prerm postrm; do [ -f "$d/DEBIAN/$s" ] && chmod 0755 "$d/DEBIAN/$s"; done
  dpkg-deb --root-owner-group --build "$d" "$OUT/$1_$2_all.deb" >/dev/null
}

# ---------------------------------------------------------------- northstar-web
for v in 2.3.0 2.4.0; do
  d="$WORK/northstar-web_$v"
  mkdir -p "$d/DEBIAN" "$d/var/www/northstar"
  control northstar-web "$v" "nginx" "Northstar storefront pages" \
    "The public storefront pages and the /healthz file the load balancer checks." > "$d/DEBIAN/control"
  printf '<!doctype html>\n<title>Northstar</title>\n<h1>Northstar storefront</h1>\n<p>pages %s</p>\n' "$v" \
    > "$d/var/www/northstar/index.html"
  printf 'ok\n' > "$d/var/www/northstar/healthz"
  build northstar-web "$v"
done

# ---------------------------------------------------------------- northstar-nginx-conf
for v in 1.4.0 1.5.0; do
  d="$WORK/northstar-nginx-conf_$v"
  mkdir -p "$d/DEBIAN" "$d/etc/nginx/conf.d"
  if [ "$v" = 1.4.0 ]; then
    long="Server block for the storefront. Restarts nginx when installed."
    extra=""
  else
    long="Server block for the storefront, with the platform team's tuning from the newer hosts. Restarts nginx when installed."
    extra="    http2 on;
    keepalive_requests 1000;
"
  fi
  control northstar-nginx-conf "$v" "nginx, northstar-web" "Northstar nginx settings for the storefront" "$long" \
    > "$d/DEBIAN/control"
  cat > "$d/etc/nginx/conf.d/northstar.conf" <<EOF
# northstar-nginx-conf $v
server {
    listen 80 default_server;
    server_name _;
$extra    root /var/www/northstar;
    index index.html;
    location = /healthz { default_type text/plain; }
}
EOF
  cat > "$d/DEBIAN/postinst" <<'EOF'
#!/bin/sh
# Restart nginx so the new settings apply (start it if it is stopped).
set -e
if [ "$1" = configure ] && command -v nginx >/dev/null 2>&1; then
  if [ -s /run/nginx.pid ] && kill -0 "$(cat /run/nginx.pid)" 2>/dev/null; then
    kill -QUIT "$(cat /run/nginx.pid)" 2>/dev/null || true
    i=0; while [ -e /run/nginx.pid ] && [ $i -lt 50 ]; do sleep 0.1; i=$((i+1)); done
  fi
  echo "northstar-nginx-conf: restarting nginx"
  nginx || echo "northstar-nginx-conf: nginx did not start (run nginx -t)" >&2
fi
exit 0
EOF
  build northstar-nginx-conf "$v"
done

# ---------------------------------------------------------------- northstar-baseline
for v in 3.1.0 3.1.1; do
  d="$WORK/northstar-baseline_$v"
  mkdir -p "$d/DEBIAN" "$d/etc/northstar"
  control northstar-baseline "$v" "openssh-server" "Northstar host baseline settings" \
    "Host settings every Northstar server carries. 3.1.1 is a security update; reboot after installing it." \
    > "$d/DEBIAN/control"
  printf '# northstar-baseline %s\nnet.ipv4.tcp_syncookies = 1\nkernel.kptr_restrict = 2\n' "$v" \
    > "$d/etc/northstar/baseline.conf"
  if [ "$v" = 3.1.1 ]; then
    cat > "$d/DEBIAN/postinst" <<'EOF'
#!/bin/sh
# Ask for a reboot, the way Ubuntu's kernel and libc packages do.
set -e
if [ "$1" = configure ]; then
  touch /var/run/reboot-required
  grep -qx northstar-baseline /var/run/reboot-required.pkgs 2>/dev/null || echo northstar-baseline >> /var/run/reboot-required.pkgs
fi
exit 0
EOF
  fi
  build northstar-baseline "$v"
done

cd "$OUT"
dpkg-scanpackages --multiversion . /dev/null > Packages 2>/dev/null
gzip -9kf Packages
ls "$OUT"
