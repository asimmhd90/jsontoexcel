import { cpus } from 'os';
import { context, propagation } from '@opentelemetry/api';
import { logger } from './logger';

type Task = {
  id: number;
  inputSource: string;
  outputPath: string;
  traceContext: Record<string, string>;
  resolve: (value: void) => void;
  reject: (reason?: any) => void;
};

/**
 * WorkerPool manages a pool of Web Workers to parallelize JSON-to-Excel processing.
 * It strictly limits concurrent tasks and CPU cores to prevent memory saturation and OS lockups.
 */
export class WorkerPool {
  private workers: Worker[] = [];
  private taskQueue: Task[] = [];
  private activeTasks: Map<Worker, Task | null> = new Map();
  private pendingTasks: Map<number, Task> = new Map();
  private nextTaskId = 0;
  
  // Hard limit on queue size to prevent Out-Of-Memory if SQS/Chokidar floods the system.
  private maxQueueSize = 1000;
  private isShuttingDown = false;

  /**
   * Initializes the pool. By default, it provisions workers equal to (Total CPU Cores - 2)
   * to guarantee the host OS always has resources available.
   */
  constructor(workerScriptPath: string, poolSize = Math.max(1, cpus().length - 2)) {
    logger.info(`Initializing WorkerPool with ${poolSize} workers (leaving 2 cores for OS).`);
    for (let i = 0; i < poolSize; i++) {
      const worker = new Worker(new URL(workerScriptPath, import.meta.url).href);
      
      worker.onmessage = (event: MessageEvent) => {
        const { id, success, error } = event.data;
        const task = this.pendingTasks.get(id);
        
        if (task) {
          if (success) {
            task.resolve();
          } else {
            task.reject(new Error(error));
          }
          this.pendingTasks.delete(id);
        }

        this.activeTasks.set(worker, null);
        this.processNextTask();
      };

      worker.onerror = (error) => {
        logger.error({ err: error.message }, 'Worker encountered a fatal error');
        this.activeTasks.set(worker, null);
        this.processNextTask();
      };

      this.workers.push(worker);
      this.activeTasks.set(worker, null);
    }
  }

  /**
   * Enqueues a new conversion task. 
   * Captures the active OpenTelemetry Trace Context in the Main Thread and
   * passes it to the Web Worker for perfectly distributed tracing.
   */
  async runTask(inputSource: string, outputPath: string): Promise<void> {
    if (this.isShuttingDown) {
      throw new Error('WorkerPool is shutting down. Cannot accept new tasks.');
    }
    if (this.taskQueue.length >= this.maxQueueSize) {
      throw new Error('WorkerPool queue is full. Maximum 1000 files allowed in queue.');
    }

    return new Promise((resolve, reject) => {
      // Capture the active OpenTelemetry context here in the main thread
      const activeContext = context.active();
      const traceContext: Record<string, string> = {};
      propagation.inject(activeContext, traceContext);

      const task: Task = {
        id: this.nextTaskId++,
        inputSource,
        outputPath,
        traceContext,
        resolve,
        reject
      };
      this.taskQueue.push(task);
      this.processNextTask();
    });
  }

  private processNextTask() {
    if (this.taskQueue.length === 0) return;

    const idleWorker = Array.from(this.activeTasks.entries()).find(([_, task]) => task === null)?.[0];
    
    if (idleWorker) {
      const task = this.taskQueue.shift()!;
      this.activeTasks.set(idleWorker, task);
      this.pendingTasks.set(task.id, task);
      
      idleWorker.postMessage({
        id: task.id,
        inputSource: task.inputSource,
        outputPath: task.outputPath,
        traceContext: task.traceContext
      });
    }
  }

  public async shutdown(): Promise<void> {
    this.isShuttingDown = true;
    logger.info('WorkerPool shutting down. Waiting for active tasks to complete...');
    
    // Wait until there are no active or pending tasks
    while (this.pendingTasks.size > 0 || this.taskQueue.length > 0) {
      await new Promise((res) => setTimeout(res, 200));
    }
    
    logger.info('All tasks completed. Terminating workers.');
    this.terminate();
  }

  terminate() {
    for (const worker of this.workers) {
      worker.terminate();
    }
  }
}
