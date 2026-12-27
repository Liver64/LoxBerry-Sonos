#!/usr/bin/env bash
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
audio_package=libasound2
case "$DEBIAN_CODENAME" in
    buster)
        # The regular Debian mirrors no longer serve Buster.
        printf '%s\n' \
            'deb http://archive.debian.org/debian buster main' \
            'deb http://archive.debian.org/debian-security buster/updates main' > /etc/apt/sources.list
        printf '%s\n' 'Acquire::Check-Valid-Until "false";' > /etc/apt/apt.conf.d/99-buster-archive
        ;;
    trixie) audio_package=libasound2t64 ;;
esac

# LoxBerry itself uses PHP 7.4 from packages.sury.org on newer Debian releases.
php="php${PHP_VERSION:-}"
if [ -n "${PHP_VERSION:-}" ]; then
    apt-get -o Acquire::Retries=3 update
    apt-get -o Acquire::Retries=3 install -y --no-install-recommends ca-certificates curl
    curl --fail --silent --show-error --location --retry 3 \
        https://packages.sury.org/debsuryorg-archive-keyring.deb -o /tmp/sury-keyring.deb
    dpkg -i /tmp/sury-keyring.deb
    printf 'deb [signed-by=/usr/share/keyrings/deb.sury.org-php.gpg] https://packages.sury.org/php/ %s main\n' \
        "$DEBIAN_CODENAME" > /etc/apt/sources.list.d/php.list
fi

apt-get -o Acquire::Retries=3 update
apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
    apache2 ca-certificates curl dos2unix file iproute2 jq lame "libapache2-mod-$php" \
    libcgi-pm-perl libconfig-simple-perl libdbd-sqlite3-perl libfile-find-rule-perl \
    libfile-homedir-perl libhtml-template-perl libio-socket-timeout-perl libjson-perl liblist-moreutils-perl libwww-perl libxml-simple-perl \
    net-tools "$php-cli" "$php-curl" "$php-mbstring" "$php-soap" "$php-sqlite3" "$php-xml" "$php-zip" \
    procps rsync sox sudo systemd systemd-sysv task-spooler unzip wget "$audio_package"

export LBHOMEDIR=/opt/loxberry
install -d "$LBHOMEDIR"
curl --fail --silent --show-error --location --retry 3 \
    "https://codeload.github.com/LoxBerry-Project/LoxBerry/tar.gz/$LOXBERRY_REF" \
    | tar -xz --strip-components=1 -C "$LBHOMEDIR"
useradd --home-dir "$LBHOMEDIR" --no-create-home --user-group --shell /bin/bash loxberry
cd "$LBHOMEDIR"

# Initialise the real LoxBerry core for the standalone plugin installer. The
# DietPi bare-metal installer also provisions networking, boot and device services.
install -d bin/plugins config/plugins data/plugins data/system/{install,uninstall} \
    log/plugins log/{skel_syslog,skel_system,system_tmpfs/plugininstall} \
    system/daemons/plugins templates/plugins webfrontend/{html,htmlauth}/plugins
rm -rf log/system
ln -s system_tmpfs log/system
cp config/system/general.json.default config/system/general.json
jq --arg version "$LOXBERRY_VERSION" '.Base.Version = $version | .Base.Sendstatistic = 0' \
    config/system/general.json > /tmp/loxberry-general.json
mv /tmp/loxberry-general.json config/system/general.json
cp config/system/general.cfg.default config/system/general.cfg
touch "config/system/is_arch_$(uname -m).cfg"
printf '%s\n' '{"plugins":{}}' > data/system/plugindatabase.json

chown -R loxberry:loxberry "$LBHOMEDIR"
chown -R root:root sbin system/sudoers
# This PIN is used only inside the disposable container.
perl -e 'print crypt("SonosCI1", "CI")' > config/system/securepin.dat
chown root:root config/system/securepin.dat
chmod 0600 config/system/securepin.dat

# Use the same sudo include directory layout as the upstream LoxBerry installer.
mv /etc/sudoers.d /etc/sudoers.d.debian
ln -s "$LBHOMEDIR/system/sudoers" /etc/sudoers.d
chmod 0440 system/sudoers/{lbdefaults,README}
visudo -c

cat >> /etc/environment <<'ENVIRONMENT'
LBHOMEDIR=/opt/loxberry
PERL5LIB=/opt/loxberry/libs/perllib
LBPBIN=/opt/loxberry/bin/plugins
LBPCONFIG=/opt/loxberry/config/plugins
LBPDATA=/opt/loxberry/data/plugins
LBPHTML=/opt/loxberry/webfrontend/html/plugins
LBPHTMLAUTH=/opt/loxberry/webfrontend/htmlauth/plugins
LBPLOG=/opt/loxberry/log/plugins
LBPTEMPL=/opt/loxberry/templates/plugins
LBSBIN=/opt/loxberry/bin
LBSCONFIG=/opt/loxberry/config/system
LBSDATA=/opt/loxberry/data/system
LBSHTML=/opt/loxberry/webfrontend/html/system
LBSHTMLAUTH=/opt/loxberry/webfrontend/htmlauth/system
LBSLOG=/opt/loxberry/log/system
LBSSBIN=/opt/loxberry/sbin
LBSTEMPL=/opt/loxberry/templates/system
LBSTMPFSLOG=/opt/loxberry/log/system_tmpfs
ENVIRONMENT

# Serve the LoxBerry pages with the site, user and environment of the core.
cp system/apache2/envvars /etc/apache2/envvars
cp system/apache2/sites-available/000-default.conf /etc/apache2/sites-available/000-default.conf
cat > /etc/apache2/conf-enabled/loxberry.conf <<'APACHE'
<Directory ${LBHOMEDIR}/webfrontend/>
    Options Indexes FollowSymLinks
    AllowOverride None
    Require all granted
</Directory>
APACHE
a2enmod cgi
htpasswd -bc config/system/htusers.dat loxberry SonosCI1
chown loxberry:loxberry config/system/htusers.dat
chown -R loxberry:loxberry /var/log/apache2
printf '%s\n' 'ServerName localhost' > /etc/apache2/conf-enabled/server-name.conf
systemctl enable apache2.service
rm -rf /var/lib/apt/lists/*
