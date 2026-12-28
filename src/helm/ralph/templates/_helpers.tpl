{{/*
Expand the name of the chart.
*/}}
{{- define "ralph.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
We truncate at 63 chars because some Kubernetes name fields are limited to this (by the DNS naming spec).
If release name contains chart name it will be used as a full name.
*/}}
{{- define "ralph.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "ralph.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "ralph.labels" -}}
helm.sh/chart: {{ include "ralph.chart" . }}
{{ include "ralph.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "ralph.selectorLabels" -}}
app.kubernetes.io/name: {{ include "ralph.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app: ralph
service: app
{{- end }}

{{/*
Replica count used for PDB: HPA minReplicas when autoscaling, else replicaCount.
*/}}
{{- define "ralph.pdbReplicas" -}}
{{- if .Values.autoscaling.enabled -}}
{{- .Values.autoscaling.minReplicas | int -}}
{{- else -}}
{{- .Values.replicaCount | int -}}
{{- end -}}
{{- end }}

{{/*
Pod-level securityContext. hardening.enabled fills defaults when values are empty.
*/}}
{{- define "ralph.podSecurityContext" -}}
{{- if and .Values.hardening.enabled (empty .Values.podSecurityContext) -}}
runAsNonRoot: true
runAsUser: {{ .Values.hardening.runAsUser | default 1000 }}
fsGroup: {{ .Values.hardening.runAsGroup | default 1000 }}
{{- else -}}
{{- toYaml .Values.podSecurityContext -}}
{{- end -}}
{{- end }}

{{/*
Container securityContext. hardening.enabled fills defaults when values are empty.
*/}}
{{- define "ralph.containerSecurityContext" -}}
{{- if and .Values.hardening.enabled (empty .Values.securityContext) -}}
runAsNonRoot: true
runAsUser: {{ .Values.hardening.runAsUser | default 1000 }}
runAsGroup: {{ .Values.hardening.runAsGroup | default 1000 }}
allowPrivilegeEscalation: false
capabilities:
  drop:
    - ALL
{{- if .Values.hardening.readOnlyRootFilesystem }}
readOnlyRootFilesystem: true
{{- end }}
{{- else -}}
{{- toYaml .Values.securityContext -}}
{{- end -}}
{{- end }}

{{/*
Container resources. hardening.enabled fills defaults when values are empty.
*/}}
{{- define "ralph.resources" -}}
{{- if and .Values.hardening.enabled (empty .Values.resources) -}}
{{- toYaml .Values.hardening.resources -}}
{{- else -}}
{{- toYaml .Values.resources -}}
{{- end -}}
{{- end }}

{{/*
uvicorn command. hardening.enabled appends --forwarded-allow-ips unless already set.
*/}}
{{- define "ralph.podCommand" -}}
{{- $cmd := list -}}
{{- range .Values.podCommand -}}
{{- $cmd = append $cmd . -}}
{{- end -}}
{{- if and .Values.hardening.enabled .Values.hardening.forwardedAllowIps -}}
{{- $has := false -}}
{{- range $cmd -}}
{{- if eq . "--forwarded-allow-ips" -}}{{- $has = true -}}{{- end -}}
{{- end -}}
{{- if not $has -}}
{{- $cmd = append $cmd "--forwarded-allow-ips" -}}
{{- $cmd = append $cmd (.Values.hardening.forwardedAllowIps | toString) -}}
{{- end -}}
{{- end -}}
{{- toYaml $cmd -}}
{{- end }}
