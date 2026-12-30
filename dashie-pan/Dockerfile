FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    dnsmasq-base iproute2 nftables python3 python3-dbus python3-gi gir1.2-glib-2.0 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY *.py index.html icon.png ./
ENTRYPOINT ["/usr/bin/python3", "-B", "-u", "/app/main.py"]
