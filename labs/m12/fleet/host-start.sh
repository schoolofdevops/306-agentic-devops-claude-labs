#!/bin/sh
# The host's start: the SSH keys fleet.sh mounted, the drift this host carries (if any), fresh package lists from
# the mirror, nginx, then sshd in the foreground. No systemd in a container: nginx is started directly.
set -u
for u in ops audit; do
  if [ -f "/keys/$u.pub" ]; then
    cp "/keys/$u.pub" "/home/$u/.ssh/authorized_keys"
    chown -R "$u:$u" "/home/$u/.ssh"; chmod 700 "/home/$u/.ssh"; chmod 600 "/home/$u/.ssh/authorized_keys"
  fi
done
# Drift planted on some hosts (labs/m12 compose.yaml sets DRIFT): changes made by hand, outside any package.
case " ${DRIFT:-} " in *" password-login "*)
  printf 'PasswordAuthentication yes\n' > /etc/ssh/sshd_config.d/05-legacy.conf ;; esac
case " ${DRIFT:-} " in *" server-tokens "*)
  sed -i 's/# server_tokens off;/server_tokens on;/' /etc/nginx/nginx.conf ;; esac
for i in 1 2 3 4 5 6 7 8 9 10; do apt-get update -qq >/dev/null 2>&1 && break; sleep 1; done
nginx
exec /usr/sbin/sshd -D -e
