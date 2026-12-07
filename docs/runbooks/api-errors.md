# Runbook: order API returning 5xx

**Alarm:** `eventflow-<env>-api-5xx` (more than 5 server errors per minute, 2 of 5 minutes)

## What it means

Clients cannot place or read orders. 4xx responses (validation) do not trigger this alarm; only server-side failures do.

## Triage

1. API access logs (`/aws/apigateway/eventflow-<env>`): is `integrationErr` set? Then the ingest function is failing or timing out.
   ```
   fields @timestamp, routeKey, status, integrationErr
   | filter status >= 500
   | stats count() by routeKey, integrationErr
   ```
2. Ingest function logs: `level = "ERROR"` lines contain the exception, and `request_id` matches the access log.
3. Common causes: SQS `SendMessage` denied (KMS key policy or role changed), DynamoDB throttling on `GET`, or a bad deploy.

## Fix

- **Bad deploy**: roll back by applying the previous commit (`terraform apply` from that commit).
- **Permissions**: compare the role policy with `infra/lambda.tf`; run `terraform plan` to detect drift.
- **Throttling (status 429, not 5xx)**: expected under abuse; raise `api_throttle` only if the traffic is legitimate.
