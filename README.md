# EventFlow: event-driven order pipeline on AWS serverless

[![ci](https://github.com/FRED2030/aws-serverless-event-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/FRED2030/aws-serverless-event-pipeline/actions/workflows/ci.yml)

An order API that answers in milliseconds and never loses an order. The API only validates and **queues** each order. Everything after that runs asynchronously: a consumer stores the order exactly once and publishes an event, and that event starts a **Step Functions** workflow that runs a risk check and records the decision.

Every hop is **at-least-once**, so every step is **idempotent**. Failures retry with backoff, then land in **dead-letter queues** with alarms and runbooks. Nothing is lost, and nothing is processed twice.

The whole stack is **Terraform**: least-privilege IAM per function, one customer-managed KMS key for all data at rest, X-Ray tracing, structured JSON logs, CloudWatch alarms and a dashboard. CI tests the handlers against **moto** and lints and scans the Terraform, with **no AWS credentials**.

## Live demo

The stack is deployed on AWS (`ap-northeast-1`):

**API:** https://9304d1tdij.execute-api.ap-northeast-1.amazonaws.com

```bash
API=https://9304d1tdij.execute-api.ap-northeast-1.amazonaws.com

# Place an order: 202 Accepted with an order_id
curl -s -X POST "$API/orders" -H 'content-type: application/json' \
  -d '{"customer_id":"cust-demo","currency":"EUR","items":[{"sku":"BOOK-1","quantity":2,"unit_price":"19.99"}]}'

# Poll until the workflow has decided: APPROVED
curl -s "$API/orders/<order_id>"
```

`NOT_FOUND` means "still queued": the API answers straight away, and the decision follows asynchronously. That takes a few seconds when warm, and up to about 20 seconds after idle (Lambda cold starts plus queue polling).

Try `"unit_price":"9999.99"` for a `REJECTED` order (over the risk limit), or a `customer_id` starting with `chaos-` to watch retries end in `FAILED`. Or run the whole end-to-end check: `python scripts/smoke_test.py $API`.

The demo API is public and rate-limited (50 requests/s). It may be taken down at any time to keep costs at zero.

## Architecture

```mermaid
flowchart LR
    C[Client] -->|POST /orders| A[API Gateway<br/>HTTP API]
    A --> I[λ ingest<br/>validate + queue]
    I -->|202 Accepted| C
    I --> Q[(SQS orders)]
    Q -->|batches, partial failures| P[λ processor<br/>store once + publish]
    Q -.->|5 failed attempts| DLQ[(SQS DLQ)]
    P --> D[(DynamoDB orders)]
    P -->|OrderAccepted| B{{EventBridge bus<br/>+ 7-day archive}}
    B -->|rule| S[[Step Functions<br/>order workflow]]
    B -.->|undeliverable| EDLQ[(SQS events DLQ)]
    S --> R[λ risk check]
    S -->|APPROVED / REJECTED / FAILED| D
    C -->|GET /orders/id| A
```

```mermaid
stateDiagram-v2
    [*] --> CheckRisk
    CheckRisk --> Decide: decision
    CheckRisk --> CheckRisk: retry 3x, backoff + jitter
    CheckRisk --> MarkFailed: still failing (Catch)
    Decide --> MarkApproved: APPROVE
    Decide --> MarkRejected: REJECT
    MarkApproved --> [*]
    MarkRejected --> [*]
    MarkFailed --> OrderFailed
    OrderFailed --> [*]
```

| Order status | Set by | Meaning |
|---|---|---|
| *(404 NOT_FOUND)* | | Queued, not processed yet; poll again |
| `ACCEPTED` | processor | Stored, event published, workflow running |
| `APPROVED` / `REJECTED` | workflow | Risk decision, with `reason` |
| `FAILED` | workflow | Risk check failed after retries ([runbook](docs/runbooks/workflow-failures.md)) |

## Design decisions

| Decision | Why |
|---|---|
| **API only queues** | A traffic spike fills the queue instead of overloading DynamoDB or the workflow. The API's latency and availability don't depend on anything downstream. |
| **Idempotency key → deterministic order ID** | A client that retries a timed-out `POST` with the same `Idempotency-Key` gets the same `order_id` (UUIDv5), and the processor's conditional write stores it once. |
| **Conditional write + `event_published` flag** | If the processor crashes between writing the order and publishing the event, the retry sees the flag still `false` and publishes, instead of skipping a "duplicate" and losing the event. A unit test reproduces exactly this crash. |
| **Partial batch failures** | `ReportBatchItemFailures`: one poison message is retried alone, not with the 9 good messages in its batch. After 5 attempts it goes to the DLQ. |
| **Bounded concurrency** | SQS `maximum_concurrency = 5` protects DynamoDB and downstream systems, and API stage throttling protects the queue. |
| **Business rejection ≠ error** | `REJECTED` is a normal end state. Only technical failures go through Retry → Catch → `FAILED` and raise an alarm. |
| **Money as integer cents** | No floats anywhere (API, queue, DynamoDB, events). `3 × 0.10` is exactly `30`. |
| **EventBridge archive** | After fixing a bug, replay the affected time window. Every workflow step is idempotent, so a replay is safe. |
| **One package, no dependencies** | `boto3` is part of the Lambda runtime. The zip is a few KB, so cold starts are fast and there is no supply chain to patch. |

## Security

- **IAM: one role per function**, each with only the actions it calls, on specific ARNs (`sqs:SendMessage` on one queue, `dynamodb:GetItem` on one table, ...). Trust policies are restricted with `aws:SourceAccount`.
- **One customer-managed KMS key** (rotation on) encrypts DynamoDB, all SQS queues, CloudWatch log groups, the alarm topic and Lambda environment variables. The key policy names each AWS service that may use it.
- **DynamoDB point-in-time recovery**, and deletion protection in `prod`.
- **Checkov: 182 passed, 0 failed.** Every skipped check has a written reason in the code: no VPC because no private resources are called, no reserved concurrency because concurrency is bounded per trigger instead, and so on.
- The demo API has no authentication; it is protected by throttling. The route has a comment saying where a JWT authorizer goes.

## Observability

| | |
|---|---|
| **Logs** | One JSON object per line. `order_id` is bound in every function, so one Logs Insights query follows an order across the API, processor and workflow. |
| **Traces** | X-Ray active tracing on all functions and the state machine |
| **Alarms** (SNS, email optional) | Orders DLQ not empty · events DLQ not empty · backlog older than 5 minutes · API 5xx · workflow failed · errors per function |
| **Runbooks** | [`docs/runbooks`](docs/runbooks): every alarm description links to one |
| **Dashboard** | API traffic and p50/p99 latency, queue depth and age, DLQ, workflow outcomes, function errors and p99 duration |

## Run it

### Locally (no AWS account needed)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
make install
make check       # ruff + pytest (moto) + terraform validate + tflint + checkov
```

The tests run against **moto**, an in-memory AWS. They cover duplicate delivery, the crash between write and publish, a poison message inside a good batch, rejected events, the `Decimal` round-trip from DynamoDB, and the state machine graph (every state reachable, every transition valid, retries match the errors the code raises).

### On AWS

```bash
cp infra/terraform.tfvars.example infra/terraform.tfvars   # set region, alarm email
make deploy      # terraform apply
make smoke       # end-to-end test against the deployed API
make destroy
```

`make smoke` checks the whole path for an approved order, a rejected order (over the limit) and a failed one (a `chaos-` customer ID triggers the fault injection, so you can watch the retries and the Catch path in the Step Functions console). It also checks that the idempotency key works.

**Cost:** everything is pay-per-request (Lambda, HTTP API, SQS, DynamoDB on-demand, EventBridge, Step Functions Standard). Idle, the stack costs about **$1/month**, which is the KMS key. A smoke test run costs fractions of a cent.

## Repository layout

```
src/eventflow/       Lambda code: ingest, processor, risk, validation, JSON logging
tests/               pytest + moto, including state machine graph checks
infra/               Terraform: API, Lambda, SQS, DynamoDB, EventBridge, Step Functions, KMS, alarms
infra/statemachine/  Amazon States Language definition
docs/runbooks/       One runbook per alarm
scripts/             Smoke test for a deployed stack
```
