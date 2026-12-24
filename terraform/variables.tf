variable "project_id" {
  description = "GCP project ID for deploying the Trip Concierge Agent."
  type        = string
}

variable "region" {
  description = "Primary GCP region for Artifact Registry and Cloud Run."
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Name of the Cloud Run service and supporting resources."
  type        = string
  default     = "trip-concierge-agent"
}

variable "container_image" {
  description = "Fully qualified container image URI to deploy to Cloud Run."
  type        = string
  default     = "us-central1-docker.pkg.dev/example-project/trip-concierge/agent:latest"
}

variable "partner_api_secret_id" {
  description = "Secret Manager secret ID holding the simulated partner API credential."
  type        = string
  default     = "trip-concierge-partner-api-key"
}
