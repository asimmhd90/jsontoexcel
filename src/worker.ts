import './tracing'; // Initialize OTel in the worker thread as well
import { Sequencer } from './sequencer';
import { FetchDataStep } from './steps/fetchDataStep';
import { FlattenDataStep } from './steps/flattenDataStep';
import { CreateWorkbookStep } from './steps/createWorkbookStep';
import { SaveWorkbookStep } from './steps/saveWorkbookStep';
import { PipelineContext } from './types';
import { context, propagation, trace } from '@opentelemetry/api';

const tracer = trace.getTracer('worker-thread');

/**
 * The core Web Worker logic.
 * It listens for messages from the Main Thread, reconstructs the distributed Trace Context,
 * and executes the heavy JSON-to-Excel Sequencer pipeline on its isolated CPU core.
 */
self.onmessage = async (event: MessageEvent) => {
  const { id, inputSource, outputPath, traceContext } = event.data;

  // Extract the OTel context passed from the main thread
  const parentContext = propagation.extract(context.active(), traceContext);

  await context.with(parentContext, async () => {
    await tracer.startActiveSpan('worker.execute_pipeline', async (span) => {
      span.setAttribute('worker.id', id);
      span.setAttribute('worker.inputSource', inputSource);

      try {
        const sequencer = new Sequencer()
          .addStep(new FetchDataStep())
          .addStep(new FlattenDataStep())
          .addStep(new CreateWorkbookStep())
          .addStep(new SaveWorkbookStep());

        const initialContext: PipelineContext = {
          inputSource,
          outputPath,
        };

        await sequencer.execute(initialContext);
        
        span.setStatus({ code: 1 }); // OK
        postMessage({ id, success: true });
      } catch (error: any) {
        span.setStatus({ code: 2, message: error.message }); // ERROR
        span.recordException(error);
        postMessage({ id, success: false, error: error.message });
      } finally {
        span.end();
      }
    });
  });
};
