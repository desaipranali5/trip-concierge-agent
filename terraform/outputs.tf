output "runtime_service_account_email" {
  description = "Least-privilege service account email running the agent."
  value       = google_service_account.agent_runtime.email
}

output "artifact_registry_repository" {
  description = "Artifact Registry repository URI for container builds."
  value       = google_artifact_registry_repository.agent_repo.name
}

output "partner_api_secret_name" {
  description = "Secret Manager secret resource name (populate versions out-of-band)."
  value       = google_secret_manager_secret.partner_api_key.id
}

output "cloud_run_service_uri" {
  description = "URI of the deployed Cloud Run service."
  value       = google_cloud_run_v2_service.agent_service.uri
}
