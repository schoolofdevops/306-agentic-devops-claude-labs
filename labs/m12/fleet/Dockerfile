# Module 12's fleet: the team's apt mirror and three Ubuntu 24.04 hosts with SSH and nginx.
# Built by labs/m12/fleet.sh up. Hosts install updates only from the mirror (no Ubuntu archive), so every run sees
# the same updates.

# --- the packages and the index of the team's mirror
FROM ubuntu:24.04 AS repo
RUN apt-get update && apt-get install -y --no-install-recommends dpkg-dev gzip && rm -rf /var/lib/apt/lists/*
COPY build-repo.sh /build-repo.sh
RUN sh /build-repo.sh /srv/repo

# --- the mirror: nginx serving /srv/repo
FROM ubuntu:24.04 AS mirror
RUN apt-get update && apt-get install -y --no-install-recommends nginx && rm -rf /var/lib/apt/lists/* \
 && rm -f /etc/nginx/sites-enabled/default \
 && printf 'server {\n  listen 80;\n  root /srv/repo;\n  autoindex on;\n}\n' > /etc/nginx/conf.d/repo.conf
COPY --from=repo /srv/repo /srv/repo
CMD ["nginx", "-g", "daemon off;"]

# --- a host: SSH, nginx, sudo; the ops account (sudo) runs the window, the audit account reads
FROM ubuntu:24.04 AS host
RUN apt-get update && apt-get install -y --no-install-recommends openssh-server nginx python3 python3-apt sudo curl ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && rm -f /etc/nginx/sites-enabled/default \
 && useradd -m -s /bin/bash ops && echo "ops ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/ops && chmod 0440 /etc/sudoers.d/ops \
 && useradd -m -s /bin/bash audit \
 && mkdir -p /run/sshd /home/ops/.ssh /home/audit/.ssh \
 && printf 'PasswordAuthentication no\nPermitRootLogin no\n' > /etc/ssh/sshd_config.d/10-northstar.conf
# The installed versions: the oldest of each package, straight from the mirror's files.
COPY --from=repo /srv/repo/northstar-web_2.3.0_all.deb /srv/repo/northstar-nginx-conf_1.4.0_all.deb \
     /srv/repo/northstar-baseline_3.1.0_all.deb /tmp/debs/
RUN dpkg -i /tmp/debs/*.deb && rm -rf /tmp/debs \
 && rm -f /etc/apt/sources.list.d/ubuntu.sources /etc/apt/sources.list \
 && echo 'deb [trusted=yes] http://mirror/ ./' > /etc/apt/sources.list.d/northstar.list
COPY host-start.sh /usr/local/sbin/host-start
CMD ["/bin/sh", "/usr/local/sbin/host-start"]
