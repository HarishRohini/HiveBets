#!/usr/bin/env bash
# Memory used by each part of HiveBets right now: Docker containers (against their limits),
# llama.cpp, the swarm's Chromium and the Python processes. Works on macOS and Linux.
# Chromium's per-process RSS counts shared memory several times, so its total is an upper bound.
set -uo pipefail
cd "$(dirname "$0")/.."

echo "== Docker containers (usage / limit)"
docker stats --no-stream --format '{{.Name}}\t{{.MemUsage}}' | grep hivebets | sed 's/hivebets-//; s/-1\t/\t/' | sort
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' | grep hivebets | awk '{v=$2; u=v; sub(/[A-Za-z]+$/,"",v); if (u ~ /GiB/) v*=1024; t+=v} END {printf "   total: %.1f GiB\n", t/1024}'

echo "== Host processes (RSS)"
ps -axo rss=,command= | awk '
  /llama-server/ && /embedding/      {e+=$1; next}
  /llama-server/                     {g+=$1; next}
  /hivebets_swarm|hivebets-swarm|hivebets-world/ {p+=$1; next}
  /[Cc]hrom/ && /(playwright|ms-playwright|pw-browsers|headless)/ {c+=$1; n++}
  END {
    printf "   llama.cpp embeddings   %6.0f MiB\n", e/1024
    printf "   llama.cpp generation   %6.0f MiB\n", g/1024
    printf "   swarm Chromium         %6.0f MiB  (%d processes, upper bound)\n", c/1024, n
    printf "   world engine + swarm   %6.0f MiB\n", p/1024
  }'
