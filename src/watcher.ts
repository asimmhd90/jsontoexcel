import chokidar from 'chokidar';
import { join } from 'path';
import { WorkerPool } from './workerPool';
import { logger } from './logger';

export class WatcherDaemon {
  private watcher: chokidar.FSWatcher;
  private workerPool: WorkerPool;
  private inputDir: string;
  private outputDir: string;

  constructor(inputDir: string, outputDir: string, workerPool: WorkerPool) {
    this.inputDir = inputDir;
    this.outputDir = outputDir;
    this.workerPool = workerPool;

    logger.info(`Daemon listening for new JSON files in: ${this.inputDir}`);
    logger.info(`Outputting Excel files to: ${this.outputDir}`);

    this.watcher = chokidar.watch(this.inputDir, {
      ignored: /(^|[\/\\])\../, // ignore dotfiles
      persistent: true,
      awaitWriteFinish: {
        stabilityThreshold: 500,
        pollInterval: 100
      }
    });

    this.watcher.on('add', async (filePath) => {
      if (!filePath.toLowerCase().endsWith('.json')) {
        return; // Only process JSON files
      }

      const fileName = filePath.split(/[\/\\]/).pop();
      if (!fileName) return;

      const outputFileName = fileName.replace(/\.json$/i, '.xlsx');
      const outputPath = join(this.outputDir, outputFileName);

      logger.info({ filePath, outputPath }, 'Queueing local file');
      
      this.workerPool.runTask(filePath, outputPath)
        .then(() => logger.info({ outputPath }, 'Successfully converted local file'))
        .catch(err => logger.error({ err: err.message, filePath }, 'Failed to convert local file'));
    });

    this.watcher.on('error', error => logger.error(`Watcher error: ${error}`));
  }

  public async stop() {
    await this.watcher.close();
    logger.info('Local Watcher Daemon stopped listening.');
  }
}
