import { PipelineContext, Step } from './types';

import { trace } from '@opentelemetry/api';

const tracer = trace.getTracer('sequencer');

export class Sequencer {
  private steps: Step[] = [];

  addStep(step: Step): Sequencer {
    this.steps.push(step);
    return this;
  }

  async execute(initialContext: PipelineContext): Promise<PipelineContext> {
    let currentContext = { ...initialContext };
    
    for (const step of this.steps) {
      const stepName = step.constructor.name;
      
      currentContext = await tracer.startActiveSpan(`step.${stepName}`, async (span) => {
        try {
          const result = await step.execute(currentContext);
          span.setStatus({ code: 1 }); // OK
          return result;
        } catch (error: any) {
          span.setStatus({ code: 2, message: error.message }); // ERROR
          span.recordException(error);
          throw error;
        } finally {
          span.end();
        }
      });
    }
    
    return currentContext;
  }
}
