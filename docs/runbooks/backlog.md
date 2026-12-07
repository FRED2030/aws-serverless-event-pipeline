# Runbook: orders backlog growing

**Alarm:** `eventflow-<env>-orders-backlog-age` (oldest queued order older than 5 minutes)

## What it means

Orders are being accepted (the API still returns 202) but not processed fast enough. Customers see `NOT_FOUND` when they poll their order.

## Triage

1. Dashboard `eventflow-<env>`: is **backlog** rising while **processor errors** are flat? Then it is a capacity problem. Are errors rising too? Then see [function-errors.md](function-errors.md).
2. Is the processor throttled? Check `Throttles` and `ConcurrentExecutions` for `eventflow-<env>-processor`.
3. Is the event source mapping enabled?
   ```bash
   aws lambda list-event-source-mappings --function-name eventflow-<env>-processor --query 'EventSourceMappings[].State'
   ```

## Fix

- **Traffic spike**: raise `processor_max_concurrency` and apply. The queue absorbs the spike meanwhile; that is its job.
- **Mapping disabled**: `aws lambda update-event-source-mapping --uuid <uuid> --enabled`.
- **Slow downstream**: check DynamoDB and EventBridge throttling metrics before raising concurrency, or the extra load makes it worse.
