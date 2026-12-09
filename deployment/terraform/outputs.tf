output "agent_service_account_email" {
  description = "Least-privilege service account email for the Travel Planner agent."
  value       = google_service_account.agent_runtime.email
}

output "staging_bucket_uri" {
  description = "GCS staging bucket URI for `adk deploy agent_engine`."
  value       = "gs://${google_storage_bucket.agent_engine_staging.name}"
}

output "artifact_registry_repo" {
  description = "Artifact Registry Docker repository URL."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.agent_repo.repository_id}"
}

output "secret_ids" {
  description = "Provisioned Google Cloud Secret Manager secret IDs."
  value       = [for s in google_secret_manager_secret.agent_secrets : s.secret_id]
}
