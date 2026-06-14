import pino from 'pino';
import { trace, context } from '@opentelemetry/api';

export const logger = pino({
  level: process.env.LOG_LEVEL || 'info',
  formatters: {
    log(object) {
      const activeContext = context.active();
      const currentSpan = trace.getSpan(activeContext);
      
      if (currentSpan) {
        const spanContext = currentSpan.spanContext();
        return {
          ...object,
          trace_id: spanContext.traceId,
          span_id: spanContext.spanId,
        };
      }
      return object;
    },
  },
});
