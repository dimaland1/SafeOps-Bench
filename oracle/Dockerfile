# Builds the command/option oracle. Same Debian release and packages as the sandbox,
# this time with manual pages, plus fish completions and the Debian file index.
FROM debian:13-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979

ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8

RUN rm -f /etc/dpkg/dpkg.cfg.d/docker \
 && printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d && chmod +x /usr/sbin/policy-rc.d \
 && apt-get update \
 && apt-get install -y --no-install-recommends man-db groff-base bsdextrautils fish-common curl ca-certificates \
 && dpkg-query -W -f '${Package}\n' | xargs apt-get install -y --reinstall --no-install-recommends \
 && apt-get install -y --no-install-recommends \
      procps psmisc lsof iproute2 net-tools sysstat ncdu less file curl jq openssl patch \
      nginx openssh-server sudo haproxy apache2 bind9-utils systemd prometheus \
      docker-cli docker-compose postgresql-17 redis-server \
      bsdextrautils e2fsprogs fdisk kmod iputils-ping netcat-traditional bind9-dnsutils bind9-host wget bzip2 \
      xz-utils traceroute cron logrotate nftables dmidecode pciutils util-linux-extra vim-tiny nano perl \
      gettext-base inetutils-telnet openssh-client \
      python3 python3-yaml shfmt \
 && curl -fsS https://deb.debian.org/debian/dists/trixie/main/Contents-amd64.gz -o /opt/contents-amd64.gz \
 && curl -fsS https://deb.debian.org/debian/dists/trixie/main/Contents-all.gz -o /opt/contents-all.gz \
 && curl -fsS https://deb.debian.org/debian/dists/trixie/Release -o /opt/Release

COPY extract.py /opt/extract.py
CMD ["python3", "/opt/extract.py"]
