#!/usr/bin/env bash
# Read-only package discovery. No sudo or installation.
set -Eeuo pipefail
apt-cache search '^gir1.2-gst.*1.0$'
apt-cache policy gir1.2-gst-plugins-base-1.0
dpkg-query -L gir1.2-gst-plugins-base-1.0 2>/dev/null | grep GstAllocators || true
apt-get -s install --no-install-recommends gir1.2-gst-plugins-base-1.0
