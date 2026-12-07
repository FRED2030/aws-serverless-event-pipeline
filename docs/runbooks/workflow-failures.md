# Runbook: order workflow failures

**Alarm:** `eventflow-<env>-workflow-failed`

## What it means

The risk check kept failing after 3 retries with backoff. The workflow caught the error, marked the order `FAILED` (with the error name as `reason`) and ended in the `OrderFailed` state. A business rejection (`REJECTED`) is a normal outcome and does **not** trigger this alarm.

## Triage

1. Step Functions console, state machine `eventflow-<env>-order`, filter **Failed**. The execution graph shows which state failed and the error.
2. `TransientRiskServiceError` with customer IDs starting `chaos-` is the built-in fault injection (used by the smoke test), not an incident.
3. Otherwise look at the risk function logs for the order:
   ```
   fields @timestamp, message, exception | filter order_id = "<order_id>"
   ```

## Recover

After fixing the cause, re-run the affected orders. Each step only sets the order's status, so re-running is safe:

```bash
aws stepfunctions start-execution --state-machine-arn <arn> \
  --input "$(aws stepfunctions describe-execution --execution-arn <failed-execution-arn> --query input --output text)"
```

For many orders, replay the time window from the EventBridge archive (see [dlq-not-empty.md](dlq-not-empty.md)).
