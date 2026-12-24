locals {
  required_apis = toset([
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudtrace.googleapis.com",
    "dlp.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
  ])

  runtime_roles = toset([
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/dlp.user",
  ])
}

resource "google_project_service" "apis" {
  for_each           = local.required_apis
  service            = each.value
  disable_on_destroy = false
}

resource "google_service_account" "agent_runtime" {
  account_id   = "${var.service_name}-sa"
  display_name = "Trip Concierge Agent Runtime Service Account"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "runtime_roles" {
  for_each = local.runtime_roles
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.agent_runtime.email}"
}

resource "google_secret_manager_secret" "partner_api_key" {
  secret_id = var.partner_api_secret_id
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

# Least-privilege secret access scoped strictly to this single secret.
resource "google_secret_manager_secret_iam_member" "runtime_secret_accessor" {
  secret_id = google_secret_manager_secret.partner_api_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}

resource "google_artifact_registry_repository" "agent_repo" {
  location      = var.region
  repository_id = var.service_name
  description   = "Container images for the Trip Concierge Agent"
  format        = "DOCKER"
  depends_on    = [google_project_service.apis]
}

resource "google_cloud_run_v2_service" "agent_service" {
  name     = var.service_name
  location = var.region
  ingress  = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"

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
        value = "global"
      }
      env {
        name  = "SESSION_BACKEND"
        value = "vertex"
      }
      env {
        name  = "ENABLE_CLOUD_TRACE"
        value = "true"
      }
      env {
        name  = "ENABLE_CLOUD_DLP"
        value = "true"
      }
      env {
        name  = "PARTNER_API_SECRET_ID"
        value = google_secret_manager_secret.partner_api_key.secret_id
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.runtime_secret_accessor,
  ]
}

resource "google_logging_metric" "guardrail_blocks" {
  name   = "${var.service_name}_guardrail_blocks"
  filter = "jsonPayload.event=\"guardrail_blocked_prompt\""
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
  }
}
