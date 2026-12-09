variable "project_id" {
  description = "Google Cloud project ID where the Travel Planner ADK agent resources will be provisioned."
  type        = string
}

variable "region" {
  description = "Google Cloud region for Vertex AI Agent Engine, Cloud Run, and Cloud SQL."
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Base name for the Travel Planner agent service and related resources."
  type        = string
  default     = "travel-planner-agent"
}

variable "enable_cloud_sql" {
  description = "Provision a Cloud SQL PostgreSQL instance for persistent DatabaseSessionService storage."
  type        = bool
  default     = true
}

variable "container_image" {
  description = "Container image URI pushed to Artifact Registry for Cloud Run deployment."
  type        = string
  default     = ""
}
