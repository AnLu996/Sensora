variable "project" {
  description = "Prefijo del proyecto"
  type        = string
}

variable "environment" {
  description = "Entorno de despliegue (local | academy)"
  type        = string
}

variable "dlq_name" {
  description = "Nombre de la cola Dead Letter Queue (SQS)"
  type        = string
}

variable "lambda_function_names" {
  description = "Mapa lógico -> nombre completo de las funciones Lambda a monitorear"
  type        = map(string)
}

variable "p99_latency_threshold_ms" {
  description = "Umbral de latencia p99 en milisegundos para la alarma de ingesta"
  type        = number
  default     = 3000
}

variable "alarm_actions" {
  description = "ARNs (SNS) a notificar cuando una alarma se activa"
  type        = list(string)
  default     = []
}
