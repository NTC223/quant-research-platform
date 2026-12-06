{{- define "platform.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "platform.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else if .Values.nameOverride }}
{{- $name := .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- else }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}

{{- define "platform.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "platform.labels" -}}
helm.sh/chart: {{ include "platform.chart" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "platform.namespace" -}}
{{- .Release.Namespace }}
{{- end }}

{{- define "platform.frontend.selectorLabels" -}}
app.kubernetes.io/name: frontend
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "platform.api.selectorLabels" -}}
app.kubernetes.io/name: api
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "platform.apiInternal.selectorLabels" -}}
app.kubernetes.io/name: api-internal
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "platform.worker.selectorLabels" -}}
app.kubernetes.io/name: worker
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "platform.database.selectorLabels" -}}
app.kubernetes.io/name: postgres
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "platform.redis.selectorLabels" -}}
app.kubernetes.io/name: redis
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "platform.frontend.labels" -}}
{{ include "platform.labels" . }}
{{ include "platform.frontend.selectorLabels" . }}
{{- end }}

{{- define "platform.api.labels" -}}
{{ include "platform.labels" . }}
{{ include "platform.api.selectorLabels" . }}
{{- end }}

{{- define "platform.apiInternal.labels" -}}
{{ include "platform.labels" . }}
{{ include "platform.apiInternal.selectorLabels" . }}
{{- end }}

{{- define "platform.worker.labels" -}}
{{ include "platform.labels" . }}
{{ include "platform.worker.selectorLabels" . }}
{{- end }}

{{- define "platform.database.labels" -}}
{{ include "platform.labels" . }}
{{ include "platform.database.selectorLabels" . }}
{{- end }}

{{- define "platform.redis.labels" -}}
{{ include "platform.labels" . }}
{{ include "platform.redis.selectorLabels" . }}
{{- end }}

{{- define "platform.api.deploymentName" -}}api-deployment{{- end }}
{{- define "platform.api.serviceName" -}}api-service{{- end }}
{{- define "platform.api.secretName" -}}api-secret{{- end }}
{{- define "platform.api.configmapName" -}}api-configmap{{- end }}
{{- define "platform.api.ingressName" -}}api-serv-ingress{{- end }}
{{- define "platform.apiInternal.deploymentName" -}}api-internal-deployment{{- end }}
{{- define "platform.apiInternal.serviceName" -}}api-internal-service{{- end }}

{{- define "platform.frontend.deploymentName" -}}frontend-deployment{{- end }}
{{- define "platform.frontend.serviceName" -}}frontend-service{{- end }}
{{- define "platform.frontend.secretName" -}}frontend-secret{{- end }}
{{- define "platform.frontend.configmapName" -}}frontend-configmap{{- end }}
{{- define "platform.frontend.ingressName" -}}frontend-serv-ingress{{- end }}

{{- define "platform.worker.deploymentName" -}}alpha-worker{{- end }}
{{- define "platform.worker.serviceName" -}}alpha-worker{{- end }}
{{- define "platform.worker.configmapName" -}}worker-configmap{{- end }}
{{- define "platform.worker.secretName" -}}worker-secret{{- end }}

{{- define "platform.configs.configmapName" -}}alpha-configs{{- end }}

{{- define "platform.configs.glob" -}}{{ .Values.configsConfigmap.sourceDir }}/**/*.{yaml,yml}{{- end }}

{{- define "platform.configs.relPath" -}}{{ trimPrefix (printf "%s/" .root.Values.configsConfigmap.sourceDir) .path }}{{- end }}

{{- define "platform.configs.key" -}}{{ include "platform.configs.relPath" . | replace "/" "__" }}{{- end }}

{{- define "platform.configs.items" -}}
{{- $ctx := . }}
{{- range $path, $_ := .Files.Glob (include "platform.configs.glob" .) }}
- key: {{ include "platform.configs.key" (dict "root" $ctx "path" $path) }}
  path: {{ include "platform.configs.relPath" (dict "root" $ctx "path" $path) }}
{{- end }}
{{- end }}

{{- define "platform.database.statefulsetName" -}}postgres{{- end }}
{{- define "platform.database.serviceName" -}}postgres-service{{- end }}
{{- define "platform.database.secretName" -}}postgres-secret{{- end }}
{{- define "platform.database.pvcName" -}}postgres-pvc{{- end }}
{{- define "platform.database.pvName" -}}postgres-pv{{- end }}
{{- define "platform.database.storageClassName" -}}nfs-storage{{- end }}

{{- define "platform.redis.statefulsetName" -}}redis{{- end }}
{{- define "platform.redis.serviceName" -}}redis{{- end }}
{{- define "platform.redis.configmapName" -}}redis-config{{- end }}
{{- define "platform.redis.pvcName" -}}redis-pvc{{- end }}

{{- define "platform.serviceAccountName" -}}
{{- if and .Values.rbac.enabled .Values.rbac.serviceaccount.create -}}
{{-   default (printf "%s-sa" (include "platform.fullname" .)) .Values.rbac.serviceaccount.name -}}
{{- else -}}
{{-   "default" -}}
{{- end -}}
{{- end -}}

{{- define "platform.common.serviceAccount" -}}
serviceAccountName: {{ include "platform.serviceAccountName" . }}
{{- end }}

{{- define "platform.gatedAnnotations" -}}
{{- $annotations := .annotations -}}
{{- if not .root.Values.ingress.oauth2ProxyGate -}}
{{- $annotations = omit $annotations "nginx.ingress.kubernetes.io/auth-url" "nginx.ingress.kubernetes.io/auth-signin" "nginx.ingress.kubernetes.io/auth-response-headers" -}}
{{- end -}}
{{- if $annotations -}}
{{- toYaml $annotations -}}
{{- end -}}
{{- end }}
