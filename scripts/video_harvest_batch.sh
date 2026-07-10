#!/bin/bash
# P0 频道列表同步 + 全 catalog 转录批采(断点续采,可反复重跑)。
# 用法: bash scripts/video_harvest_batch.sh [harvest_only]
set -u
cd "$(dirname "$0")/.."
LOG=research/video_scout/data/harvest.log
echo "=== batch start $(date -u +%FT%TZ) ===" >> "$LOG"

sync() {
  echo "--- sync $2 ($1)" >> "$LOG"
  uv run quant scout-video --channel "$1" --sync "$2" >> "$LOG" 2>&1
  sleep 3
}

if [ "${1:-}" != "harvest_only" ]; then
  sync "@janestreet" janestreet
  sync "@citadelsecurities" citadel_securities
  sync "https://www.youtube.com/channel/UCOylzLjxDbZHFzDbHJiJhgw" two_sigma
  sync "https://www.youtube.com/channel/UCc5EkCmdbJSiP-x6GYY6FYQ" cornell_cfem
  sync "https://www.youtube.com/c/quantmindstv" quantminds
  sync "@Quantopianvideos" quantopian
  sync "@flirtingwithmodels" flirting_with_models
  sync "@chatwithtraders" chat_with_traders
  sync "@TopTradersUnplugged" top_traders_unplugged
  sync "https://www.youtube.com/channel/UC8hI87gt0dmTAIEupEcsckA" hudson_thames
fi

# 每频道一个配额批(优先方法论/机构技术含量高的),被限流的批会尽快返回,下一批继续;
# 整脚本可重跑,已采的行状态是 ok 不会重采。
for pair in "quantpy 40" "janestreet 30" "quantopian 40" "hudson_thames 25" \
            "flirting_with_models 30" "kevin_davey 30" "patrick_boyle 30" \
            "algovibes 25" "two_sigma 25" "cornell_cfem 25" "quantinsti 25" \
            "citadel_securities 15" "quantminds 20" "chat_with_traders 20" \
            "top_traders_unplugged 20"; do
  set -- $pair
  echo "--- harvest $1 (limit $2) $(date -u +%TZ)" >> "$LOG"
  uv run quant scout-video --harvest "$1" --harvest-limit "$2" --sleep 3 >> "$LOG" 2>&1
  sleep 30
done
echo "=== batch done $(date -u +%FT%TZ) ===" >> "$LOG"
uv run quant scout-video --status >> "$LOG" 2>&1
