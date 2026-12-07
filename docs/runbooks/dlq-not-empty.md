# Runbook: dead-letter queue not empty

**Alarms:** `eventflow-<env>-orders-dlq-not-empty`, `eventflow-<env>-events-dlq-not-empty`

## What it means

| Queue | A message lands here when |
|---|---|
| `orders-dlq` | the processor failed the same order 5 times (bad payload, a bug, or DynamoDB/EventBridge errors) |
| `events-dlq` | EventBridge could not start the workflow for 1 hour / 20 attempts (missing permission, workflow deleted) |

No order is lost: messages stay in the DLQ for 14 days. But these orders are stuck until someone acts.

## Triage

1. Look at one message:
   ```bash
   aws sqs receive-message --queue-url "$(terraform -chdir=infra output -raw orders_dlq_url)" \
     --max-number-of-messages 1 --visibility-timeout 30 --attribute-names All
   ```
2. Find why it failed. Every processor log line carries `order_id` and `message_id`:
   ```
   fields @timestamp, message, exception
   | filter order_id = "<order_id>" and level = "ERROR"
   | sort @timestamp desc
   ```
   (CloudWatch Logs Insights on `/aws/lambda/eventflow-<env>-processor`)
3. For `events-dlq`, the message attributes `ERROR_CODE` and `ERROR_MESSAGE` say why EventBridge gave up.

## Fix and recover

- **Bad payload** (cannot ever succeed): record the order_id, then delete the message.
- **Bug or outage** (would succeed now): deploy the fix, then redrive. The processor is idempotent, so a redrive never creates duplicates:
  ```bash
  aws sqs start-message-move-task --source-arn <orders-dlq-arn>
  ```
- **events-dlq**: fix the permission/target, then replay from the event archive for the affected window:
  ```bash
  aws events start-replay --replay-name fix-$(date +%s) \
    --event-source-arn <bus-arn> --event-start-time <from> --event-end-time <to> \
    --destination Arn=<bus-arn>
  ```
  Workflow steps are idempotent, so replaying an order that already succeeded only rewrites the same status.
