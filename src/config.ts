import { z } from 'zod';

/**
 * Enterprise Configuration using Zod.
 * These schemas guarantee that the application will immediately fail to start
 * if the environment or arguments are misconfigured, preventing silent errors.
 */

// Define schemas for different operational modes
const SingleModeSchema = z.object({
  mode: z.literal('single'),
  inputSource: z.string().min(1, 'Input source is required'),
  outputPath: z.string().default('./output.xlsx'),
});

const LocalWatchModeSchema = z.object({
  mode: z.enum(['--watch-local', '--watch']),
  inputDir: z.string().min(1, 'Input directory is required'),
  outputDir: z.string().min(1, 'Output directory is required'),
});

const SqsWatchModeSchema = z.object({
  mode: z.literal('--watch-sqs'),
  queueUrl: z.string().url('A valid SQS Queue URL is required'),
  outputBucket: z.string().min(3, 'Output S3 Bucket name must be provided'),
});

export type AppConfig = 
  | z.infer<typeof SingleModeSchema>
  | z.infer<typeof LocalWatchModeSchema>
  | z.infer<typeof SqsWatchModeSchema>;

export function parseConfig(args: string[]): AppConfig {
  if (args.length < 1 || args.includes('--help') || args.includes('-h')) {
    throw new Error('help');
  }

  const modeRaw = args[0];

  if (modeRaw === '--watch-local' || modeRaw === '--watch') {
    return LocalWatchModeSchema.parse({
      mode: modeRaw,
      inputDir: args[1],
      outputDir: args[2],
    });
  }

  if (modeRaw === '--watch-sqs') {
    return SqsWatchModeSchema.parse({
      mode: modeRaw,
      queueUrl: args[1],
      outputBucket: args[2],
    });
  }

  // Fallback to Single file mode
  return SingleModeSchema.parse({
    mode: 'single',
    inputSource: args[0],
    outputPath: args[1] || './output.xlsx',
  });
}
