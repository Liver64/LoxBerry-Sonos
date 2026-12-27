ARG DEBIAN_CODENAME=bookworm
FROM debian:${DEBIAN_CODENAME}-slim

ARG DEBIAN_CODENAME
ARG LOXBERRY_REF
ARG LOXBERRY_VERSION
ARG PHP_VERSION=
ENV container=docker
COPY bootstrap.sh /usr/local/sbin/bootstrap-loxberry
RUN bash /usr/local/sbin/bootstrap-loxberry

STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
