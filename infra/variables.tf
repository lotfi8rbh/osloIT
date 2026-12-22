variable "subscription_id" {
  description = "Azure subscription to deploy into"
  type        = string
}

variable "name" {
  description = "Base name of the resources (the CD workflow expects oslo-bikes)"
  type        = string
  default     = "oslo-bikes"
}

variable "location" {
  type    = string
  default = "norwayeast"
}

variable "image" {
  description = "First image to run, e.g. ghcr.io/lotfi8rbh/osloit:<commit sha>"
  type        = string
}

variable "use_postgres" {
  description = "Create a managed PostgreSQL server (costs money) instead of SQLite"
  type        = bool
  default     = false
}

variable "postgres_suffix" {
  description = "Makes the server name globally unique"
  type        = string
  default     = "db-change-me"
}
