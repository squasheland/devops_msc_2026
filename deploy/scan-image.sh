#!/bin/sh
set -eu

if [ "$#" -ne 2 ]; then
    printf 'Usage: %s LOCAL_IMAGE REPORT_DIRECTORY\n' "$0" >&2
    exit 2
fi

image=$1
reports=$2
mkdir -p "$reports"

trivy image --image-src docker --format cyclonedx --output "$reports/sbom.cdx.json" "$image"
trivy image --image-src docker --scanners vuln --format json --output "$reports/trivy.json" "$image"
trivy image --image-src docker --scanners vuln --skip-db-update --ignore-unfixed --severity HIGH,CRITICAL \
    --exit-code 1 --format json --output "$reports/trivy-gate.json" "$image"
