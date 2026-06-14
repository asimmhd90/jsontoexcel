# JSON to Excel Utility (Cloud-Native Enterprise Edition)

A high-performance, distributed, and secure utility to convert deeply nested JSON files into Microsoft Excel (`.xlsx`) format. Designed specifically for enterprise workloads, AWS EKS, and multi-core parallelism.

## Features
- **Multi-Core Parallelism:** Utilizes Node.js/Bun Web Workers to parallelize conversions across all available CPU cores (leaving 2 cores for the OS).
- **Streaming & Low Memory:** Built on `exceljs` Stream Writers. It buffers data and streams it directly to the disk/S3, safely handling JSON files up to 50MB without running out of RAM.
- **Enterprise Observability:** Native OpenTelemetry (OTel) context propagation across main threads and worker threads, paired with `pino` JSON structured logging.
- **Cloud-Native Deployments:** Native integrations with AWS SQS for event-driven processing and AWS S3 for direct fetching and saving.
- **Security Hardened:** Protects against SSRF (blocks local/metadata IP addresses), DoS (size and nested depth limits), and CSV/Formula Injection (sanitizes `=, +, -, @` prefixes).
- **Graceful Shutdowns:** Kubernetes-ready. Traps `SIGTERM` to allow in-flight S3 uploads to finish before exiting.
- **Poison Pill Handling:** Automatically detects unrecoverable security/syntax errors and deletes the SQS message to prevent infinite retry loops.

---

## 🚀 Installation & Setup

1. **Prerequisites:** Ensure you have [Bun](https://bun.sh/) installed.
2. **Install Dependencies:**
   ```bash
   bun install
   ```
3. **AWS Credentials:** If using SQS/S3 features, ensure your AWS environment variables are set (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`).

---

## 💻 Usage Modes

This utility supports three operational modes depending on your architecture:

### 1. Single File/URL Mode (Standalone)
Quickly convert a single file or a remote HTTP URL directly to an Excel file.
```bash
bun run src/index.ts ./my_data.json ./output.xlsx
bun run src/index.ts https://api.example.com/data.json ./output.xlsx
```

### 2. Local Watcher Daemon (File System)
Watches a local directory for incoming `.json` files. As soon as a file is dropped, it is queued into the multi-core Worker Pool.
```bash
bun run src/index.ts --watch-local ./input_directory ./output_directory
```

### 3. Cloud Daemon (AWS SQS + S3)
Designed for AWS EKS. Listens to an SQS Queue for S3 `ObjectCreated` events. It streams the JSON directly from the input S3 bucket, converts it, and streams the `.xlsx` directly to the output S3 bucket.
```bash
bun run src/index.ts --watch-sqs https://sqs.us-east-1.amazonaws.com/123/MyQueue my-output-bucket
```

---

## 📦 Compiling to a Single Executable

If you only need the **Single File/URL Mode**, you can compile the entire application into a standalone binary (no Node.js or Bun required on the target machine):

```bash
bun build --compile src/index.ts --outfile jsontoexcel
```
*Note: Due to compiler constraints with native Web Workers, the standalone executable cannot be used for the Local/Cloud Watcher Daemons.*

---

## 🛠️ Configuration & Environment Variables

The application uses **Zod** to strictly validate configuration on boot. It will *Fail Fast* if misconfigured.

| Variable | Description |
|---|---|
| `AWS_REGION` | AWS Region for S3 and SQS. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | (Optional) OTLP HTTP endpoint for distributed traces (e.g., `http://localhost:4318/v1/traces`). If unset, spans log to the console. |
| `LOG_LEVEL` | (Optional) Pino log level. Defaults to `info`. |

---

## 🧠 Architecture Overview

- **Sequencer Pattern:** Every conversion runs through a pipeline: `FetchDataStep -> FlattenDataStep -> CreateWorkbookStep -> SaveWorkbookStep`.
- **Worker Pool:** The daemon modes use `chokidar` or `@aws-sdk/client-sqs` to detect files. They inject the task into a bounded task queue (max 1000 items) handled by a dynamic Worker Thread pool.

### OpenTelemetry
Every worker thread reconstructs the OpenTelemetry W3C trace context passed by the Main thread. This means a single trace captures the SQS polling latency, the queue wait time, and the individual milliseconds spent inside the pipeline steps.
