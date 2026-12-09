# =============================================================================
# Travel Planner ADK Agent — Google Cloud Infrastructure as Code (Terraform)
# Provisions:
#   1. Required GCP APIs (Vertex AI, Secret Manager, DLP, Cloud Trace, Cloud Run, Cloud SQL)
#   2. Least-privilege Service Account & IAM role bindings
#   3. Google Cloud Secret Manager secret containers (zero hardcoded values)
#   4. Artifact Registry repository + GCS staging bucket for ADK / Agent Engine
#   5. Optional Cloud SQL PostgreSQL instance for persistent ADK DatabaseSessionService
#   6. Cloud Run v2 service wired with Secret Manager env injection
# =============================================================================

locals {
  required_apis = toset([
    "aiplatform.googleapis.com",
    "secretmanager.googleapis.com",
    "dlp.googleapis.com",
    "cloudtrace.googleapis.com",
    "logging.googleapis.com",
    "run.googleapis.com",
    "artifactregistry.googleapis.com",
    "sqladmin.googleapis.com",
    "modelarmor.googleapis.com",
  ])

  secret_ids = toset([
    "google-api-key",
    "session-db-url",
    "weather-api-key",
    "flight-api-key",
    "hotel-api-key",
  ])

  agent_iam_roles = toset([
    "roles/aiplatform.user",
    "roles/secretmanager.secretAccessor",
    "roles/dlp.user",
    "roles/cloudtrace.agent",
    "roles/logging.logWriter",
    "roles/cloudsql.client",
  ])
}

resource "google_project_service" "enabled_apis" {
  for_each           = local.required_apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# Least-privilege runtime identity for the Travel Planner agent
resource "google_service_account" "agent_runtime" {
  account_id   = "${var.service_name}-sa"
  display_name = "Travel Planner ADK Agent Runtime Service Account"
  depends_on   = [google_project_service.enabled_apis]
}

resource "google_project_iam_member" "agent_roles" {
  for_each = local.agent_iam_roles
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.agent_runtime.email}"
}

# Secure Secret Manager secret containers (populate versions via `gcloud secrets versions add`)
resource "google_secret_manager_secret" "agent_secrets" {
  for_each   = local.secret_ids
  secret_id  = each.value
  depends_on = [google_project_service.enabled_apis]

  replication {
    auto {}
  }

  labels = {
    app        = var.service_name
    managed_by = "terraform"
  }
}

# Artifact Registry repository for agent container builds
resource "google_artifact_registry_repository" "agent_repo" {
  location      = var.region
  repository_id = var.service_name
  description   = "Container images for the Travel Planner ADK agent"
  format        = "DOCKER"
  depends_on    = [google_project_service.enabled_apis]
}

# Staging bucket required by `adk deploy agent_engine`
resource "google_storage_bucket" "agent_engine_staging" {
  name                        = "${var.project_id}-${var.service_name}-staging"
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = false
}

# Persistent PostgreSQL backend for ADK DatabaseSessionService
resource "google_sql_database_instance" "session_store" {
  count               = var.enable_cloud_sql ? 1 : 0
  name                = "${var.service_name}-sessions"
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = false
  depends_on          = [google_project_service.enabled_apis]

  settings {
    tier = "db-f1-micro"
    backup_configuration {
      enabled = true
    }
  }
}

resource "google_sql_database" "adk_sessions_db" {
  count    = var.enable_cloud_sql ? 1 : 0
  name     = "travel_planner_sessions"
  instance = google_sql_database_instance.session_store[0].name
}

# Cloud Run service (deployed when var.container_image is supplied)
resource "google_cloud_run_v2_service" "travel_planner" {
  count      = var.container_image != "" ? 1 : 0
  name       = var.service_name
  location   = var.region
  depends_on = [
    google_project_service.enabled_apis,
    google_secret_manager_secret.agent_secrets,
  ]

  template {
    service_account = google_service_account.agent_runtime.email

    containers {
      image = var.container_image

      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.region
      }
      env {
        name  = "GOOGLE_GENAI_USE_ENTERPRISE"
        value = "TRUE"
      }
      env {
        name  = "USE_SECRET_MANAGER"
        value = "TRUE"
      }
      env {
        name  = "ENABLE_CLOUD_DLP"
        value = "TRUE"
      }
      env {
        name  = "ENABLE_CLOUD_TRACE"
        value = "TRUE"
      }
      env {
        name = "SESSION_DB_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.agent_secrets["session-db-url"].secret_id
            version = "latest"
          }
        }
      }
    }
  }
}
