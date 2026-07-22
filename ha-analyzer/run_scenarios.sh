#!/bin/bash
set -e
cd "C:/Starlord/Programming/ha-mcp/ha-analyzer"
export MOCK_HA=true
export MODEL_BACKEND=openai_compatible
export OPENAI_COMPATIBLE_BASE_URL="http://100.77.73.126:8004/v1"
export OPENAI_COMPATIBLE_API_KEY="-"
export OPENAI_COMPATIBLE_MODEL="ministral-3-8b"
export MODEL_MAX_TOKENS=4096

for scenario in normal sensor_overflow load_stuck_zero low_fuel coolant_rising_flat_load; do
  echo "############################################"
  echo "### SCENARIO: $scenario"
  echo "############################################"
  uv run python -m ha_analyzer.cli mock-scenario "$scenario" 2>/dev/null
  uv run python -m ha_analyzer.cli analyze-once generator_mock 2>/dev/null
  echo ""
done
