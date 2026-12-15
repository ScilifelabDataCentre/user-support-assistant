{{/*
Shared names and labels, used by all templates.

Steps:
  1. Names: the release's base name, and one name per component
  2. Labels: on every resource, and the selector labels of one component
  3. Database addresses the app connects to (in the chart, or outside it)
  4. Security settings shared by all containers
*/}}

{{/* Step 1: Names: the release's base name, e.g. "user-support" for helm install user-support ... */}}
{{- define "usa.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{/* Name of one component: call with (dict "root" $ "component" "app") */}}
{{- define "usa.componentName" -}}
{{- printf "%s-%s" (include "usa.fullname" .root | trunc 50 | trimSuffix "-") .component -}}
{{- end -}}

{{/* Step 2: Labels on every resource of one component */}}
{{- define "usa.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .root.Chart.Name .root.Chart.Version }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
app.kubernetes.io/version: {{ .root.Chart.AppVersion | quote }}
{{ include "usa.selectorLabels" . }}
{{- end -}}

{{/* Labels that select the pods of one component (never change them after the first install) */}}
{{- define "usa.selectorLabels" -}}
app.kubernetes.io/name: {{ .root.Chart.Name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{/* Step 3: Database addresses the app connects to */}}
{{- define "usa.qdrantUrl" -}}
{{- if .Values.qdrant.enabled -}}
http://{{ include "usa.componentName" (dict "root" . "component" "qdrant") }}:6333
{{- else -}}
{{- required "qdrant.externalUrl is required when qdrant.enabled is false" .Values.qdrant.externalUrl -}}
{{- end -}}
{{- end -}}

{{- define "usa.postgresHost" -}}
{{- if .Values.postgres.enabled -}}
{{ include "usa.componentName" (dict "root" . "component" "postgres") }}
{{- else -}}
{{- required "postgres.externalHost is required when postgres.enabled is false" .Values.postgres.externalHost -}}
{{- end -}}
{{- end -}}

{{- define "usa.postgresPort" -}}
{{- if .Values.postgres.enabled -}}5432{{- else -}}{{ .Values.postgres.externalPort }}{{- end -}}
{{- end -}}

{{/* Step 4: Security settings of every container: no root, no extra privileges */}}
{{- define "usa.containerSecurityContext" -}}
allowPrivilegeEscalation: false
capabilities:
  drop: ["ALL"]
{{- end -}}
