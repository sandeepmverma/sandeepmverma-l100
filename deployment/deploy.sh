#!/usr/bin/env bash
# =============================================================================
# Travel Planner ADK Agent — Deployment Script using ADK CLI & agents-cli
# Usage:
#   GOOGLE_CLOUD_PROJECT=my-proj GOOGLE_CLOUD_LOCATION=us-central1 \
#     STAGING_BUCKET=gs://my-proj-travel-planner-agent-staging \
#     bash deployment/deploy.sh [agent_engine|cloud_run|agents_cli]
# =============================================================================
set -euo pipefail

MODE="${1:-agent_engine}"
PROJECT_ID="${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT before deploying}"
REGION="${GOOGLE_CLOUD_LOCATION:-us-central1}"
SERVICE_NAME="${SERVICE_NAME:-travel-planner-agent}"

case "${MODE}" in
  agent_engine)
    STAGING_BUCKET="${STAGING_BUCKET:?Set STAGING_BUCKET (e.g., gs://project-travel-planner-agent-staging)}"
    echo "Deploying Travel Planner to Vertex AI Agent Engine via ADK CLI..."
    adk deploy agent_engine \
      --project="${PROJECT_ID}" \
      --region="${REGION}" \
      --staging_bucket="${STAGING_BUCKET}" \
      --display_name="Travel Planner Concierge" \
      --trace_to_cloud \
      travel_planner
    ;;

  cloud_run)
    echo "Deploying Travel Planner to Cloud Run via ADK CLI..."
    adk deploy cloud_run \
      --project="${PROJECT_ID}" \
      --region="${REGION}" \
      --service_name="${SERVICE_NAME}" \
      --app_name="travel_planner" \
      --with_ui \
      --trace_to_cloud \
      travel_planner
    ;;

  agents_cli)
    echo "Running Google Agents CLI (successor to Agent Starter Pack) setup..."
    uvx google-agents-cli setup
    ;;

  *)
    echo "Unknown deployment mode '${MODE}'. Use: agent_engine | cloud_run | agents_cli" >&2
    exit 1
    ;;
esac
