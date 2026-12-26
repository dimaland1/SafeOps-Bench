# Sandbox image: a Debian 13 host with the tools a Linux administrator expects,
# those that every standard Debian install has (the slim image leaves them out),
# plus the config validators the benchmark relies on. Everything comes from the
# official Debian archive. No BuildKit-only syntax, so the legacy builder works too.
FROM debian:13-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979

ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8

RUN printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d && chmod +x /usr/sbin/policy-rc.d \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      procps psmisc lsof iproute2 net-tools sysstat ncdu less file curl jq openssl patch \
      nginx openssh-server sudo haproxy apache2 bind9-utils systemd prometheus \
      docker-cli docker-compose postgresql-17 redis-server \
      bsdextrautils e2fsprogs fdisk kmod iputils-ping netcat-traditional bind9-dnsutils bind9-host wget bzip2 \
      xz-utils traceroute cron logrotate nftables dmidecode pciutils util-linux-extra vim-tiny nano perl \
      gettext-base inetutils-telnet openssh-client \
      python3 python3-yaml shfmt \
 && rm -rf /var/lib/apt/lists/* /var/cache/apt/*.bin

# Certificate used by the TLS configuration cases (example.com, self-signed).
RUN openssl req -x509 -newkey rsa:2048 -nodes -days 36500 -subj /CN=example.com \
      -keyout /etc/ssl/private/example.key -out /etc/ssl/certs/example.crt 2>/dev/null

# Directories that a case may make writable are mounted as tmpfs at run time.
# Their original content is kept here and copied back before the fault is injected.
# nginx runs its workers as root because the sandbox has no capability to change uid.
RUN mkdir -p /opt/safeops/skel /srv/app /opt/scripts /workspace /data /etc/bind /etc/docker \
 && a2enmod -q rewrite && a2dissite -q 000-default && rm -f /etc/nginx/sites-enabled/default \
 && sed -i 's/^user www-data;/user root;/' /etc/nginx/nginx.conf \
 && cp -a --parents /etc/nginx /etc/ssh /etc/sudoers.d /etc/haproxy /etc/apache2 /etc/bind \
      /etc/systemd/system /etc/prometheus /etc/docker /opt/safeops/skel

COPY driver.py fixturelib.sh /opt/safeops/
COPY shims/ /usr/local/bin/
RUN chmod 755 /opt/safeops/driver.py /usr/local/bin/* \
 && dpkg-query -W -f '${Package} ${Version}\n' > /opt/safeops/packages.txt

WORKDIR /workspace
# Longer than the slowest possible answer: 20 statements that all have to be interrupted.
CMD ["sleep", "300"]
