import { WorkerPool } from './workerPool';
import { SQSClient, ReceiveMessageCommand, DeleteMessageCommand } from '@aws-sdk/client-sqs';
import { trace } from '@opentelemetry/api';
import { logger } from './logger';

const tracer = trace.getTracer('sqs-daemon');

/**
 * A Cloud-native daemon that polls an AWS SQS queue for S3 `ObjectCreated` events.
 * It strictly integrates with OpenTelemetry and handles unrecoverable Poison Pill messages.
 */
export class SqsWatcherDaemon {
  private sqsClient: SQSClient;
  private workerPool: WorkerPool;
  private queueUrl: string;
  private outputBucket: string;
  private isRunning: boolean = true;
  private processedCount = 0;

  constructor(queueUrl: string, outputBucket: string, workerPool: WorkerPool) {
    this.queueUrl = queueUrl;
    this.outputBucket = outputBucket;
    this.sqsClient = new SQSClient({});
    this.workerPool = workerPool;

    logger.info(`Cloud Daemon listening to SQS: ${this.queueUrl}`);
    logger.info(`Outputting Excel files to S3 bucket: ${this.outputBucket}`);

    this.poll();
  }

  private async poll() {
    while (this.isRunning) {
      try {
        const command = new ReceiveMessageCommand({
          QueueUrl: this.queueUrl,
          MaxNumberOfMessages: 10,
          WaitTimeSeconds: 20, // Long polling
        });

        const response = await this.sqsClient.send(command);

        if (response.Messages && response.Messages.length > 0) {
          for (const message of response.Messages) {
            await this.processMessage(message);
          }
        }
      } catch (error: any) {
        if (!this.isRunning) break;
        logger.error({ err: error.message }, 'SQS Polling Error');
        // Backoff slightly on error
        await new Promise(resolve => setTimeout(resolve, 5000));
      }
    }
  }

  private async processMessage(message: any) {
    await tracer.startActiveSpan('sqs.processMessage', async (span) => {
      span.setAttribute('sqs.messageId', message.MessageId);
      
      try {
        const body = JSON.parse(message.Body);
        
        // Handle S3 Event Notification structure
        const records = body.Records || [];
        for (const record of records) {
          if (record.eventName && record.eventName.startsWith('ObjectCreated:')) {
            const bucket = record.s3.bucket.name;
            const key = record.s3.object.key;
            
            const inputSource = `s3://${bucket}/${key}`;
            
            // Construct output path (replace .json with .xlsx)
            const outputKey = key.replace(/\.json$/i, '.xlsx');
            const outputPath = `s3://${this.outputBucket}/${outputKey}`;

            logger.info({ inputSource, outputPath }, 'Queueing from SQS');
            span.setAttribute('s3.inputSource', inputSource);
            span.setAttribute('s3.outputPath', outputPath);
            
            // Submit to WorkerPool
            this.workerPool.runTask(inputSource, outputPath)
              .then(async () => {
                this.processedCount++;
                logger.info({ outputPath, total: this.processedCount }, 'Processed successfully to S3');
                
                // Delete message upon successful processing
                await this.sqsClient.send(new DeleteMessageCommand({
                  QueueUrl: this.queueUrl,
                  ReceiptHandle: message.ReceiptHandle
                }));
                span.setStatus({ code: 1 }); // OK
                span.end(); // End span asynchronously after worker completes
              })
              .catch(async err => {
                const isPoisonPill = err.message.includes('Security Error') || err.message.includes('SyntaxError');
                if (isPoisonPill) {
                  logger.warn({ err: err.message, inputSource }, 'Unrecoverable error detected (Poison Pill). Deleting from SQS to prevent infinite retries.');
                  await this.sqsClient.send(new DeleteMessageCommand({
                    QueueUrl: this.queueUrl,
                    ReceiptHandle: message.ReceiptHandle
                  }));
                } else {
                  logger.error({ err: err.message, inputSource }, 'Worker failed to process file. Leaving in SQS queue for retry.');
                }
                
                span.setStatus({ code: 2, message: err.message }); // ERROR
                span.recordException(err);
                span.end(); // End span asynchronously after worker completes
              });
              
            return; // Exit early so span isn't ended synchronously
          }
        }
        
        // If we reach here, no valid S3 event was found, end span
        span.setStatus({ code: 1 });
        span.end();
      } catch (e: any) {
        logger.error({ err: e.message }, 'Failed to parse SQS message');
        span.setStatus({ code: 2, message: e.message });
        span.recordException(e);
        span.end();
      }
    });
  }

  public stop() {
    this.isRunning = false;
    logger.info(`SQS Daemon stopped polling. Total files processed from SQS: ${this.processedCount}`);
  }
}
