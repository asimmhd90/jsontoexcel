import { PipelineStep, PipelineContext } from '../types';

const MAX_DEPTH = 50;

export class FlattenDataStep implements PipelineStep {
  async execute(context: PipelineContext): Promise<PipelineContext> {
    if (!context.rawJson) {
      throw new Error('FlattenDataStep requires rawJson in the context.');
    }

    const flattenedData = context.rawJson.map((item) => this.flattenObject(item));

    return {
      ...context,
      flattenedData,
    };
  }

  private flattenObject(ob: any, prefix = '', depth = 0): Record<string, any> {
    if (depth > MAX_DEPTH) {
      throw new Error(`Security Error: Maximum JSON nesting depth of ${MAX_DEPTH} exceeded.`);
    }

    let result: Record<string, any> = {};

    for (const i in ob) {
      if (!ob.hasOwnProperty(i)) continue;

      if ((typeof ob[i]) === 'object' && ob[i] !== null && !Array.isArray(ob[i])) {
        // Recursively flatten object
        const flatObject = this.flattenObject(ob[i], prefix + i + '.', depth + 1);
        for (const x in flatObject) {
          if (!flatObject.hasOwnProperty(x)) continue;
          result[x] = flatObject[x];
        }
      } else {
        // For primitive values and arrays, keep as is
        result[prefix + i] = ob[i];
      }
    }
    return result;
  }
}
