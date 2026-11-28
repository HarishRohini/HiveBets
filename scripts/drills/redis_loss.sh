#!/usr/bin/env bash
# Drill: Redis loses all its data (FLUSHALL, like a restart without persistence) during trading.
# Expected: realtime-service notices within 30 s, rebuilds live state from trading-service's
# Postgres snapshot, keeps applying events after the snapshot, and the consistency check passes.
set -uo pipefail
cd "$(dirname "$0")/../.."
echo "$(date +%T) trading in the background, then flushing Redis"
python3 scripts/smoke.py --rounds 20 > /tmp/hivebets-drill-smoke.log 2>&1 &
smoke=$!
sleep 3
docker compose exec -T redis redis-cli FLUSHALL < /dev/null
for _ in $(seq 1 20); do
  sleep 3
  [ "$(docker compose exec -T redis redis-cli EXISTS realtime:built < /dev/null | tr -d '\r')" = "1" ] && break
done
echo "$(date +%T) rebuilt: $(docker compose exec -T redis redis-cli GET realtime:built < /dev/null | tr -d '\r')"
wait $smoke; tail -n 1 /tmp/hivebets-drill-smoke.log
sleep 3
scripts/drills/check_consistency.sh
