import './tracing'; // Must be imported before anything else for auto-instrumentation
import { Sequencer } from './sequencer';
import { FetchDataStep } from './steps/fetchDataStep';
import { FlattenDataStep } from './steps/flattenDataStep';
import { CreateWorkbookStep } from './steps/createWorkbookStep';
import { SaveWorkbookStep } from './steps/saveWorkbookStep';
import { PipelineContext } from './types';
import { WatcherDaemon } from './watcher';
import { SqsWatcherDaemon } from './sqsWatcher';
import { WorkerPool } from './workerPool';
import { logger } from './logger';
import { parseConfig, AppConfig } from './config';
import fs from 'fs/promises';

/**
 * Main application entrypoint.
 * Handles parsing configuration via Zod, instantiating the appropriate execution mode,
 * and setting up Kubernetes-friendly Graceful Shutdown hooks.
 */
async function main() {
  const args = process.argv.slice(2);
  let config: AppConfig;

  try {
    // Strictly validate environment and CLI arguments
    config = parseConfig(args);
  } catch (error: any) {
    if (error.message === 'help') {
      console.log(`
Usage: 
  Single File/URL: bun run src/index.ts <input_url_or_file> [output_file.xlsx]
  Local Daemon:    bun run src/index.ts --watch-local <input_dir> <output_dir>
  Cloud Daemon:    bun run src/index.ts --watch-sqs <sqs_queue_url> <output_s3_bucket>
      `);
      process.exit(0);
    }
    
    logger.error({ err: error }, 'Configuration validation failed');
    process.exit(1);
  }

  if (config.mode === '--watch-local' || config.mode === '--watch') {
    await fs.mkdir(config.outputDir, { recursive: true });
    
    const workerPool = new WorkerPool('./worker.ts');
    const daemon = new WatcherDaemon(config.inputDir, config.outputDir, workerPool);
    
    setupGracefulShutdown(daemon, workerPool);
  } else if (config.mode === '--watch-sqs') {
    const workerPool = new WorkerPool('./worker.ts');
    const daemon = new SqsWatcherDaemon(config.queueUrl, config.outputBucket, workerPool);
    
    setupGracefulShutdown(daemon, workerPool);
  } else {
    // Single file processing
    const initialContext: PipelineContext = {
      inputSource: config.inputSource,
      outputPath: config.outputPath,
    };

    const sequencer = new Sequencer()
      .addStep(new FetchDataStep())
      .addStep(new FlattenDataStep())
      .addStep(new CreateWorkbookStep())
      .addStep(new SaveWorkbookStep());

    try {
      logger.info('Starting pipeline...');
      await sequencer.execute(initialContext);
      logger.info({ outputPath: config.outputPath }, 'Success! Excel file generated');
    } catch (error: any) {
      logger.fatal({ err: error.message }, 'Pipeline failed');
      process.exit(1);
    }
  }
}

function setupGracefulShutdown(daemon: { stop: () => void | Promise<void> }, workerPool: WorkerPool) {
  let isShuttingDown = false;

  const handleSignal = async (signal: string) => {
    if (isShuttingDown) return;
    isShuttingDown = true;
    
    logger.info({ signal }, 'Received termination signal. Initiating graceful shutdown...');
    
    try {
      // 1. Stop the daemon from fetching new messages/files
      await daemon.stop();
      
      // 2. Wait for the WorkerPool to finish all active tasks
      await workerPool.shutdown();
      
      logger.info('Graceful shutdown completed successfully.');
      process.exit(0);
    } catch (error: any) {
      logger.error({ err: error.message }, 'Error during graceful shutdown');
      process.exit(1);
    }
  };

  process.on('SIGTERM', () => handleSignal('SIGTERM'));
  process.on('SIGINT', () => handleSignal('SIGINT'));
}

main();