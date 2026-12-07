# Runbook: Lambda function errors

**Alarms:** `eventflow-<env>-ingest-errors`, `-processor-errors`, `-risk-errors`

## What it means

| Function | Effect of errors |
|---|---|
| `ingest` | Unhandled errors are already turned into a 500 by the handler, so this alarm means a crash *outside* the handler (import error, timeout, out of memory). Check `api-5xx` too. |
| `processor` | Per-record failures are reported to SQS and retried, so this alarm means the whole invocation failed (timeout, import error). Records will retry and may reach the DLQ. |
| `risk` | Step Functions retries, then marks the order FAILED. Expected for `chaos-` customers. |

## Triage

1. Logs Insights on `/aws/lambda/eventflow-<env>-<function>`:
   ```
   fields @timestamp, message, exception, order_id
   | filter level = "ERROR" or @message like /Task timed out|Runtime\./
   | sort @timestamp desc | limit 50
   ```
2. X-Ray (active tracing is on): open a failed trace to see which AWS call was slow or failed.
3. Correlate with the last deploy time.

## Fix

Roll back the deploy or fix forward. The queue holds orders meanwhile, so a short processor outage loses nothing; redrive the DLQ afterwards if needed.
